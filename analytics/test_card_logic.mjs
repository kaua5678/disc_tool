// 战绩卡纯 Node 回归：中文词条 / pb 降级模型 / C图拆分
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");
const core = require(path.join(HERE, "combatlog_core.js"));
const card = require(path.join(HERE, "battlecard.js"));
const names = require(path.join(HERE, "agent_names.js"));
const zh = require(path.join(HERE, "zh_terms.js"));
const P = require(path.join(HERE, "pb_card.js"));

const results = [];
const ok = (n, c, e) => results.push(`${c ? "PASS" : "FAIL"}  ${n}${e ? " · " + e : ""}`);

// ---- 中文词条
ok("zh: 技能 id → 中文", /终结技/.test(zh.skill(1041017)), zh.skill(1041017));
ok("zh: 分类从名字前缀推（Ultimate）", zh.skillInfo(1041017).cat === "Ultimate", zh.skillInfo(1041017).cat);
ok("zh: 连携技识别正确", zh.skillInfo(1041016).cat === "Chain Attack", zh.skillInfo(1041016).zh);
ok("zh: 异常名 Burn → 灼烧", zh.term("Burn") === "灼烧", zh.term("Burn"));
ok("zh: 分类 Ultimate → 终结技", zh.term("Ultimate") === "终结技", zh.term("Ultimate"));
ok("zh: 变体后缀回退（Azure Flash White Thunder）",
   /苍光/.test(zh.ability("Special Attack: Azure Flash White Thunder", null)),
   zh.ability("Special Attack: Azure Flash White Thunder", null));
ok("zh: 括号形式（Abloom (…) → 异放）",
   zh.ability("Abloom (Execution - Merciless Abyss)", null) === "异放",
   zh.ability("Abloom (Execution - Merciless Abyss)", null));
ok("zh: 查不到就保留英文（不编造）",
   zh.ability("Some Unknown Move XYZ", null) === "Some Unknown Move XYZ");

// ---- 角色名表
ok("names: Dialyn → 琉音", names.cnOf("Dialyn") === "琉音");
ok("names: SS - Anby → 零号·安比", names.cnOf("SS - Anby") === "零号·安比");
ok("names: 邦布识别", names.isBangboo("Birkblick") === true && names.isBangboo("Dialyn") === false);

// ---- pb 降级模型（有样例 pb 才跑）
const PB = [
  path.join(ROOT, "_cache", "analytics", "samples", "endbattle_1.pb"),
  "C:/Users/kaua/Downloads/Protobuf Decoder V2/Protobuf Decoder V2/endbattle_1.pb",
].find((p) => fs.existsSync(p));

if (PB) {
  const fr = core.getFightResult(core.decodeProtobuf(fs.readFileSync(PB)));
  const built = P.buildFromPb(fr, core, names, zh);
  const m = built.model;
  ok("pb: 模型非空且有总伤害", !!m && m.totalDamage > 0, String(m && m.totalDamage));
  ok("pb: agentOrder 有 3 名角色", m.agentOrder.length === 3, m.agentOrder.join(" / "));
  ok("pb: 每人「技能+异常 == 声明总伤」零差额",
     m.agentOrder.every((a) => (m.totals[a].pbMismatch || 0) === 0));
  const sum = m.skillRows.reduce((s, x) => s + x.damage, 0);
  ok("pb: skillRows 求和 == totalDamage", Math.abs(sum - m.totalDamage) < 1e-6, `${sum} vs ${m.totalDamage}`);
  ok("pb: 标记为无时间轴（pbOnly）", m.pbOnly === true && m.rows.length === 0);
  ok("pb: 技能名基本都翻成中文",
     m.skillRows.filter((x) => /[\u4e00-\u9fa5]/.test(x.ability)).length > m.skillRows.length * 0.9,
     `${m.skillRows.filter((x) => /[\u4e00-\u9fa5]/.test(x.ability)).length}/${m.skillRows.length}`);
  ok("pb: 大招/连携各自成条",
     m.skillRows.some((x) => x.category === "Ultimate") && m.skillRows.some((x) => x.category === "Chain Attack"));

  // ★ C 图拆分：pb 模型没有 rows，但 deriveByAgent 必须用 totals 的拆分兜住
  const derived = card.deriveByAgent(m);
  ok("pb: C 图能画出直伤段（deriveByAgent 有非零 direct）",
     derived.every((a) => a.direct + a.anomaly > 0),
     derived.map((a) => `${a.name}:${a.direct}+${a.anomaly}`).join(" | "));
  ok("pb: C 图分段之和 == totals.damage（对账不破）",
     derived.every((a) => Math.abs(a.direct + a.anomaly - (m.totals[a.name].damage || 0)) < 1e-6));
  ok("pb: 分类不与技能名矛盾（名字是终结技 → 分类 Ultimate）",
     m.skillRows.filter((x) => /^终结技/.test(x.ability)).every((x) => x.category === "Ultimate"));
  const lay = card.measure(m, { topN: 10, showE: false, zh: true });
  ok("pb: measure 出有限数（无 NaN）", isFinite(lay.width) && isFinite(lay.height) && lay.height > 0,
     `${lay.width}x${lay.height}`);
}

// ---- 完整日志（有样例才跑）
const LOG = path.join(ROOT, "_cache", "analytics", "samples", "run1_combat-log.json");
if (fs.existsSync(LOG)) {
  const log = JSON.parse(fs.readFileSync(LOG, "utf8"));
  const g = card.inferTeam(log, core, names.bangboos);
  const m = core.buildCombatDetailModel(log, {
    actors: g.team.slice(0, 3).map((n) => ({ agent_name: n })),
    bangboo: g.bangboo[0] ? { name: g.bangboo[0] } : undefined,
  });
  ok("log: 模型非空", !!m && m.rows.length > 1000, `${m && m.rows.length} 行`);
  const derived = card.deriveByAgent(m).filter((a) => !card.enemyNames(m)[a.name]);
  ok("log: C 图各段之和 == totals.damage",
     derived.every((a) => Math.abs(a.direct + a.anomaly - (m.totals[a.name].damage || 0)) < 1e-6));
  ok("log: D 图 skillRows 求和 == totalDamage",
     Math.abs(m.skillRows.reduce((s, r) => s + r.damage, 0) - m.totalDamage) < 1e-6);
  ok("log: 有失衡窗口（E 图有内容）", m.stunWindows.length > 0, m.stunWindows.length + " 段");
  // 中文覆盖率
  const cn = m.skillRows.filter((r) => /[\u4e00-\u9fa5]/.test(zh.ability(r.ability, r.skillId))).length;
  ok("log: 技能名中文覆盖率 >85%", cn / m.skillRows.length > 0.85,
     `${cn}/${m.skillRows.length} (${((cn / m.skillRows.length) * 100).toFixed(0)}%)`);
}

// ---- 3.4.2 新布局（结算 pb 里只有百分比，没有逐技能明细）----
// 2026-11-01 真踩到：我们自己落盘的 pb 是 66 字节，pb_card 按旧布局读 field6 读不到，
// 卡上「队伍空 / 总伤 0」，而服务端日志明明有 98.88%。数据在 field40，是读错字段。
{
  // 造一个 3.4.2 形状的 FightResult：field40.battle_data_record.field1 = avatar_member_list
  const mkMember = (id, dmgPct, dazePct, anomPct, healPct, shieldPct) => ({
    1: id, 2: 0,
    3: Math.round(dmgPct * 100), 4: Math.round(dazePct * 100),
    5: Math.round(anomPct * 100), 6: Math.round(healPct * 100), 7: Math.round(shieldPct * 100),
  });
  const newLayout = {
    2: 0, 15: 0,
    40: { 1: [mkMember(1601, 98.88, 47.70, 54.80, 0, 0),
              mkMember(1621, 0.99, 47.48, 37.13, 0, 0),
              mkMember(1661, 0.12, 4.80, 8.06, 0, 100)] },
  };
  const fr = core.getFightResult(newLayout);
  const r = P.buildFromPb(fr, core, names, null);
  ok("3.4.2: 能从 field40 读出队伍", r.model.agentOrder.length === 3, r.model.agentOrder.join(","));
  ok("3.4.2: 角色 id 正确",
     JSON.stringify(r.model.agentOrder) === JSON.stringify(["Sunbringer", "Roxy", "Robin"]),
     r.model.agentOrder.join(","));
  ok("3.4.2: 标记 percentOnly（没有逐技能明细）", r.model.percentOnly === true);
  ok("3.4.2: 总份额 = 100（按百分比归一化）", Math.abs(r.model.totalDamage - 100) < 0.01,
     String(r.model.totalDamage));
  const t1 = r.model.totals["Sunbringer"] || {};
  ok("3.4.2: 挽昼占比 ≈ 98.88%", Math.abs(t1.damage - 98.88) < 0.05, String(t1.damage.toFixed(2)));
  ok("3.4.2: 失衡/异常百分比也读出来了",
     Math.abs(t1.daze_pct - 47.70) < 0.02 && Math.abs(t1.anomaly_pct - 54.80) < 0.02,
     `daze=${t1.daze_pct} anomaly=${t1.anomaly_pct}`);
  ok("3.4.2: 盾位 100% 读对", Math.abs((r.model.totals["Robin"] || {}).shield_pct - 100) < 0.02,
     String((r.model.totals["Robin"] || {}).shield_pct));
  ok("3.4.2: 没有逐技能行（D 图空是预期）", r.model.skillRows.length === 0,
     String(r.model.skillRows.length));
  ok("3.4.2: 三个角色份额加起来 ≈ 100",
     Math.abs(Object.values(r.model.totals).reduce((s, t) => s + (t.damage || 0), 0) - 100) < 0.01);
}

console.log(results.join("\n"));
const fails = results.filter((r) => r.startsWith("FAIL")).length;
console.log(`\n结果：${results.length - fails}/${results.length} 通过`);
process.exit(fails ? 1 : 0);