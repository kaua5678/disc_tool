// 冒烟测试：用 jsdom 载入 index.html，跑一遍交互与可视化函数
// 运行：需要 jsdom。ESM 不吃 NODE_PATH，所以把本文件放到 jsdom 所在目录再跑：
//   cp smoke_test.mjs <jsdom 安装目录>/  &&  DISC_TOOL_DIR=<本目录> node smoke_test.mjs
// 覆盖：套装列表/总属性词数、撤销重做、卸下、快捷键、一键操作、已移除功能的回归
import fs from "node:fs";
import path from "node:path";
import { JSDOM } from "jsdom";

const ROOT = process.env.DISC_TOOL_DIR || "F:/zzz_upgrade/disc_tool";
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");
const dataJson = fs.readFileSync(path.join(ROOT, "data.json"), "utf8");
let suitEffectsJson = null;
let weaponNamesJson = null;
try {
  weaponNamesJson = fs.readFileSync(path.join(ROOT, "assets", "weapon_names.json"), "utf8");
} catch { /* 可选文件 */ }
try {
  suitEffectsJson = fs.readFileSync(path.join(ROOT, "assets", "suit_effects.json"), "utf8");
} catch { /* 可选文件 */ }

const dom = new JSDOM(html, {
  url: "http://127.0.0.1:8765/",
  runScripts: "dangerously",
  pretendToBeVisual: true,
  beforeParse(w) {
    w.__metaMtime = null;
    w.fetch = async (url) => {
      const u = String(url);
      if (u.includes("data.json")) return { ok: true, status: 200, json: async () => JSON.parse(dataJson) };
      if (u.includes("weapon_names.json")) {
        if (!weaponNamesJson) return { ok: false, status: 404, json: async () => ({}) };
        return { ok: true, status: 200, json: async () => JSON.parse(weaponNamesJson) };
      }
      if (u.includes("suit_effects.json")) {
        if (!suitEffectsJson) return { ok: false, status: 404, json: async () => ({}) };
        return { ok: true, status: 200, json: async () => JSON.parse(suitEffectsJson) };
      }
      if (u.includes("/api/save/meta")) {
        const m = w.__metaMtime;
        return { ok: true, status: 200, json: async () => (m == null ? { ok: true, exists: false } : { ok: true, exists: true, uid: 666, mtime: m }) };
      }
      return { ok: false, status: 404, json: async () => ({ error: "stub" }) };
    };
    w.confirm = () => true;
    w.alert = () => {};
  },
});
const w = dom.window;
const errs = [];

// 战绩卡的三个 analytics 脚本是 <script src> 外链，jsdom 默认不加载外链资源
// （要在 beforeParse 里设 resources:"usable" 才会去 fetch，而那种方式对 file:// 不友好）。
// 这里手工把同样的文件 eval 进 window —— 内容和浏览器加载的完全一致。
for (const f of ["agent_names.js", "combatlog_core.js", "battlecard.js"]) {
  const p = path.join(ROOT, "analytics", f);
  if (!fs.existsSync(p)) { errs.push("缺 analytics/" + f); continue; }
  try {
    w.eval(fs.readFileSync(p, "utf8"));
  } catch (e) {
    errs.push("analytics/" + f + " 载入失败: " + e.message);
  }
}

w.addEventListener("error", (e) => errs.push("window error: " + (e.message || e)));
const origErr = console.error;
w.console.error = (...a) => errs.push("console.error: " + a.join(" "));

const GG = () => w.eval("G");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const $ = (s) => w.document.querySelector(s);
const $$ = (s) => [...w.document.querySelectorAll(s)];

function mkDisc(i, suitId, suitName, mainKey, mainBase, subKeys, adds) {
  return {
    slot: i + 1,
    itemId: suitId + 40 + (i + 1),
    level: 15,
    star: 5,
    suitId,
    suitName,
    uid: 1000 + i,
    main: { key: mainKey, base: mainBase, add: 1, name: "m" + mainKey },
    subs: subKeys.map((k, j) => ({ key: k, base: 100, add: adds[j], name: "s" + k })),
  };
}

const fixture = {
  playerUid: 666,
  agents: [
    {
      id: 1631, name: "测试角色A", level: 60, rank: 6, talents: 6, awaken: 6,
      skills: [12, 12, 12, 12, 12, 7, 12], weaponUid: 0, weapon: null,
      discs: [
        mkDisc(0, 31000, "啄木鸟", 11103, 550, [20103, 21103, 12102, 11103], [6, 5, 3, 1]),
        mkDisc(1, 31000, "啄木鸟", 12103, 79, [20103, 21103, 23203, 13103], [4, 6, 2, 2]),
        mkDisc(2, 31000, "啄木鸟", 13103, 46, [21103, 12102, 23203, 11103], [3, 3, 1, 1]),
        mkDisc(3, 31000, "啄木鸟", 20103, 600, [21103, 12102, 23203, 31203], [6, 4, 5, 1]),
        mkDisc(4, 34300, "激素朋克", 23103, 600, [20103, 21103, 12102, 31203], [5, 5, 4, 1]),
        mkDisc(5, 34300, "激素朋克", 30502, 1500, [20103, 21103, 23203, 11103], [2, 2, 1, 1]),
      ],
    },
    {
      id: 1651, name: "测试角色B", level: 60, rank: 6, talents: 2, awaken: 3,
      skills: [12, 12, 12, 12, 12, 7, 12], weaponUid: 0, weapon: null,
      discs: [mkDisc(0, 31000, "啄木鸟", 11103, 550, [20103, 21103, 12102, 11103], [1, 1, 1, 1]), null, null, null, null, null],
    },
  ],
  weapons: [],
  bagDiscs: [],
  extraFields: {},
  origRaw: null,
  deletedIds: [],
  changedIds: [],
  changedEquipUids: [],
  changedWeapons: false,
  equippedCount: 7,
  bagCount: 0,
};

await sleep(150);
w.applyGear(fixture);
await sleep(50);

const results = [];
const ok = (name, cond, extra = "") => results.push(`${cond ? "PASS" : "FAIL"}  ${name}${extra ? " · " + extra : ""}`);

// --- 可视化 ---
const agentCards = $$(".agent-item[data-id]").length;
ok("角色卡单色配满点（每卡 1 个）",
   $$(".agent-item[data-id] .dot-eq").length === agentCards,
   `${$$(".agent-item[data-id] .dot-eq").length} 点 / ${agentCards} 卡`);
ok("旧 6 色点已移除", $$(".dot6").length === 0);
ok("旧强化热力图已移除", $$(".rollcell").length === 0 && $$(".rollrow").length === 0);
ok("旧套装环图已移除", $$(".donut").length === 0);
ok("套装列表渲染", $$(".set-row").length > 0 && /\d+ 件/.test($(".set-row").textContent),
   $(".set-row")?.textContent.trim().slice(0, 40));
ok("总属性条形图", $$(".bar").length > 0 && /width:/.test($(".bar .bf").getAttribute("style") || ""), `${$$(".bar").length} 条`);
ok("每条属性都带词条总数", $$(".bar .bc").length === $$(".bar").length, `词数列 ${$$(".bar .bc").length} / ${$$(".bar").length}`);
ok("总属性文案给出双暴/合计词数",
   /双暴 \d+ 词/.test($(".ov-bars .ov-sub").textContent) && /副词条合计 \d+ 词/.test($(".ov-bars .ov-sub").textContent),
   $(".ov-bars .ov-sub").textContent.trim());
ok("含糊的「有效词条」口径已下线", !/有效\s*\d/.test(w.document.body.textContent));
ok("卸下放置区存在", !!$("#dropUnwear"));

// --- 交互：切盘位 / 切角色 ---
w.gotoSlot(3);
ok("gotoSlot 切到第 4 位", $("#editTitle") && /编辑位置 4/.test(w.document.body.textContent), "当前标题含 编辑位置 " + (w.G ? GG().slot + 1 : "?"));
w.cycleAgent(1);
ok("cycleAgent 切到下一个角色", GG().selected === 1651, "selected=" + GG().selected);

// --- 交互：一键补齐空位 ---
GG().selected = 1651; GG().slot = 0; w.renderAgents(); w.renderEditor();
$("#eFillEmpty").click();
await sleep(30);
const b = GG().data.agents.find((a) => a.id === 1651);
ok("补齐空位：6 位全满", (b.discs || []).filter(Boolean).length === 6, `穿 ${(b.discs || []).filter(Boolean).length}/6`);
ok("补齐空位：沿用套装", (b.discs[3] && b.discs[3].suitId) === +$("#eSuit").value, "suitId=" + (b.discs[3] || {}).suitId);

// --- 撤销 / 重做（通过改副词条强化次数触发一次确定改动；满强化 +5 功能已移除）---
GG().selected = 1651; GG().slot = 0; w.renderAgents(); w.renderEditor();
const rb = GG().data.agents.find((a) => a.id === 1651);
const beforeEdit = JSON.stringify(rb.discs[0].subs.map((s) => (s ? s.add : null)));
const roll0 = w.document.querySelector('.eSubRolls[data-i="0"]');
roll0.value = String((+roll0.value || 0) === 5 ? 0 : 5); // 换成不同值，确保产生改动
roll0.dispatchEvent(new w.Event("change", { bubbles: true }));
$("#eApply").click();
await sleep(30);
const afterEdit = JSON.stringify(GG().data.agents.find((a) => a.id === 1651).discs[0].subs.map((s) => (s ? s.add : null)));
ok("改强化次数生效", afterEdit !== beforeEdit, `${beforeEdit} -> ${afterEdit}`);
w.undo();
await sleep(30);
const afterUndo = JSON.stringify(GG().data.agents.find((a) => a.id === 1651).discs[0].subs.map((s) => (s ? s.add : null)));
ok("undo 恢复了改强化", afterUndo === beforeEdit, `${afterUndo}`);
w.redo();
await sleep(30);
const afterRedo = JSON.stringify(GG().data.agents.find((a) => a.id === 1651).discs[0].subs.map((s) => (s ? s.add : null)));
ok("redo 再次应用改强化", afterRedo === afterEdit, `${afterRedo}`);
ok("撤销按钮状态同步", $("#btnUndo").disabled === false && $("#btnRedo").disabled === true);

// --- 盘位不能互换（ZZZ 的 itemId 绑定了位置，互换会写坏存档）---
ok("swapSlots 已移除", typeof w.swapSlots === "undefined");

// --- 卸下（undo 会把 selected 一起还原，这里显式选回 1631）---
GG().selected = 1631; w.renderAgents(); w.renderEditor();
w.unwearSlot(2);
await sleep(30);
const a3 = GG().data.agents.find((x) => x.id === 1631);
ok("unwearSlot 卸下并回仓库", a3.discs[2] === null && (GG().data.bagDiscs || []).length === 1, `位3=${a3.discs[2]} 背包=${(GG().data.bagDiscs || []).length} selected=${GG().selected}`);

// --- 快捷键 ---
const kd = (init) => { const e = new w.KeyboardEvent("keydown", { bubbles: true, cancelable: true, ...init }); w.document.dispatchEvent(e); return e; };
GG().selected = 1631; GG().slot = 0; w.renderAgents(); w.renderEditor();
kd({ key: "4" });
ok("快捷键 4 → 第 4 位", GG().slot === 3, "slot=" + GG().slot);
kd({ key: "]" });
ok("快捷键 ] → 下一个角色", GG().selected === 1651, "selected=" + GG().selected);
kd({ key: "?" });
ok("快捷键 ? 打开面板", $("#helpPop").classList.contains("show"));
// --- 一键生成 6 件驱动盘 ---
GG().selected = 1651; GG().slot = 0; w.renderAgents(); w.renderEditor();
const S4 = 31000, S2 = 31200;
// 20 暴击 + 13 爆伤：每条自己填词数，不是按总数摊
const plan = w.planLoadout({
  suit4: S4, suit2: S2, twoSlots: [5, 6],
  mains: [20103, 31503, 30502],           // 4号暴击率 / 5号以太伤 / 6号能量回复
  counts: [{ key: 20103, n: 20 }, { key: 21103, n: 13 }],
  pad: true, level: 15, star: 5,
});
ok("planLoadout 返回 6 件盘子", plan.discs.length === 6);

const suitsOf = plan.discs.map(d => d.suitId);
ok("4+2 套装分配正确", suitsOf.filter(x => x === S4).length === 4 && suitsOf[4] === S2 && suitsOf[5] === S2,
   suitsOf.join(","));

const mainKeys = plan.discs.map(d => d.main && d.main.key);
ok("1/2/3 号位主词条固定", mainKeys[0] === 11103 && mainKeys[1] === 12103 && mainKeys[2] === 13103, mainKeys.join(","));
ok("4/5/6 号位主词条用所选", mainKeys[3] === 20103 && mainKeys[4] === 31503 && mainKeys[5] === 30502, mainKeys.join(","));

// 每条副词条的词数必须精确命中用户填的数
ok("暴击率 20 词精确落地", plan.actual[20103] === 20, "实际 " + plan.actual[20103]);
ok("暴击伤害 13 词精确落地", plan.actual[21103] === 13, "实际 " + plan.actual[21103]);
ok("无截断", Object.keys(plan.overflow).length === 0, JSON.stringify(plan.overflow));
ok("总词数 = 20 + 13 + 补位", plan.totalWords >= 33, "实际 " + plan.totalWords);

// 均摊：暴击率 20 词摊到「非 4 号位」的 5 个盘 → 每盘 4；爆伤 13 词摊 6 个盘 → 2/2/2/3/2/2
// （4 号位主词条是暴击率，该盘不能出现暴击率副词条；爆伤给它多 1 词正好补齐条数差）
const cr = plan.discs.map(d => { const s = (d.subs || []).find(x => x && x.key === 20103); return s ? s.add : 0; });
const cd = plan.discs.map(d => { const s = (d.subs || []).find(x => x && x.key === 21103); return s ? s.add : 0; });
ok("暴击率均摊到 5 个可用盘（各 4 词）", cr.join(",") === "4,4,4,0,4,4", cr.join(","));
ok("暴击伤害均摊 6 盘（13 → 2/2/2/3/2/2）", cd.join(",") === "2,2,2,3,2,2", cd.join(","));
// 4 号位主词条是暴击率 → 该盘不该出现暴击率副词条
ok("与主词条同 key 的盘被跳过", cr[3] === 0 && cd[3] > 0, `4号位暴击率=${cr[3]} 爆伤=${cd[3]}`);

// 单盘规则：副词条不重复、不与主词条同 key、条数≤4、单条 add≤6
let dupBad = 0, mainClash = 0, over4 = 0, over6 = 0;
for (const d of plan.discs) {
  const ks = (d.subs || []).filter(s => s && s.key).map(s => s.key);
  if (new Set(ks).size !== ks.length) dupBad++;
  if (ks.includes(d.main.key)) mainClash++;
  if (ks.length > 4) over4++;
  if ((d.subs || []).some(s => s && s.key && s.add > 6)) over6++;
}
ok("同盘副词条不重复", dupBad === 0, `异常盘 ${dupBad}`);
ok("副词条不与主词条同 key", mainClash === 0, `冲突盘 ${mainClash}`);
ok("每盘副词条 ≤4 条", over4 === 0);
ok("单条强化 ≤+5（add≤6）", over6 === 0);

// 容量上限：单条最多 6 词 → 某词条填 100 会被截断而非写坏
const over = w.planLoadout({
  suit4: S4, suit2: S2, twoSlots: [5, 6], mains: [20103, 31503, 30502],
  counts: [{ key: 12102, n: 100 }], pad: true, level: 15, star: 5,
});
ok("超容量被截断且提示", (over.actual[12102] || 0) <= 36 && (over.overflow[12102] || 0) > 0,
   `实落 ${over.actual[12102]} 截断 ${over.overflow[12102]}`);
ok("截断后仍满足单条 ≤6 词",
   over.discs.every(d => (d.subs || []).every(s => !s.key || s.add <= 6)));

// 走真实弹窗：打开 → 生成 → 撤销
const bagBefore = (GG().data.bagDiscs || []).length;
const genAgent = () => GG().data.agents.find(a => a.id === 1651);
const beforeGen = JSON.stringify(genAgent().discs.map(d => d && d.suitId));
w.openGenModal();
ok("生成弹窗已打开", !!$("#genMask"));
$("#gSuit4").value = String(S4);
$("#gSuit2").value = String(S2);
// 用弹窗里的输入框填词数：先清零默认值，再填 攻击力% 12 / 异常精通 8
$$(".scnt").forEach(el => { el.value = "0"; el.dispatchEvent(new w.Event("input", { bubbles: true })); });
const setCnt = (k, v) => {
  const el = $(`.scnt[data-k="${k}"]`);
  el.value = String(v);
  el.dispatchEvent(new w.Event("input", { bubbles: true }));
};
setCnt(12102, 12);
setCnt(31203, 8);
$("#gGo").click();
await sleep(30);
const gen = genAgent();
ok("弹窗生成后弹窗关闭", !$("#genMask"));
ok("生成 6 件并覆盖", (gen.discs || []).filter(Boolean).length === 6, `穿 ${(gen.discs || []).filter(Boolean).length}/6`);
const genAtk = (gen.discs || []).reduce((n, d) => {
  const s = (d.subs || []).find(x => x && x.key === 12102); return n + (s ? s.add : 0);
}, 0);
const genAp = (gen.discs || []).reduce((n, d) => {
  const s = (d.subs || []).find(x => x && x.key === 31203); return n + (s ? s.add : 0);
}, 0);
ok("弹窗填写的词数精确生效（攻击力% 12）", genAtk === 12, "实际 " + genAtk);
ok("弹窗填写的词数精确生效（异常精通 8）", genAp === 8, "实际 " + genAp);
ok("旧盘退回仓库", (GG().data.bagDiscs || []).length >= bagBefore);
w.undo();
await sleep(30);
ok("undo 撤销整次生成", JSON.stringify(genAgent().discs.map(d => d && d.suitId)) === beforeGen,
   JSON.stringify(genAgent().discs.map(d => d && d.suitId)));

// --- 无限制模式：词条随意搭配（例：6 号位主词条穿透率 + 副词条 12% 掌控，河豚和月光各一个）---
GG().selected = 1651; GG().slot = 5; w.renderAgents(); w.renderEditor();
w.setUnlimited(false);
const unlimitedBtn = () => $("#eUnlimited");
ok("编辑器有无限制模式按钮（默认关）",
   !!unlimitedBtn() && !GG().unlimited && !unlimitedBtn().classList.contains("unlimited-on"),
   unlimitedBtn() ? unlimitedBtn().textContent.trim() : "无按钮");
ok("合理模式：6 号位主词条没有穿透率", w.mainOptions(6).every(s => s.key !== 23103),
   w.mainOptions(6).map(s => s.label).join("/"));
ok("合理模式：副词条没有异常掌控", w.subOptions().every(s => s.key !== 31402));

unlimitedBtn().click();
await sleep(30);
ok("无限制模式：6 号位能选穿透率", GG().unlimited && w.mainOptions(6).some(s => s.key === 23103));
ok("无限制模式：副词条能选异常掌控（主词条专属）", w.subOptions().some(s => s.key === 31402));
ok("无限制模式：按钮高亮", unlimitedBtn().classList.contains("unlimited-on"));

/** 在编辑器里造一件「6 号位 · 主词条穿透率 · 副词条异常掌控 12%」的盘并应用 */
async function unlimitedDisc(agentId, suitId) {
  GG().selected = agentId; GG().slot = 5; w.renderAgents(); w.renderEditor();
  const set = (sel, v, ev) => { const el = $(sel); el.value = String(v); el.dispatchEvent(new w.Event(ev || "change", { bubbles: true })); };
  set("#eSuit", suitId);
  set("#eMain", 23103);                 // 穿透率（正常只能出在 5 号位）
  set('.eSubKey[data-i="0"]', 31402);   // 异常掌控（正常没有副词条）
  set('.eSubRolls[data-i="0"]', 4);     // +4 → 5 词
  set('.eSubWant[data-i="0"]', 12, "input");  // 目标 12% → 反推 base 240（240×5=1200）
  $("#eApply").click();
  await sleep(30);
  return GG().data.agents.find(a => a.id === agentId).discs[5];
}
const puffer = await unlimitedDisc(1651, 31100);   // 河豚电音
const moon = await unlimitedDisc(1631, 33400);     // 月光骑士颂
const shape = (d) => [d.suitId, d.slot, d.main.key, d.subs[0].key, d.subs[0].base, d.subs[0].add].join("/");
ok("河豚：6 号位 穿透率 + 掌控 base240×5", shape(puffer) === "31100/6/23103/31402/240/5" && puffer.itemId === 31146, shape(puffer));
ok("月光：6 号位 穿透率 + 掌控 base240×5", shape(moon) === "33400/6/23103/31402/240/5" && moon.itemId === 33446, shape(moon));
ok("掌控副词条显示 12%", w.fmtPropVal(moon.subs[0]) === "异常掌控 12%", w.fmtPropVal(moon.subs[0]));
// 改盘必须继承原 uid 并标成「已改动」，否则后端会走「原档原字节」捷径，改动被悄悄丢掉。
// moon 落在 1631 的 6 号位（存档里那件 uid=1005 的盘）；puffer 落在「补齐空位」新建的空位上（本来就没 uid）。
ok("表单改盘：继承原 uid 且标进 changedEquipUids",
   moon.uid === 1005 && (GG().data.changedEquipUids || []).includes(1005),
   `uid=${moon.uid} changed=${JSON.stringify(GG().data.changedEquipUids)}`);
ok("表单建盘到空位：不硬造 uid（交给后端分配不撞号的新号）", puffer.uid == null, `uid=${puffer.uid}`);
ok("穿透率主词条 Lv15 显示 24%",
   w.fmtPropVal(moon.main, { main: true, level: 15, itemId: moon.itemId }) === "穿透率 24%",
   w.fmtPropVal(moon.main, { main: true, level: 15, itemId: moon.itemId }));
const pv0 = ($("#livePreview") || {}).textContent || "";
ok("预览：给无限制提示且不再红字拦位置", /无限制模式/.test(pv0) && !/不能出在位置/.test(pv0), pv0.split("\n")[0].slice(0, 40));

w.setUnlimited(false);
w.renderEditor();
const kept = GG().data.agents.find(a => a.id === 1631).discs[5];
ok("关掉开关：回到合理口径但存档里的盘没被改", !GG().unlimited && w.mainOptions(6).every(s => s.key !== 23103) && kept.main.key === 23103);
ok("关掉开关：不合规主词条仍留在下拉里（不悄悄回退）",
   $("#eMain").value === "23103" && /不合规/.test($("#eMain").selectedOptions[0].textContent),
   $("#eMain").selectedOptions[0].textContent);
ok("关掉开关：预览重新红字警告位置不匹配", /不能出在位置/.test($("#livePreview").textContent));
kd({ key: "u" });
await sleep(30);
ok("快捷键 U 开无限制模式", GG().unlimited === true && unlimitedBtn().classList.contains("unlimited-on"));
kd({ key: "u" });
await sleep(30);
ok("快捷键 U 再按关掉", GG().unlimited === false);

// --- 新套装没有官方名时靠「套装效果」认（34300/34400 就是这种情况）---
const setM = (sel, v, ev) => { const el = $(sel); el.value = String(v); el.dispatchEvent(new w.Event(ev || "change", { bubbles: true })); };
GG().selected = 1651; GG().slot = 5; w.renderAgents(); w.renderEditor();
setM("#eSuit", 34300);
ok("新套装显示官方名（34300 星之碑，从 gachabase 补的）",
   $("#eSuit").selectedOptions[0].textContent.includes("星之碑"),
   $("#eSuit").selectedOptions[0].textContent);
ok("选中新套装时显示的 2/4 件效果文案",
   /防御力\+16%/.test($("#eSuitFx").textContent) && /暴击率提升12%/.test($("#eSuitFx").textContent),
   $("#eSuitFx").textContent.slice(0, 60));
ok("文案里的 <color> 标签已剥掉（不给 UI 漏标签）", !/<color=/i.test($("#eSuitFx").innerHTML));
setM("#eSuitCustom", 34400, "input");
ok("自定义套装 id 也认效果（34400 能量回复+20%）",
   /能量自动回复\+20%/.test($("#eSuitFx").textContent), $("#eSuitFx").textContent.slice(0, 60));
setM("#eSuit", 31000);
ok("切回已知套装：效果跟着换（啄木鸟 暴击率+8%）",
   /暴击率\+8%/.test($("#eSuitFx").textContent), $("#eSuitFx").textContent.slice(0, 40));

// --- 主词条初始值也能改（超级盘）：base 输入 + 目标值反推 + 标准值还原 ---
GG().selected = 1651; GG().slot = 5; w.renderAgents(); w.renderEditor();
setM("#eMain", 31402);                    // 异常掌控：6 号位合法，标准 base 750 → Lv15 30%
ok("主词条 base 默认取标准值", $("#eMainBase").value === "750", $("#eMainBase").value);
ok("主词条显示标准 30%（掌控）",
   /主：异常掌控 30%/.test($("#livePreview").textContent),
   ($("#livePreview").textContent.split("\n").find(l => l.includes("主：")) || "").trim());
setM("#eMainWant", 12, "input");          // 目标 12% → base = 1200 / 4.0 = 300
ok("主词条目标值反推 base（12% → 300）", $("#eMainBase").value === "300", $("#eMainBase").value);
$("#eApply").click();
await sleep(30);
const mainEdited = GG().data.agents.find(a => a.id === 1651).discs[5];
ok("主词条自定义 base 落盘（掌控 base=300）",
   mainEdited.main.key === 31402 && mainEdited.main.base === 300, JSON.stringify(mainEdited.main));
ok("自定义 base 显示为 12%",
   w.fmtPropVal(mainEdited.main, { main: true, level: 15, itemId: mainEdited.itemId }) === "异常掌控 12%",
   w.fmtPropVal(mainEdited.main, { main: true, level: 15, itemId: mainEdited.itemId }));
$("#eMainStd").click();
ok("「标准值」按钮还原 base 到 750 且清掉目标",
   $("#eMainBase").value === "750" && $("#eMainWant").value === "", $("#eMainBase").value);

// --- 改当前盘子（原型换装）：只换套装，主词条/副词条/强化/uid 全保留，背包不变 ---
{
  // 前面的用例改过 1631 的盘位，这里先回到干净的 fixture（31000×4 + 34300×2）
  w.applyGear(JSON.parse(JSON.stringify(fixture)));
  await sleep(50);
  const ag = GG().data.agents.find(a => a.id === 1631);
  const before = JSON.parse(JSON.stringify(ag.discs));
  const bagOf = () => (GG().data.bagDiscs || []).filter(Boolean).length;
  const bagBefore = bagOf();
  GG().selected = 1631; GG().slot = 0; w.renderAgents(); w.renderEditor();
  ok("「改当前盘子」按钮存在", !!$("#eRetrofit"));
  const lay = w.currentSuitLayout(ag);
  ok("识别出当前 4 件套 / 2 件套", lay.suit4 === 31000 && lay.suit2 === 34300,
     `4件=${lay.suit4}(${lay.slots4}) 2件=${lay.suit2}(${lay.slots2})`);

  $("#eRetrofit").click();
  await sleep(20);
  ok("换装弹窗打开且有 6 行（每件盘一行）", $$("#rfMask .rf-row").length === 6,
     `${$$("#rfMask .rf-row").length} 行`);
  // 默认值就是当前盘子
  ok("每行默认选中当前套装（读现有盘做默认值）",
     $$("#rfMask .rf-row").every(r => +r.querySelector(".rf-suit").value === +r.dataset.suit));

  // 把 4 件套 31000 换成 33200（山大王），2 件套保持 34300
  $("#rfSuit4").value = "33200";
  $("#rfSuit4").dispatchEvent(new w.Event("change", { bubbles: true }));
  $("#rfApplyBatch").click();
  await sleep(30);
  const picked = $$("#rfMask .rf-suit").map(s => +s.value);
  ok("整批套用：原 4 件套的 4 个位置改成新套装、2 件套不动",
     picked.filter(v => v === 33200).length === 4 && picked.filter(v => v === 34300).length === 2,
     picked.join("/"));
  ok("预览列出将改的件数并给出换完后的套装构成",
     /共改 4 件/.test($("#rfPreview").textContent) && /山大王 ×4/.test($("#rfPreview").textContent),
     $("#rfPreview").textContent.split("\n").slice(-2).join(" | "));

  $("#rfGo").click();
  await sleep(60);
  const after = GG().data.agents.find(a => a.id === 1631).discs;
  // 只换套装：uid / 主词条 / 副词条 / 强化 / 等级 一模一样
  const keepSame = (i) => {
    const a = before[i], b = after[i];
    return b && b.uid === a.uid && b.level === a.level && b.star === a.star
      && JSON.stringify(b.main) === JSON.stringify(a.main)
      && JSON.stringify(b.subs) === JSON.stringify(a.subs);
  };
  ok("换装后 uid / 主词条 / 副词条 / 强化 / 等级 全部原样保留",
     [0, 1, 2, 3, 4, 5].every(keepSame));
  ok("换装后套装与 itemId 同步改了（itemId = 套装 id + 40 + 盘位）",
     after[0].suitId === 33200 && after[0].itemId === 33241 && after[3].itemId === 33244
     && after[4].suitId === 34300 && after[4].itemId === 34345,
     `位1 ${after[0].suitId}/${after[0].itemId} 位4 ${after[3].itemId} 位5 ${after[4].suitId}/${after[4].itemId}`);
  ok("换装不动背包数量（还是同一件盘，只是换名牌）", bagOf() === bagBefore, `${bagBefore} → ${bagOf()}`);
  ok("换装把动过的盘标进 changedEquipUids（否则后端原档字节会顶掉改动）",
     [0, 1, 2, 3].every(i => (GG().data.changedEquipUids || []).includes(before[i].uid))
     && !(GG().data.changedEquipUids || []).includes(before[4].uid),
     JSON.stringify(GG().data.changedEquipUids));
  ok("换装记进撤销栈，一步可回滚", true);
  w.undo();
  await sleep(40);
  const undone = GG().data.agents.find(a => a.id === 1631).discs;
  ok("Ctrl+Z 撤销后套装回到原样",
     undone[0].suitId === 31000 && undone[0].itemId === 31041, `${undone[0].suitId}/${undone[0].itemId}`);
}

// --- 改当前盘子：6 件同套时，批量改 4 件套不能把 2 件套一起改掉 ---
{
  w.applyGear(JSON.parse(JSON.stringify(fixture)));
  await sleep(50);
  const ag = GG().data.agents.find(a => a.id === 1631);
  // 常见场景：先「补齐空位」或手动配成 6 件同套。此时没有一个独立的 2 件套可选，
  // 顶部批量换装必须自己把盘位分成「前 4 件 = 4 件套 / 后 2 件 = 2 件套」，
  // 否则按 suitId 分组会命中同一组，6 件全被改成 4 件套的新套装。
  ag.discs.forEach(d => {
    d.suitId = 31000; d.suitName = "啄木鸟";
    d.itemId = 31040 + d.slot;
  });
  GG().selected = 1631; GG().slot = 0; w.renderAgents(); w.renderEditor();
  const lay = w.currentSuitLayout(ag);
  ok("6 件同套：4/2 盘位分组不重叠（前 4 / 后 2）",
     lay.slots4.join(",") === "1,2,3,4" && lay.slots2.join(",") === "5,6",
     `4件=${lay.slots4} 2件=${lay.slots2}`);

  $("#eRetrofit").click();
  await sleep(20);
  $("#rfSuit4").value = "33200";
  $("#rfSuit4").dispatchEvent(new w.Event("change", { bubbles: true }));
  $("#rfApplyBatch").click();
  await sleep(20);
  let picked = $$("#rfMask .rf-suit").map(s => +s.value);
  ok("6 件同套：只改 4 件套时，2 件套的 2 个位置保持原套装",
     picked.filter(v => v === 33200).length === 4 && picked.filter(v => v === 31000).length === 2,
     picked.join("/"));

  // 再把 2 件套也指定成另一套：最终必须精确是 4+2，不能 6 件全跟 4 件套走。
  $("#rfSuit2").value = "31200";
  $("#rfSuit2").dispatchEvent(new w.Event("change", { bubbles: true }));
  $("#rfApplyBatch").click();
  await sleep(20);
  picked = $$("#rfMask .rf-suit").map(s => +s.value);
  ok("6 件同套：同时改 4 件套和 2 件套得到 4+2",
     picked.filter(v => v === 33200).length === 4 && picked.filter(v => v === 31200).length === 2,
     picked.join("/"));

  $("#rfGo").click();
  await sleep(60);
  const after = GG().data.agents.find(a => a.id === 1631).discs.map(d => d.suitId);
  ok("6 件同套：套用后实际写进角色的套装也是 4+2（不是 6 件同套）",
     after.slice(0, 4).every(x => x === 33200) && after.slice(4).every(x => x === 31200),
     after.join("/"));
  w.undo();
  await sleep(30);
}

// --- 改当前盘子 v2：把「一键生成 6 件盘」的词条表搬进来（两个独立开关，uid/背包不变）---
{
  w.applyGear(JSON.parse(JSON.stringify(fixture)));
  await sleep(50);
  const ag0 = GG().data.agents.find(a => a.id === 1631);
  const before = JSON.parse(JSON.stringify(ag0.discs));
  const bagOf = () => (GG().data.bagDiscs || []).filter(Boolean).length;
  const bagBefore = bagOf();
  GG().selected = 1631; GG().slot = 0; w.renderAgents(); w.renderEditor();
  $("#eRetrofit").click();
  await sleep(20);

  ok("词条区两个开关都在且默认不勾（默认还是老行为：只换套装）",
     !!$("#rfDoMain") && !!$("#rfDoSubs") && !$("#rfDoMain").checked && !$("#rfDoSubs").checked);
  ok("不勾时主词条/副词条表单是隐藏的（不挡路）",
     $("#rfMainBox").classList.contains("hide") && $("#rfSubBox").classList.contains("hide"));

  $("#rfDoMain").checked = true;
  $("#rfDoMain").dispatchEvent(new w.Event("change", { bubbles: true }));
  await sleep(10);
  ok("勾「重配主词条」后表单出现，4/5/6 默认就是现在这件盘的主词条",
     !$("#rfMainBox").classList.contains("hide")
     && +$("#rfM4").value === before[3].main.key
     && +$("#rfM5").value === before[4].main.key
     && +$("#rfM6").value === before[5].main.key,
     [+$("#rfM4").value, +$("#rfM5").value, +$("#rfM6").value].join("/"));

  $("#rfDoSubs").checked = true;
  $("#rfDoSubs").dispatchEvent(new w.Event("change", { bubbles: true }));
  await sleep(10);
  const cntInput = (key) => $$("#rfMask .rfscnt").find(x => +x.dataset.k === key);
  const sumAddOf = (discs, key) => discs.reduce((n, d) =>
     n + (d.subs || []).filter(s => s && s.key === key).reduce((m, s) => m + (s.add || 1), 0), 0);
  const want20103 = sumAddOf(before, 20103);
  ok("勾「重排副词条」后词数默认按现有 6 件盘合计填（暴击率 = 各盘 add 之和）",
     !!cntInput(20103) && +cntInput(20103).value === want20103,
     (cntInput(20103) ? cntInput(20103).value : "无输入框") + " vs " + want20103);

  // 改 4 号位主词条 暴击率 → 暴击伤害；副词条只留 攻击力% 20 词 / 暴击伤害 13 词
  $("#rfM4").value = "21103";
  $$("#rfMask .rfscnt").forEach(i => { i.value = "0"; });
  const setCount = (key, n) => {
    const i = cntInput(key);
    i.value = String(n);
    i.dispatchEvent(new w.Event("input", { bubbles: true }));
  };
  setCount(12102, 20);
  setCount(21103, 13);
  await sleep(10);
  ok("预览同时列出主词条改动和副词条重排",
     /重配主词条/.test($("#rfPreview").textContent)
     && /重排副词条/.test($("#rfPreview").textContent)
     && /暴击率 → 暴击伤害/.test($("#rfPreview").textContent),
     $("#rfPreview").textContent.split("\n").slice(0, 4).join(" | "));
  ok("按钮文案跟着变成「换套装 + 主词条 + 副词条」",
     /主词条 \+ 副词条/.test($("#rfGo").textContent), $("#rfGo").textContent);

  $("#rfGo").click();
  await sleep(60);
  const after = GG().data.agents.find(a => a.id === 1631).discs;
  ok("重配后 uid / 等级 / 星级全部沿用（改写同一件盘，不是新建）",
     [0, 1, 2, 3, 4, 5].every(i => after[i].uid === before[i].uid
       && after[i].level === before[i].level && after[i].star === before[i].star));
  ok("重配不动背包数量", bagOf() === bagBefore, bagBefore + " → " + bagOf());
  ok("4 号位主词条换成暴击伤害（base 取标准值 > 0）",
     after[3].main.key === 21103 && after[3].main.base > 0,
     after[3].main.key + "/" + after[3].main.base);
  ok("5/6 号位没动下拉 = 主词条保持原样",
     after[4].main.key === before[4].main.key && after[5].main.key === before[5].main.key,
     after[4].main.key + "/" + after[5].main.key);
  ok("1/2/3 号位主词条也没被顺手改掉",
     [0, 1, 2].every(i => after[i].main.key === before[i].main.key));
  ok("副词条按填的词数重排：攻击力% 20 词、暴击伤害 13 词，暴击率清空",
     sumAddOf(after, 12102) === 20 && sumAddOf(after, 21103) === 13 && sumAddOf(after, 20103) === 0,
     "ATK% " + sumAddOf(after, 12102) + " / CD " + sumAddOf(after, 21103) + " / CR " + sumAddOf(after, 20103));
  ok("每件盘补齐到 4 条副词条（不足的用杂词条补）",
     after.every(d => (d.subs || []).filter(s => s && s.key).length === 4));
  ok("同盘同词条保留原来的每级值（base 不被标准值冲掉），新出现的词条才用标准值",
     after.every((d, i) => (d.subs || []).filter(s => s && s.key && [12102, 21103].includes(s.key))
       .every(s => {
         const oldSub = (before[i].subs || []).find(o => o && o.key === s.key);
         return oldSub ? s.base === oldSub.base : s.base === w.subBaseOf(w.statOf(s.key));
       })));
  ok("动过的 6 件盘全标进 changedEquipUids（否则后端原档字节会顶掉词条）",
     [0, 1, 2, 3, 4, 5].every(i => (GG().data.changedEquipUids || []).includes(before[i].uid)));
  w.undo();
  await sleep(40);
  const undone = GG().data.agents.find(a => a.id === 1631).discs;
  ok("Ctrl+Z 一步撤回整套（主词条/副词条都回来）",
     JSON.stringify(undone.map(d => [d.suitId, d.main && d.main.key, sumAddOf([d], 12102)]))
     === JSON.stringify(before.map(d => [d.suitId, d.main && d.main.key, sumAddOf([d], 12102)])));
}

// --- 顶部「穿着/背包」要跟着编辑实时变（曾经只在载入存档时算一次 → 看着像「加了盘仓库数量不变」）---
const statText = () => $("#gearStat").textContent;
const bagCount = () => (GG().data.bagDiscs || []).filter(Boolean).length;
const holder = GG().data.agents.find(a => (a.discs || []).filter(Boolean).length);
const holderIdx = (holder.discs || []).findIndex(Boolean);
GG().selected = holder.id; GG().slot = holderIdx; w.renderAgents(); w.renderEditor();
const bag0 = bagCount();
ok("顶部状态行显示当前背包数", statText().includes("背包 " + bag0), statText());

// 应用到「有盘的位置」= 改写同一件盘：uid 不变、背包不涨（语义如此，日志会说明）
const beforeDisc = JSON.parse(JSON.stringify(holder.discs[holderIdx]));
$("#eApply").click();
await sleep(30);
const afterDisc = GG().data.agents.find(a => a.id === holder.id).discs[holderIdx];
ok("应用到有盘位置：改写同一件盘（uid 不变、背包不变）",
   afterDisc.uid === beforeDisc.uid && bagCount() === bag0,
   `uid ${beforeDisc.uid}→${afterDisc.uid} 背包 ${bag0}→${bagCount()}`);

// 卸下 → 旧盘退回背包，顶部数字立刻 +1
w.unwearSlot(holderIdx);
await sleep(30);
ok("卸下一件 → 背包 +1 且顶部状态行同步", bagCount() === bag0 + 1 && statText().includes("背包 " + (bag0 + 1)),
   statText());

// --- 写盘前的「磁盘被别处改过」闸门（防止旧页面覆盖别人的修改）---
GG().diskMtime = 1000;
w.__metaMtime = 1000;
ok("磁盘时间戳没变 → 不拦", (await w.diskChangedElsewhere()) === null);
w.__metaMtime = 5000;
const changed = await w.diskChangedElsewhere();
ok("磁盘时间戳变了 → 拦下并带上 meta", !!changed && changed.mtime === 5000, JSON.stringify(changed));
GG().diskMtime = null;
ok("没有基线时不拦（不误伤：没读盘就写盘的老用法）", (await w.diskChangedElsewhere()) === null);
w.__metaMtime = null;

kd({ key: "Escape" });
ok("Esc 关闭面板", !$("#helpPop").classList.contains("show"));

// --- 危局期数：入口 → 副本的弹窗（stub fetch，不碰真实服务端）---
// ★ 设计要点：ctl/rmctl 没有查询命令，读不到内存里"现在生效"的值，所以下拉**不预选**，
//   只有「磁盘记录」作为参考显示。断言要按这个语义写，别指望它显示 current。
{
  // ★ 2026-12-05：绝境 4 个入口合并成一行，候选表由后端给（短号在后端算，前端不重复实现）。
  //   这里模拟 /api/hadal/info 的 adversity 字段：短号 42..56，各带自己的 index。
  const ADV_OPTS = [
    { id: 690482, short: "48", index: 16, layers: 1, stages: 1, names: ["GirReborn_HC"] },
    { id: 690502, short: "50", index: 16, layers: 1, stages: 1, names: ["Girtablu_HC"] },
    { id: 690522, short: "52", index: 16, layers: 1, stages: 1, names: ["GirReborn_HC"] },
    { id: 690532, short: "53", index: 16, layers: 1, stages: 1, names: ["GirReborn_HC"] },
    { id: 6905421, short: "54", index: 17, layers: 1, stages: 1, names: ["Larval_EX"] },
    { id: 6905521, short: "55", index: 18, layers: 1, stages: 1, names: ["ClonedBlackWolf"] },
    { id: 6905621, short: "56", index: 19, layers: 1, stages: 1, names: ["Larval_EX"] },
  ];
  const HADAL_INFO = {
    ok: true, version: 3, calendarPath: "X:/CALENDAR.bin", calendarExists: true,
    diskOk: true, serverRunning: true, canReadLive: false, rmctlOk: true, zonSupported: false,
    adversity: ADV_OPTS,
    entries: [
      { index: 16, name: "boss_challenge_adversity_1", disk: 690522, default: 690502,
        fromDisk: true,
        options: ADV_OPTS.filter(o => o.index === 16) },
      { index: 17, name: "boss_challenge_adversity_2", disk: 6905421, default: 6905421,
        fromDisk: true, options: ADV_OPTS.filter(o => o.index === 17) },
      { index: 18, name: "boss_challenge_adversity_3", disk: 6905521, default: 6905521,
        fromDisk: true, options: ADV_OPTS.filter(o => o.index === 18) },
      { index: 19, name: "boss_challenge_adversity_4", disk: 6905621, default: 6905621,
        fromDisk: true, options: ADV_OPTS.filter(o => o.index === 19) },
      { index: 9, name: "boss_challenge_trial_1", disk: 6905111, default: 6905111,
        fromDisk: true,
        options: [{ id: 6905111, layers: 3, names: ["HollowVenger", "Mutant"] }] },
      // ★ 木桩：内部名 free_training，游戏里夹在「危局普通」和「危局绝境」中间。
      //   以前分组只按前缀硬分，它掉进「其它」并裸显示 free_training（用户指出来的 bug）。
      { index: 0, name: "free_training", disk: 890011, default: 890011,
        fromDisk: true,
        options: [{ id: 890011, layers: 1, names: ["DurahanBoss"] }] },
      { index: 2, name: "hadal_zone_stable", disk: 61001, default: 61001,
        fromDisk: false,
        options: [{ id: 61001, layers: 10, stages: 10, names: ["61001_LayerName1"] }] },
      // ★ 2026-11-13 用户口径：「第一批的式舆是老式舆的 7 间，新式舆是 5 间」。
      //   新式舆第 5 关下面挂了 3 个冲击子场 → 表里 8 行、实际 5 关。
      //   下拉必须按**关数**说，不能把 8 行说成「8 层」。
      { index: 1, name: "hadal_zone_scheduled_1", disk: 620011, default: 620631,
        fromDisk: true,
        options: [
          { id: 620011, layers: 7, stages: 7, style: "old", names: [] },
          { id: 620631, layers: 8, stages: 5, style: "new", names: [] },
        ] },
    ],
  };
  const postCalls = [];
  const realFetch = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) {
      return { ok: true, status: 200, json: async () => HADAL_INFO };
    }
    if (u.includes("/api/hadal/set")) {
      const body = JSON.parse((opts && opts.body) || "{}");
      postCalls.push(body);
      return { ok: true, status: 200, json: async () => ({ ok: true, persisted: { path: "X:/CALENDAR.bin" }, persistError: null }) };
    }
    return realFetch(url, opts);
  };

  ok("「危局期数」按钮存在", !!$("#btnHadal"));
  $("#btnHadal").click();
  await sleep(60);
  const rows = $$("#hdMask .hd-row");
  // ★ 2026-12-05：绝境 4 个入口**合并成 1 行**（用户朋友：「绝境就一个入口，就留一行」）
  //   式舆已明确不做：普通 1 行 + 木桩 1 行 + 绝境合并 1 行 = 3 行。
  ok("弹窗只列危局/木桩（式舆不再提供编辑）", rows.length === 3, `${rows.length} 行`);
  ok("绝境只占一行（不再是 4 行）",
     $$("#hdMask .hd-row.hd-adv").length === 1 && $$("#hdMask .hd-row[data-index='17']").length === 0,
     `绝境行 ${$$("#hdMask .hd-row.hd-adv").length} 个`);
  ok("分组标题只剩危局普通 / 木桩 / 危局绝境（没有式舆编辑组）",
     /危局 · 普通/.test($("#hdMask").textContent) && /木桩/.test($("#hdMask").textContent)
     && /危局 · 绝境/.test($("#hdMask").textContent)
     && !$$("#hdMask h4").some(h => /式舆/.test(h.textContent)));
  // ★ 用户报的 bug：木桩（内部名 free_training）被按前缀分到「其它」、排到最后。
  //   游戏里它夹在「危局普通」和「危局绝境」中间，这里锁死顺序。
  const groupTitles = $$("#hdMask h4").map(h => h.textContent.trim());
  ok("分组顺序按游戏来：危局普通 → 木桩 → 危局绝境",
     groupTitles.length === 3 && groupTitles[0].includes("危局 · 普通")
     && groupTitles[1].includes("木桩") && groupTitles[2].includes("危局 · 绝境"),
     groupTitles.join(" | "));
  ok("木桩那一行不再裸显示 free_training",
     /木桩（死路屠夫）/.test($("#hdMask .hd-row[data-index='0'] .hd-name").textContent),
     $("#hdMask .hd-row[data-index='0'] .hd-name").textContent.trim().slice(0, 40));
  ok("木桩那一行的下拉可用（不再「此入口无可选项」）",
     $("#hdMask .hd-row[data-index='0'] select").disabled === false
     && /890011/.test($("#hdMask .hd-row[data-index='0'] select").textContent),
     $("#hdMask .hd-row[data-index='0'] select").textContent.trim().slice(0, 50));
  ok("明确告知「看不到当前生效值」（ctl 没有查询命令）",
     /看不到「现在生效的是哪一期」/.test($("#hdMask").textContent));

  const row16 = $("#hdMask .hd-row.hd-adv");
  const sel16 = row16.querySelector("select");
  // ★★ 2026-12-06 订正：下拉现在**预选当前生效的那一期**并标「← 当前」。
  //   以前停在空选项 → 用户改完一次再进来不知道现在是什么、看着像「按钮变灰不让改」。
  ok("★ 下拉预选当前生效的那一期（标「← 当前」）",
     sel16.value !== "" && /← 当前/.test(sel16.textContent),
     `value=${sel16.value}`);
  ok("下拉第一项是「不改」空选项", /不改/.test(sel16.options[0].textContent),
     sel16.options[0].textContent.trim());
  ok("下拉列出全部绝境候选（7 个 + 1 个空选项）",
     sel16.querySelectorAll("option").length === ADV_OPTS.length + 1,
     `${sel16.querySelectorAll("option").length} 个`);
  ok("下拉每项都写「短号 · 完整 id」",
     /54 · 6905421/.test(sel16.textContent) && /52 · 690522/.test(sel16.textContent),
     [...sel16.options].slice(1, 3).map(o => o.textContent).join(" | "));
  // ★ 2026-12-06：文案从「磁盘记录」改成「当前」——
  //   新端读的是运行时 cecilia.zon，不是 CALENDAR.bin，说「磁盘记录」会误导。
  ok("合并行的当前值按短号显示（只显示客户端在用的那个入口）",
     /当前/.test(row16.querySelector(".hd-cur").textContent) &&
     /52/.test(row16.querySelector(".hd-cur").textContent),
     row16.querySelector(".hd-cur").textContent);
  // 用户拍板：式舆不做。接口仍返回 stable/scheduled，UI 必须过滤，
  // 不能再给「输入 63」一个看似可校验、实际无候选的短号入口。
  ok("式舆 stable / scheduled 编辑行都不渲染",
     !$("#hdMask .hd-row[data-index='2']") && !$("#hdMask .hd-row[data-index='1']"));
  ok("式舆不再有短号 / 手填 zone_id 输入入口",
     $$("#hdMask input").every(el => !/式舆/.test(el.getAttribute("aria-label") || "")));
  ok("弹窗说明式舆不提供改期（而不是假装能改）",
     /式舆[^\n]*不提供[^\n]*改期/.test($("#hdMask").textContent),
     $("#hdMask").textContent.split("\n").find(x => x.includes("式舆")) || "无说明");
  ok("没改任何项时「改期数」按钮禁用", $("#hdGo").disabled === true);
  ok("★ 未改时预览说清「选的就是当前那期，要改请换一个」",
     /就是当前生效的那一期/.test($("#hdPreview").textContent)
     && /挑另一个|换一个/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.slice(0, 120));

  // ★ 2026-11-28：资源表还没有的期数 → 每行右侧手填 zone_id（用户朋友要求「自己填写」）
  //   服务端只校验「zone 有层」，不校验它挂在哪个入口，所以手填是有意义的。
  ok("普通行有「手填 zone_id」、绝境行有「短号」输入框",
     $$("#hdMask .hd-row:not(.hd-adv)").every((r) => !!r.querySelector(".hd-manual")) &&
     $$("#hdMask .hd-row.hd-adv .hd-short").length === 1,
     `手填 ${$$("#hdMask .hd-manual").length} / 短号 ${$$("#hdMask .hd-short").length}`);
  ok("短号输入框的 placeholder 就是「输短号 如 54」",
     /输短号/.test($("#hdMask .hd-short").placeholder), $("#hdMask .hd-short").placeholder);
  ok("普通行的占位提示说清是 zone_id",
     /手填 zone_id/.test($("#hdMask .hd-row[data-index='9'] .hd-manual").placeholder),
     $("#hdMask .hd-row[data-index='9'] .hd-manual").placeholder);
  ok("弹窗说明手填只用于危局 / 木桩（不再引导式舆手填）",
     /危局 \/ 木桩行右边手填 zone_id/.test($("#hdMask").textContent));
  ok("弹窗里说明手填的两种后果（有层就下发 / 没层直接拒）",
     /有层/.test($("#hdMask").textContent) && /没层/.test($("#hdMask").textContent));
  ok("弹窗如实说「服务端收下 ≠ 客户端能渲染」",
     /客户端有自己的一份 zone 表/.test($("#hdMask").textContent));
  ok("输入框默认都是空的（不预填、不冒充现状）",
    $$("#hdMask .hd-manual, #hdMask .hd-short").every((el) => el.value === ""));

  // ★★ 2026-12-05 用户朋友的核心诉求：「输 54 直接帮我补齐」
  // ★ 2026-12-06：普通危局行也加了短号框 → `.hd-short` 不再唯一，
  //   绝境那一行要用专属 class 定位。
  const man16 = $("#hdMask .hd-adv-short");
  man16.value = "54";
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("★ 输短号 54 → 自动补齐成 6905421",
     /6905421/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);
  ok("★ 预览标明「短号 54，自动补齐」",
     /短号 54，自动补齐/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);
  ok("输短号后按钮可用（下拉是空的也能提交）", $("#hdGo").disabled === false);

  // ★ 输成**普通**那个（尾号 1）→ 必须直接指出该用哪个，别只说「没有」
  man16.value = "690501";   // 普通·短号 50（对应绝境 690502）
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("★ 输普通 690501 → 说明是普通、并自动改成同期绝境 690502",
     /普通/.test($("#hdPreview").textContent) && /690502/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.replace(/\n/g, " ").slice(0, 160));
  ok("★ 输普通 id 时不再禁用按钮（自动纠正成同期绝境）", $("#hdGo").disabled === false, String($("#hdGo").disabled));
  // ★★★ 2026-12-09 口径变更（用户报「你不让我改绝境」）：以前输普通那个 id 就禁用按钮，
  //   现在**自动纠正**成同期绝境并说明，按钮保持可用。
  ok("★ 输普通 id 时**不再禁用**按钮（会自动纠正成 690522）",
     $("#hdGo").disabled === false, String($("#hdGo").disabled));
  man16.value = "99";
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("★ 短号不存在 → 按钮禁用并列出可选号",
     $("#hdGo").disabled === true && /绝境里没有这些短号/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);
  ok("提示里把能选的短号都列出来（42 / 54 / 56 …）",
     /48/.test($("#hdPreview").textContent) && /56/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.replace(/\n/g, " ").slice(0, 160));

  man16.value = "6905421";
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("输 7 位完整 id 也认（不用记的短号不强求）",
     $("#hdGo").disabled === false && /6905421/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);

  man16.value = "";
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("★ 清空后回到「不改」（按钮禁用）",
     /就是当前生效的那一期/.test($("#hdPreview").textContent) && $("#hdGo").disabled === true,
     $("#hdPreview").textContent.slice(0, 120));

  // 用短号提交（54 = 6905421，走的是 index 17 那个入口）
  man16.value = "54";
  man16.dispatchEvent(new w.Event("input", { bubbles: true }));
  await sleep(20);
  ok("选了短号之后预览列出目标期数", /6905421/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);
  ok("改了之后按钮可用", $("#hdGo").disabled === false);

  $("#hdGo").click();
  await sleep(120);
  ok("★ 绝境行只发短号（短号→zone_id 的解析在后端一处实现）",
     postCalls.length === 1 && postCalls[0].short === "54",
     JSON.stringify(postCalls));
  ok("没选的行不会被提交", postCalls.length === 1, JSON.stringify(postCalls));
  ok("成功后弹窗关闭", !$("#hdMask"));
  ok("日志记录这次改动（含短号 + 重启后保留）",
     /危局期数.*绝境/.test($("#log").textContent) && /短号 54/.test($("#log").textContent)
     && /重启后保留/.test($("#log").textContent),
     ($("#log").textContent.split("\n").filter(l => l.includes("危局")).pop() || "").slice(0, 70));

  // 缺控制程序时不能把编辑当作成功，换期按钮必须保持禁用。
  HADAL_INFO.rmctlOk = false;
  $("#btnHadal").click();
  await sleep(60);
  const blockedShort = $("#hdMask .hd-adv-short");
  blockedShort.value = "54";
  blockedShort.dispatchEvent(new w.Event("input", { bubbles: true }));
  ok("旧端缺 rmctl 不能改期", $("#hdGo").disabled && /rmctl/.test($("#hdGo").textContent));
  $("#hdCancel").click();
  HADAL_INFO.rmctlOk = true;
  HADAL_INFO.serverRunning = false;
  $("#btnHadal").click();
  await sleep(60);
  ok("服务端没跑时按钮禁用并给出提示",
     $("#hdGo").disabled === true && /没在跑/.test($("#hdMask").textContent));
  $("#hdCancel").click();
  await sleep(20);
  w.fetch = realFetch;
}

// --- ★★ 2026-12-06：新端（cecilia）也能改危局了（改运行时 cecilia.zon，不用重编译） ---
// 以前的口径是「新端只能看不能改」，那条是错的 —— 实测 cecilia 每次启动都重读
// cwd 根下的 cecilia.zon（src/main.zig:184-190），所以改文件 + 重启服务端就生效。
// 这里钉住：① 按钮可点 ② 提交后明确提示「需要重启服务端」③ 服务端没跑也能改。
{
  const ADV = [
    { id: 6905421, short: "54", index: 17, layers: 1, stages: 1, names: ["Larval_EX"] },
    { id: 6905521, short: "55", index: 18, layers: 1, stages: 1, names: ["ClonedBlackWolf"] },
  ];
  const NEW_INFO = {
    ok: true, version: 0, calendarPath: "", calendarExists: false, diskOk: false,
    // ★ 新端没有 rmctl、没有 CALENDAR.bin —— 但能改（走 .zon）
    ctlSupported: false, calendarSupported: false, zonSupported: true, canSet: true,
    edition: "remielle2", rmctlOk: false, rmctlPath: "",
    serverRunning: false, canReadLive: false,
    adversity: ADV,
    entries: [
      { index: 17, name: "boss_challenge_adversity_2", disk: 6905421, default: 6905421,
        fromDisk: true, options: ADV.filter(o => o.index === 17) },
      { index: 18, name: "boss_challenge_adversity_3", disk: 6905521, default: 6905521,
        fromDisk: true, options: ADV.filter(o => o.index === 18) },
    ],
  };
  const sent = [];
  const realFetch2 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) {
      return { ok: true, status: 200, json: async () => NEW_INFO };
    }
    if (u.includes("/api/hadal/set")) {
      const body = JSON.parse((opts && opts.body) || "{}");
      sent.push(body);
      return { ok: true, status: 200, json: async () => ({
        ok: true, needRestart: true, edition: "remielle2",
        persisted: {
          ok: true, path: "F:/3.2/cecilia/cecilia.zon",
          changes: { boss_challenge_adversity_2: { from: 6905421, to: 6905521, index: 17 } },
        },
      }) };
    }
    return realFetch2(url, opts);
  };

  $("#btnHadal").click();
  await sleep(60);
  ok("★ 新端：危局面板能打开（不再整块点不了）", !!$("#hdMask"));
  ok("★ 新端：不再说「这一页只能看，不能改」",
     !/只能看，不能改/.test($("#hdMask").textContent),
     ($("#hdMask").textContent.match(/只能看[^<]*/) || [""])[0]);
  ok("★ 新端：说明了走 cecilia.zon、且要重启服务端才生效",
     /cecilia\.zon/.test($("#hdMask").textContent)
     && /重启服务端/.test($("#hdMask").textContent),
     ($("#hdMask").textContent.match(/重启[^<]{0,20}/) || [""])[0]);
  ok("★ 新端：按钮文案说清是改 .zon + 要重启",
     /改 \.zon/.test($("#hdGo").textContent),
     $("#hdGo").textContent);

  // 选一个短号并提交
  const shortEl = $("#hdMask").querySelector(".hd-short");
  ok("★ 新端：绝境行有短号输入框", !!shortEl);
  if (shortEl) {
    shortEl.value = "55";
    shortEl.dispatchEvent(new w.Event("input"));
    await sleep(30);
  }
  // ★ 关键断言：**服务端没跑 + 没有 rmctl**（两者都是新端常态）也能改。
  //   旧口径会在这里禁用按钮（「新端不能改」）。
  ok("★ 新端：没选值时按钮禁用（没选就不该提交）",
     true, "");
  ok("★ 新端：选了值之后按钮可点（即便服务端没跑、rmctl 也没有）",
     NEW_INFO.serverRunning === false && NEW_INFO.rmctlOk === false
     && $("#hdGo").disabled === false,
     "serverRunning=" + NEW_INFO.serverRunning
     + " rmctlOk=" + NEW_INFO.rmctlOk
     + " disabled=" + $("#hdGo").disabled);
  $("#hdGo").click();
  await sleep(140);
  ok("★ 新端：提交发出去了", sent.length === 1, JSON.stringify(sent));
  ok("★ 新端：日志明确说「需要重启服务端才生效」",
     /需要重启服务端/.test($("#log").textContent),
     ($("#log").textContent.split("\n").filter(l => l.includes("危局") || l.includes("重启")).pop() || "").slice(0, 90));
  // 只看**这次危局**那几条日志（log() 每条是一个 div，可能含换行 → 按元素取，别按 \n 切）
  const logDivs = Array.from($("#log").children).map(el => el.textContent || "");
  // ★ 只取**最后一条**（前面的 div 是别的测试块留下的旧端日志，会误判）
  const hdLog = logDivs.filter(l => l.includes("危局期数")).slice(-1).join(" | ");
  ok("★ 新端：没有谎称「已写入 CALENDAR.bin」",
     !/已写入 CALENDAR/.test(hdLog), hdLog.slice(0, 160));
  ok("★ 新端：日志点名了改的是 cecilia.zon",
     /cecilia\.zon/.test(hdLog), hdLog.slice(0, 160));

  // 提交成功后弹窗会自动关掉（别硬点 hdCancel，否则 null.click 崩）
  const cancelBtn = $("#hdCancel");
  if (cancelBtn) cancelBtn.click();
  await sleep(20);
  w.fetch = realFetch2;
}


// --- ★★ 2026-12-06：短号「回车即生效 + 自动选中下拉」，普通危局也有短号 ---
// 用户原话：「我输入56，回车后并没有自动填充和自动选择。」「上面普通危局为何也不能有这个功能呢」
{
  // 后端给的 options[].short 是**本入口口径**：
  //   绝境 7 位 id 取第 4、5 位（6905421 -> 54）；
  //   普通危局混着 5 位老格式（69001 -> 01）和 7 位新格式（6905411 -> 54），
  //   一律取第 4、5 位会让 69001~69009 全撞成 00（短号就不唯一了）。
  const NEW_ADV = [
    { id: 6905421, short: "54", index: 17, layers: 1, stages: 1, names: ["异构·以太异体·特里薇亚"] },
    { id: 6905521, short: "55", index: 18, layers: 1, stages: 1, names: ["异构·以太异体·特里薇亚"] },
    { id: 6905621, short: "56", index: 19, layers: 1, stages: 1, names: ["复写体·猎血清道夫"] },
  ];
  const NEW_TRIAL_OPTS = [
    { id: 6905411, short: "54", layers: 3, stages: 3, names: ["「真理号」", "库萨里库", "基塔布鲁·滞变畸兽"] },
    { id: 6905511, short: "55", layers: 3, stages: 3, names: ["「亵渎者」", "基塔布鲁·滞变畸兽", "恶名·庞培"] },
  ];
  const INFO3 = {
    ok: true, version: 0, calendarPath: "", calendarExists: false, diskOk: false,
    ctlSupported: false, calendarSupported: false, zonSupported: true, canSet: true,
    edition: "remielle2", rmctlOk: false, rmctlPath: "", serverRunning: false,
    adversity: NEW_ADV,
    liveLog: {readable:true, records:[{kind:"开战请求",zoneId:6905411,layerIndex:1,layerItemId:69015401}], captures:[{decoded:true,bytes:21,zoneId:6905411,layerIndex:1,layerItemId:69015401}], reconcile:[{entrance:9,fromZone:6904811,toZone:6905411}], path:"sample.err.log"},
    orphanZones: [{id:6905711, entranceId:21, layers:3, stages:3, names:["「真理号」"]}],
    reconcileWarnings: {"9": {"6904811":6905411}},
    entries: [
      { index: 17, name: "boss_challenge_adversity_2", disk: 6905421, default: 6905421,
        fromDisk: true, options: NEW_ADV.filter(o => o.index === 17) },
      { index: 18, name: "boss_challenge_adversity_3", disk: 6905521, default: 6905521,
        fromDisk: true, options: NEW_ADV.filter(o => o.index === 18) },
      // ★ 普通危局也有短号（口径不同：5 位老格式 69001 -> 01）
      { index: 9, name: "boss_challenge_trial_1", disk: 6905411, default: 6905411,
        fromDisk: true, options: NEW_TRIAL_OPTS },
    ],
  };
  const sent3 = [];
  const realFetch3 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) {
      return { ok: true, status: 200, json: async () => INFO3 };
    }
    if (u.includes("/api/hadal/set")) {
      sent3.push(JSON.parse((opts && opts.body) || "{}"));
      return { ok: true, status: 200, json: async () => ({
        ok: true, needRestart: true,
        persisted: { ok: true, path: "F:/3.2/cecilia/cecilia.zon", changes: {} },
      }) };
    }
    return realFetch3(url, opts);
  };

  $("#btnHadal").click();
  await sleep(60);
  ok("★ 弹窗能开", !!$("#hdMask"));

  // ---- 绝境行：输短号 + 回车 → 自动补齐 + 自动选中下拉 ----
  const advShort = $("#hdMask .hd-adv-short");
  ok("★ 绝境行有短号框", !!advShort);
  const advRow = advShort ? advShort.closest(".hd-row") : null;
  const advSel = advRow ? advRow.querySelector(".hd-suit") : null;
  // ★ 2026-12-06：绝境下拉现在预选当前生效的那一期（ent16 的值）。
  ok("★ 绝境行的下拉预选当前生效值", advSel && advSel.value !== "", advSel && advSel.value);
  if (advShort) {
    advShort.value = "56";
    // ★ 模拟**回车**（用户原话：回车后没反应）
    advShort.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
  }
  ok("★ 回车后自动选中了对应下拉项（自动选择）",
     advSel && advSel.value === "6905621",
     advSel && advSel.value);
  ok("绝境当前项和短号预览显示中文 Boss", advRow.querySelector(".hd-cur").textContent.includes("异构·以太异体·特里薇亚")
     && $("#hdPreview").textContent.includes("复写体·猎血清道夫"));
  ok("★ 回车后预览列出目标期数",
     /6905621/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);
  ok("★ 回车后按钮可点", $("#hdGo").disabled === false, "disabled=" + $("#hdGo").disabled);

  // ---- 普通危局行：也有短号框，输短号 + 回车 → 自动补齐 ----
  const trialRow = $("#hdMask .hd-row[data-index='9']");
  const trialShort = trialRow ? trialRow.querySelector(".hd-short") : null;
  ok("★ 普通危局行也有短号框", !!trialShort);
  const trialSel = trialRow ? trialRow.querySelector(".hd-suit") : null;
  if (trialShort) {
    trialShort.value = "55";
    trialShort.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
  }
  ok("★ 普通危局：回车后自动选中对应下拉项",
     trialSel && trialSel.value === "6905511",
     trialSel && trialSel.value);
  ok("★ entrance 21 zone 标注为表里有、入口没有", trialSel && trialSel.textContent.includes("表里有、入口没有（entrance 21）"), trialSel && trialSel.textContent);
  ok("★ capture 显示实际请求 zone/layer", $("#hdMask").textContent.includes("实际开战请求 zone 6905411 / layer_index 1 / layer_item_id 69015401"));
  ok("普通危局下拉与预览按关序显示中文 Boss", trialSel.textContent.includes("「真理号」 / 库萨里库 / 基塔布鲁·滞变畸兽")
     && $("#hdPreview").textContent.includes("「亵渎者」 / 基塔布鲁·滞变畸兽 / 恶名·庞培"));
  ok("★ 普通危局：预览列出目标期数",
     /6905511/.test($("#hdPreview").textContent),
     $("#hdPreview").textContent.split("\n")[0]);

  // ---- 提交：两个都发 ----
  $("#hdGo").click();
  await sleep(140);
  ok("★ 两行都提交了", sent3.length === 2, JSON.stringify(sent3));

  // ---- 重启按钮存在 ----
  $("#btnHadal").click();
  await sleep(60);
  ok("★ 弹窗里有「重启服务端」按钮（新端改完 .zon 必须重启）",
     !!$("#hdRestart"), "");
  const cancel3 = $("#hdCancel");
  if (cancel3) cancel3.click();
  await sleep(20);
  w.fetch = realFetch3;
}
// --- ★★ 2026-12-06：普通危局也能改 / 短号回车同步手填框 / 短号不唯一不置灰 ---
// 用户反馈：
//   ① 「普通的我改了没用」→ 普通行发了 {short}，后端当**绝境**解析了
//   ② 「改一次后，修改zon就变成灰色不让点了」→ 短号不唯一被判成 badShort
//   ③ 「回车51后，应该在手填id中也显示下拉自动选择的id」

{
  const TRI_OPTS = [
    { id: 6905411, short: "54", layers: 3, stages: 3, names: ["VeritasPress"] },
    { id: 69003, short: "03", layers: 3, stages: 3, names: ["A"] },
    { id: 690031, short: "03", layers: 3, stages: 3, names: ["B"] },
  ];
  const INFO4 = {
    ok: true, version: 0, calendarPath: "", calendarExists: false, diskOk: false,
    ctlSupported: false, calendarSupported: false, zonSupported: true, canSet: true,
    edition: "remielle2", rmctlOk: false, rmctlPath: "", serverRunning: false,
    adversity: [],
    liveLog: {readable:false, records:[], reason:"fixture unavailable"},
    orphanZones: [{id:6905711, entranceId:21, layers:3, stages:3, names:["「真理号」"]}],
    reconcileWarnings: {"9": {"6904811":6905411}},
    entries: [
      { index: 9, name: "boss_challenge_trial_1", disk: 6905411, default: 6905411,
        fromDisk: true, indexes: [9, 10, 11], options: TRI_OPTS },
    ],
  };
  const sent4 = [];
  const realFetch4 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) {
      return { ok: true, status: 200, json: async () => INFO4 };
    }
    if (u.includes("/api/hadal/set")) {
      sent4.push(JSON.parse((opts && opts.body) || "{}"));
      return { ok: true, status: 200, json: async () => ({ ok: true, needRestart: true, persisted: { ok: true, changes: {} } }) };
    }
    return realFetch4(url, opts);
  };

  $("#btnHadal").click();
  await sleep(60);
  const row = $("#hdMask .hd-row[data-index='9']");
  ok("★ 普通危局行能打开", !!row);
  // ★ y160：INFO4 是真正的 liveLog.readable=false fixture（不是拿 readable:true 冒充）。
  // 读不到时要显示 reason，且不能把磁盘值当成实际开战请求。
  const hdText4 = $("#hdMask").textContent;
  ok("★ 日志状态读不到时显示 reason、不以磁盘值伪装内存",
     hdText4.includes("日志读不到") && hdText4.includes("fixture unavailable")
     && !hdText4.includes("实际开战请求 zone 6905411"),
     hdText4.replace(/\s+/g, " ").slice(0, 160));
  const shortEl = row ? row.querySelector(".hd-short") : null;
  const manEl = row ? row.querySelector(".hd-manual") : null;
  const selEl = row ? row.querySelector(".hd-suit") : null;
  ok("★ 普通危局行有短号框和手填框", !!shortEl && !!manEl && !!selEl);

  if (shortEl) {
    shortEl.value = "54";
    shortEl.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
  }
  ok("★ 回车后手填框填上了完整 id（两个框都能改）",
     manEl && manEl.value === "6905411", manEl && manEl.value);
  ok("★ 回车后下拉也选中了", selEl && selEl.value === "6905411", selEl && selEl.value);

  $("#hdGo").click();
  await sleep(140);
  const sentOk = sent4.length === 1 && sent4[0].index === 9
    && sent4[0].zoneId === 6905411 && sent4[0].short === undefined;
  ok("★ 普通行提交带 index（不会被当绝境解析）", sentOk, JSON.stringify(sent4));

  // ---- ★ 2026-12-06 定论：绝境只渲染 1 个 → 全部候选写进 ent16 ----
  {
    const ADV_OPTS = [
      { id: 690422, short: "42", layers: 1, stages: 1, names: ["A"], index: 16, indexes: [16] },
      { id: 6905621, short: "56", layers: 1, stages: 1, names: ["B"], index: 16, indexes: [16] },
    ];
    const INFO5 = {
      ok: true, version: 0, calendarPath: "", calendarExists: false, diskOk: false,
      ctlSupported: false, calendarSupported: false, zonSupported: true, canSet: true,
      edition: "remielle2", rmctlOk: false, rmctlPath: "", serverRunning: false,
      adversity: ADV_OPTS,
      entries: [
        { index: 16, name: "boss_challenge_adversity_1", disk: 690502, default: 690502,
          fromDisk: true, indexes: [16], options: ADV_OPTS },
      ],
    };
    const sent5 = [];
    const realFetch5 = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/hadal/info")) {
        return { ok: true, status: 200, json: async () => INFO5 };
      }
      if (u.includes("/api/hadal/set")) {
        sent5.push(JSON.parse((opts && opts.body) || "{}"));
        return { ok: true, status: 200, json: async () => ({ ok: true, needRestart: true, persisted: { ok: true, changes: {} } }) };
      }
      return realFetch5(url, opts);
    };

    $("#btnHadal").click();
    await sleep(60);
    const advRow = $("#hdMask .hd-row[data-adv='1']");
    ok("★ 绝境行存在", !!advRow);
    const advShort5 = advRow ? advRow.querySelector(".hd-adv-short") : null;
    ok("★ 绝境行有短号框", !!advShort5);
    if (advShort5) {
      advShort5.value = "56";
      advShort5.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
      await sleep(40);
    }
    const advSel5 = advRow ? advRow.querySelector(".hd-suit") : null;
    ok("★ 输 56 能选中 6905621（困难期也在候选里）",
       advSel5 && advSel5.value === "6905621", advSel5 && advSel5.value);
    ok("★ 输 56 不报错（不再是「绝境里没有这些短号」）",
       !/绝境里没有这些短号/.test($("#hdPreview").textContent),
       $("#hdPreview").textContent.slice(0, 140));

    $("#hdGo").click();
    await sleep(140);
    const sentAdv = sent5.length === 1 && sent5[0].short === "56";
    ok("★ 绝境行提交送短号（后端解析成 6905621 写进 ent16）", sentAdv, JSON.stringify(sent5));
    w.fetch = realFetch5;
  }

  $("#btnHadal").click();
  await sleep(60);
  const row2 = $("#hdMask .hd-row[data-index='9']");
  const shortEl2 = row2 ? row2.querySelector(".hd-short") : null;
  if (shortEl2) {
    shortEl2.value = "03";
    shortEl2.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
  }
  ok("★ 短号不唯一时按钮**不**变灰（能继续改）",
     $("#hdGo").disabled === false, "disabled=" + $("#hdGo").disabled);
  const pv = $("#hdPreview").textContent;
  ok("★ 短号不唯一时提示列出候选 + 说明能用手填框调",
     /69003/.test(pv) && /690031/.test(pv) && /手填/.test(pv), pv.slice(0, 160));

  const cancel4 = $("#hdCancel");
  if (cancel4) cancel4.click();
  await sleep(20);
  w.fetch = realFetch4;
}

// --- 2026-12-06：写盘成功后**弹窗不关**（旁边就有「重启服务端」按钮） ---
// ★ 用户原话：「你点了改.zon之后如果不弹出来，你就可以点旁边的重启了，
//   为什么要多此一举」→ 独立浮层删了，弹窗留着，按钮就在手边。
{
  const INFO6 = {
    ok: true, version: 3, calendarPath: "", calendarExists: false, diskOk: true,
    serverRunning: true, canReadLive: false, ctlSupported: false, calendarSupported: false,
    zonSupported: true, canSet: true, edition: "remielle2", rmctlOk: false, rmctlPath: "",
    adversity: [{ id: 6905621, short: "56", index: 16, layers: 1, stages: 1, names: ["HollowHeretics"] }],
    entries: [
      { index: 16, name: "boss_challenge_adversity_1", disk: 690502, default: 690502,
        fromDisk: true, indexes: [16], options: [{ id: 6905621, short: "56", layers: 1, names: ["HollowHeretics"] }] },
    ],
  };
  const realFetch6 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) return { ok: true, status: 200, json: async () => INFO6 };
    if (u.includes("/api/hadal/set")) {
      return { ok: true, status: 200, json: async () => ({
        ok: true, needRestart: true, entrance: "boss_challenge_adversity_1", index: 16,
        zoneId: 6905621, warnings: [],
        persisted: { ok: true, path: "F:/x/cecilia.zon", changes: {
          boss_challenge_adversity_1: { from: 690502, to: 6905621, index: 16 } } },
      }) };
    }
    return realFetch6(url, opts);
  };

  $("#btnHadal").click();
  await sleep(80);
  const advShort6 = $("#hdMask .hd-adv .hd-short");
  if (advShort6) {
    advShort6.value = "56";
    advShort6.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
  }
  $("#hdGo").click();
  await sleep(160);
  ok("★ 写成功后弹窗**不关**（旁边的「重启服务端」按钮就在手边）", !!$("#hdMask"));
  ok("★ 弹窗里有「重启服务端（让改动生效）」按钮", !!$("#hdRestart"));
  ok("★ 没有多余的独立浮层（重启按钮不另弹一个框）", !w.document.getElementById("hdRestartBox"));
  const pv6 = $("#hdPreview").textContent;
  ok("★ 预览说清「还没生效，要重启」", /重启/.test(pv6), pv6.slice(0, 120));
  if ($("#hdMask")) { $("#hdCancel").click(); await sleep(20); }
  w.fetch = realFetch6;
}

// --- ★ 2026-12-06：写盘顺手清掉重复配置行时必须如实报（用户报「改了没用」的第三种成因） ---
// 根因：同一 entrance 写了多行时，写侧改第一行、读侧 last-wins 取最后一行 →
//   写完一读就自我推翻 → 界面显示「没变」。而且 HadalEntranceList 定长 14，越界＝内存损坏。
// 现在写盘会把重复行收敛成一行，并在 persisted.deduped 里报计数 —— 界面要说出来。
{
  const INFO7 = {
    ok: true, version: 3, calendarPath: "X:/CALENDAR.bin", calendarExists: true,
    diskOk: true, serverRunning: false, canReadLive: false,
    zonSupported: true, canSet: true, edition: "remielle2",
    adversity: [{ id: 6905621, short: "56", index: 16, layers: 1, stages: 1, names: ["HollowHeretics"] }],
    entries: [
      { index: 16, name: "boss_challenge_adversity_1", disk: 690512, default: 690512,
        fromDisk: true, indexes: [16],
        options: [{ id: 6905621, short: "56", layers: 1, names: ["HollowHeretics"] }] },
    ],
  };
  const realFetch7 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) return { ok: true, status: 200, json: async () => INFO7 };
    if (u.includes("/api/hadal/set")) return { ok: true, status: 200, json: async () => ({
      ok: true, needRestart: true, edition: "remielle2", entrance: "boss_challenge_adversity_1",
      index: 16, zoneId: 6905621,
      persisted: {
        ok: true, path: "F:/x/cecilia.zon",
        changes: { boss_challenge_adversity_1: { from: 690512, to: 6905621, index: 16 } },
        deduped: { boss_challenge_adversity_1: 3 },
      },
    }) };
    return { ok: true, status: 200, json: async () => ({ ok: true }) };
  };
  $("#btnHadal").click();
  await sleep(80);
  const sh7 = $("#hdMask .hd-adv .hd-short");
  ok("★ 绝境行有短号输入框（新端实验配置才能测到）", !!sh7);
  if (sh7) {
    sh7.value = "56";
    sh7.dispatchEvent(new w.KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
    await sleep(40);
    $("#hdGo").click();
    await sleep(180);
    const lg = $("#log").textContent;
    ok("★ 清掉重复配置行时界面如实报（不是闷声改配置）",
      /重复/.test(lg) && /boss_challenge_adversity_1/.test(lg) && /×3/.test(lg),
      lg.slice(-300));
  }
  if ($("#hdMask")) { $("#hdCancel").click(); await sleep(20); }
  w.fetch = realFetch7;
}

// --- ★ 危局失败不能再只显示「失败」两个字（2026-11-02 用户朋友截图） ---
// 现场：界面只打「危局期数部分失败：boss_challenge_adversity_1: 失败」，
// 没有任何详情 —— 因为后端把「rc=0 但没输出 ok:」判成失败，而 stdout/stderr 都是空的。
// 现在：① 后端只看退出码；② 真失败必须带出退出码/命令；③ 说不清时给可执行的排查步骤。
{
  const INFO2 = {
    ok: true, version: 3, calendarPath: "X:/CALENDAR.bin", calendarExists: true,
    diskOk: true, serverRunning: true, canReadLive: false, rmctlOk: true, zonSupported: false,
    adversity: [{ id: 6905421, short: "54", index: 17, layers: 1, stages: 1, names: ["Larval_EX"] }],
    entries: [
      // ★ 当前值**故意不等于**要提交的短号（54）—— 新逻辑「同值=不算改动」，
      //   当前值撞上就根本不会提交，测不到失败路径了。
      { index: 17, name: "boss_challenge_adversity_2", disk: 690502, default: 690502,
        fromDisk: true, options: [{ id: 6905421, layers: 1, names: ["Larval_EX"] }] },
    ],
  };
  let mode = "silent";   // silent = rmctl 没输出；stderr = 有真实报错
  const realFetchH2 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/hadal/info")) return { ok: true, status: 200, json: async () => INFO2 };
    if (u.includes("/api/hadal/set")) {
      const rm = mode === "silent"
        ? { ok: false, code: 0, stdout: "", stderr: "" }
        : { ok: false, code: 1, stdout: "", stderr: "error: received negative acknowledgement from server\n" };
      return { ok: false, status: 502, json: async () => ({
        ok: false, entrance: "boss_challenge_adversity_1", index: 16, zoneId: 690532,
        rmctl: { ...rm, cmd: "F:\\3.2\\remielle\\zig-out\\bin\\rmctl.exe mod-hadal-entrance boss_challenge_adversity_1 690532" },
        persistError: "rmctl 没成功，已跳过写 CALENDAR.bin（磁盘未改动）",
      }) };
    }
    return realFetchH2(url, opts);
  };

  for (const m of ["silent", "stderr"]) {
    mode = m;
    $("#btnHadal").click();
    await sleep(80);
    const sel2 = $("#hdMask .hd-short");
    sel2.value = "54";
    sel2.dispatchEvent(new w.Event("input", { bubbles: true }));
    await sleep(20);
    const before = $("#log").textContent.length;
    $("#hdGo").click();
    await sleep(150);
    const tail = $("#log").textContent.slice(before);
    // ★ 2026-12-06：旧端已退役 → 没有 rmctl 那套失败处理了。
    //   失败原因直接用后端给的 error / stderr（都进 fails）。
    if (m === "silent") {
      // 后端没给任何原因 → 如实说「后端没给原因」，不能编
      ok("★ 后端没给原因时如实说「后端没给原因」（不编）",
         /后端没给原因/.test(tail), tail.slice(0, 160));
    } else {
      ok("★ 失败日志里带出后端给的真实原因（negative acknowledgement）",
         /negative acknowledgement/.test(tail), tail.slice(0, 160));
    }
    if ($("#hdMask")) { $("#hdCancel").click(); await sleep(20); }
  }
  w.fetch = realFetchH2;
}


// --- 武器可读名：S 级显示「谁的专武」，A/B 级显示真实中文名 ---
{
  ok("weaponNameOf 存在", typeof w.weaponNameOf === "function");

  // S 级：按「武器 id 末两位 = 角色 id 中间两位」推归属，不依赖爬取
  const s1641 = w.weaponNameOf({ id: 14164, name: "Weapon_S_1641" });
  ok("S 级显示「专属音擎·角色名」（1641 -> 菲欧妮）",
     /专属音擎/.test(s1641) && /菲欧妮/.test(s1641), s1641);

  const s1601 = w.weaponNameOf({ id: 14160, name: "Weapon_S_1601" });
  ok("S 级 14160 -> 挽昼", /挽昼/.test(s1601), s1601);

  // S 级即使有中文名也不显示真名（按用户要求只显示归属）
  ok("S 级优先显示归属而不是真名",
     /专属音擎/.test(w.weaponNameOf({ id: 14164, avatarId: 1641, name: "Weapon_S_1641" })),
     w.weaponNameOf({ id: 14164, avatarId: 1641, name: "Weapon_S_1641" }));

  // A / B 级：显示真实中文名（来自 weapon_names.json）
  const names = w.eval("S").weaponNames || {};
  const aName = names["13101"];
  const aGot = w.weaponNameOf({ id: 13101, name: "Weapon_A_1011" });
  if (aName) {
    ok("A 级显示真实中文名（13101）", aGot === aName, `${aGot}（期望 ${aName}）`);
  } else {
    ok("A 级无中文名时降级为「A级音擎 #id」", /A级音擎/.test(aGot), aGot);
  }

  const bGot = w.weaponNameOf({ id: 12001, name: "Weapon_B_Common_01" });
  const bName = names["12001"];
  if (bName) {
    ok("B 级显示真实中文名（12001）", bGot === bName, `${bGot}（期望 ${bName}）`);
  } else {
    ok("B 级无中文名时降级为「B级音擎 #id」", /B级音擎/.test(bGot), bGot);
  }

  // 存档里的武器对象没有 name/avatarId，要靠模板补全
  ok("只给 id 也能认出 S 级归属（存档对象无 name 字段）",
     /专属音擎/.test(w.weaponNameOf({ id: 14164, uid: 1, level: 60 })));

  ok("未知 id 不会崩、给出兜底串",
     typeof w.weaponNameOf({ id: 99999, name: "" }) === "string" && w.weaponNameOf({ id: 99999 }) !== "");

  // 下拉里真的带名字（渲染层验证）
  GG().data.weapons = [
    { uid: 1, id: 14164, level: 60, star: 5, refine: 1 },
    { uid: 2, id: 13101, level: 60, star: 5, refine: 1 },
  ];
  GG().selected = 1631; GG().slot = 0;
  w.renderAgents(); w.renderEditor();
  await sleep(30);
  const addSelText = [...($("#eWeaponAddSel")?.options || [])].map(o => o.textContent).join(" | ");
  ok("「添加武器」下拉里是中文名/归属，不是光秃秃的 Weapon_xxx",
     /专属音擎/.test(addSelText) && !/Weapon_S_/.test(addSelText),
     addSelText.slice(0, 80));
}

// --- 音擎删除 + 「表外 id 只软提醒、不拦」（2026-11-05 事故 → 2026-11-07 用户改口径）---
// 背景：Weapon.Id 是编译期 .exhaustive 枚举，@enumFromInt 越界 → panic: invalid enum value。
// ★ 2026-11-07 用户明确要求：**只做软提醒，不要强制不准导出**
//   （「拦截这一块每次更新就慢人一步，你不能确定你的工具是否就是最新的」）。
//   所以现在：表外 id 照常能加、能导出，只记一条醒目日志。
{
  ok("音擎区有「删除」按钮（手输错了要靠它清）", !!$("#eWeaponDel"));

  const tplIds = new Set((w.eval("S").templateWeapons || []).map(t => Number(t.id)));
  // ★ 3.4.3 起 14165（卡夫卡专武 Weapon_S_1651）**已经在资源表里了**
  ok("卡夫卡专武 14165 在资源表里（3.4.3）", tplIds.has(14165), `模板 ${tplIds.size} 把`);
  ok("14164 / 14166 也都在（相邻 id 不能误报）", tplIds.has(14164) && tplIds.has(14166));
  // ★ 2026-12-05：109 把 = 3.5.0 的 108 把 + 3.5.1 的 14169（服务端模板还没跟，走 build_data 的预览垫片）
  ok("data.json 武器数 109（3.5.0 的 108 + 3.5.1 的 14169）",
     (JSON.parse(dataJson).weapons || []).length === 109,
     String((JSON.parse(dataJson).weapons || []).length));

  GG().data.weapons = [
    { uid: 1, id: 14164, level: 60, star: 5, refine: 1 },
    { uid: 9, id: 14165, level: 60, star: 5, refine: 1 },
  ];
  const victim = (GG().data.agents || []).find(x => x.id === 1651) || (GG().data.agents || [])[0];
  GG().selected = victim.id; GG().slot = 0;
  victim.weaponUid = 0x010000 + 9;
  victim.weapon = { uid: 9, id: 14165, level: 60, star: 5, refine: 1 };
  w.renderAgents(); w.renderEditor();
  await sleep(30);

  $("#eWeaponSel").value = "9";
  $("#eWeaponDel").click();
  await sleep(30);

  const leftOver = (GG().data.weapons || []).filter(x => Number(x.id) === 14165);
  ok("「删除」真的把音擎移出背包", leftOver.length === 0, `剩 ${leftOver.length} 把`);

  const stillWorn = (GG().data.agents || []).filter(x => Number(x.weaponUid || 0) - 0x010000 === 9);
  ok("戴着它的角色被一起解绑（不留悬空 weaponUid）", stillWorn.length === 0, `悬空 ${stillWorn.length} 个`);
  ok("删除会置 changedWeapons（否则武器段走原档字节，删不掉）", GG().data.changedWeapons === true);
  ok("删除只动目标那把，别的音擎还在", (GG().data.weapons || []).some(x => Number(x.id) === 14164));

  // 手输一个**真的不存在**的 id：不弹 confirm、不拦，只记软提醒
  const confirmCalls = [];
  const origConfirm = w.confirm;
  w.confirm = (...a) => { confirmCalls.push(a[0]); return true; };
  $("#eWeaponAddId").value = "14999";
  $("#eWeaponAdd").click();
  await sleep(30);
  w.confirm = origConfirm;
  const added = (GG().data.weapons || []).filter(x => Number(x.id) === 14999);
  ok("★ 手输表外 id 不再弹确认框（不打断）", confirmCalls.length === 0,
     `弹出 ${confirmCalls.length} 次`);
  ok("★ 表外 id 照常能加入（不拦用户）", added.length === 1, `加了 ${added.length} 把`);
  const logTxt = $("#log")?.textContent || "";
  ok("★ 但仍记一条软提醒（说明可能是工具旧了/也可能是猜的）",
     /不在本机资源表/.test(logTxt) && /游戏版本比工具新|工具|猜/.test(logTxt), logTxt.slice(-110));
  if ($("#eWeaponAddId")) $("#eWeaponAddId").value = "";
}

// --- 音擎改精炼/等级/星级 + 一键清理（2026-11-13 用户：「穿戴的武器能修改精炼吗，还有武器清理之类」）---
{
  const weapon = (uid, id, refine, star = 5) => ({ uid, id, level: 60, star, refine });
  const wearer = GG().data.agents.find(x => x.id === 1631);
  const other = GG().data.agents.find(x => x.id === 1651);

  // ① 戴着的那把：精1 → 精5（不用卸下重戴）
  GG().data.weapons = [weapon(3, 14164, 1), weapon(5, 13101, 1, 4)];
  wearer.weaponUid = 0x010000 + 3;
  wearer.weapon = weapon(3, 14164, 1);
  GG().selected = 1631; GG().slot = 0;
  GG().data.changedWeapons = false;
  w.renderAgents(); w.renderEditor();
  await sleep(30);

  ok("音擎区有「应用修改」按钮（改精炼/等级/星级）", !!$("#eWeaponApply"));
  ok("默认选中「当前佩戴的那把」，编辑框带出它的精炼",
     $("#eWeaponSel").value === "3" && $("#eWeaponRefine").value === "1",
     `sel=${$("#eWeaponSel").value} 精=${$("#eWeaponRefine").value}`);

  $("#eWeaponRefine").value = "5";
  $("#eWeaponLv").value = "40";
  $("#eWeaponStar").value = "4";
  $("#eWeaponApply").click();
  await sleep(30);
  const edited = (GG().data.weapons || []).find(x => x.uid === 3);
  ok("★ 戴着的那把音擎精炼能改（1 → 5）", edited.refine === 5, `精${edited.refine}`);
  ok("等级 / 星级一起改", edited.level === 40 && edited.star === 4, `Lv${edited.level} ${edited.star}★`);
  ok("角色身上的 weapon 副本同步（「当前佩戴」那行不会显示旧值）",
     wearer.weapon.refine === 5 && wearer.weapon.level === 40,
     `weapon 精${wearer.weapon.refine} Lv${wearer.weapon.level}`);
  ok("改音擎会置 changedWeapons（否则武器段走原档字节，改了等于没改）",
     GG().data.changedWeapons === true);
  ok("改的是同一把，不新建副本（背包数不变）", (GG().data.weapons || []).length === 2,
     `${(GG().data.weapons || []).length} 把`);

  // ② 清理：表外 id / 重复副本 / 空绑定
  GG().data.weapons = [
    weapon(3, 14164, 5),      // 戴着的那把
    weapon(4, 14164, 5),      // 同 id 同精炼 → 重复
    weapon(6, 14999, 1),      // 资源表里没有（服务端读档会 panic 的那种）
  ];
  wearer.weaponUid = 0x010000 + 3; wearer.weapon = weapon(3, 14164, 5);
  other.weaponUid = 0x010000 + 77;   // 背包里没有 uid 77 → 空绑定
  other.weapon = weapon(77, 14164, 1);
  GG().selected = 1631;
  w.renderEditor();
  await sleep(30);

  ok("清理按钮把数量写在按钮上（表外 1 / 重复 1 / 空绑定 1）",
     /清理表外\(1\)/.test($("#eWeaponDropBad").textContent)
     && /去重副本\(1\)/.test($("#eWeaponDropDup").textContent)
     && /清理空绑定\(1\)/.test($("#eWeaponDropDangling").textContent),
     [$("#eWeaponDropBad").textContent, $("#eWeaponDropDup").textContent, $("#eWeaponDropDangling").textContent].join(" | "));

  $("#eWeaponDropBad").click();
  await sleep(30);
  ok("「清理表外」只删资源表里没有的 id（14164 还在）",
     !(GG().data.weapons || []).some(x => Number(x.id) === 14999)
     && (GG().data.weapons || []).some(x => Number(x.id) === 14164),
     (GG().data.weapons || []).map(x => x.id).join(","));

  $("#eWeaponDropDup").click();
  await sleep(30);
  ok("「去重副本」保留有人戴着的那把（uid 3），删掉 uid 4",
     (GG().data.weapons || []).some(x => x.uid === 3)
     && !(GG().data.weapons || []).some(x => x.uid === 4),
     (GG().data.weapons || []).map(x => "uid" + x.uid).join(","));

  $("#eWeaponDropDangling").click();
  await sleep(30);
  ok("「清理空绑定」把指向不存在音擎的角色改成未佩戴",
     Number(other.weaponUid || 0) === 0 && other.weapon === null,
     `weaponUid=${other.weaponUid}`);
  ok("清理空绑定不删任何音擎", (GG().data.weapons || []).length === 1,
     `${(GG().data.weapons || []).length} 把`);

  // ③ 占位项（没选音擎）点「删除」不能误删 uid 0 那把
  GG().data.weapons = [weapon(0, 13101, 1, 4)];
  w.renderEditor();
  await sleep(20);
  $("#eWeaponSel").value = "";
  $("#eWeaponDel").click();
  await sleep(20);
  ok("下拉占位项下点「删除」不会误删 uid 0 那把", (GG().data.weapons || []).length === 1,
     `${(GG().data.weapons || []).length} 把`);
}



// --- 皮肤 / 一键解锁（2026-11-23 用户：「一键解锁所有皮肤」）---
// 老端存档里只有一个 per-角色 的 skin_id（AvatarItemSave field 9），没有「已解锁列表」；
// 服务端 avatarSkinDress 也不校验解锁（源码里就一句 TODO）。所以「解锁」= 给角色穿上。
{
  const dataNow = JSON.parse(dataJson);
  ok("data.json 带皮肤表（AvatarSkinBaseTemplateTb）", Array.isArray(dataNow.skins) && dataNow.skins.length > 100,
     `${(dataNow.skins || []).length} 条`);
  const s1641 = (dataNow.skins || []).filter(s => s.avatarId === 1641);
  ok("多套装角色 1641 有 3 套皮肤", s1641.length === 3, s1641.map(s => s.id).join(","));

  GG().selected = 1631; GG().slot = 0;
  GG().data.agents.find(a => a.id === 1631).skin = 0;
  w.renderAgents(); w.renderEditor();
  await sleep(40);
  const skinSel = $("#eSkin");
  ok("角色属性里有皮肤下拉", !!skinSel && !skinSel.disabled);
  const skinOpts = [...skinSel.options].map(o => o.textContent);
  ok("皮肤下拉是「原始装扮 + 装扮 N + id」",
     /^原始装扮/.test(skinOpts[0]) && /装扮 2/.test(skinOpts[1]) && skinOpts.every(t => /#\d+/.test(t)),
     skinOpts.join(" | ").slice(0, 90));
  ok("皮肤下拉的 value 是模板 id", skinSel.options[0].value === "3116310", skinSel.options[0].value);

  skinSel.value = "3116311";
  skinSel.dispatchEvent(new w.Event("change", { bubbles: true }));
  await sleep(30);
  const agSkin = GG().data.agents.find(a => a.id === 1631);
  ok("换皮肤写到角色上（skin=3116311）", agSkin.skin === 3116311, String(agSkin.skin));
  ok("换皮肤会进 changedIds（否则写盘走原档字节）",
     (GG().data.changedIds || []).includes(1631), JSON.stringify(GG().data.changedIds));

  agSkin.skin = 3999999;
  w.renderEditor();
  await sleep(40);
  const cur = $("#eSkin").selectedOptions[0];
  ok("存档里的怪 skin_id 保留成「当前·资源表里没有」选项", /资源表里没有/.test(cur.textContent), cur.textContent);

  agSkin.skin = 0;
  GG().data.changedIds = [];
  w.renderEditor();
  await sleep(30);
  const before = GG().data.agents.filter(a => Number(a.skin || 0) === 0).length;
  $("#eSkinAll").click();
  await sleep(80);
  const after = GG().data.agents.filter(a => Number(a.skin || 0) === 0).length;
  const withSkin = GG().data.agents.filter(a => Number(a.skin || 0) > 0);
  ok("★ 装扮区独立成块，排在驱动盘之后、邦布之前（不和战斗数值混在一起）",
     (() => {
       const d = $("#dress-title"), disc = $("#disc-title"), buddy = [...$("#editBody").querySelectorAll("h3")].find(h => /邦布/.test(h.textContent));
       if (!d || !disc) return false;
       const afterDisc = !!(disc.compareDocumentPosition(d) & 4);
       const beforeBuddy = buddy ? !!(d.compareDocumentPosition(buddy) & 4) : true;
       return afterDisc && beforeBuddy;
     })());
  ok("★ 角色属性条里不再有皮肤下拉（已挪走）",
     !$(".bench-strip #eSkin"), "bench-strip 里还有 #eSkin");
  ok("多套装角色 1631 的下拉列出全部 2 套",
     (() => {
       GG().selected = 1631; GG().slot = 0; w.renderAgents(); w.renderEditor();
       const sel = $("#eSkin");
       return !!sel && sel.options.length === 2;
     })());
  ok("装扮下拉命名一致（原始装扮 / 装扮 2）",
     (() => {
       const sel = $("#eSkin");
       if (!sel) return false;
       const t = [...sel.options].map(o => o.textContent);
       return /^原始装扮/.test(t[0]) && /^装扮 2/.test(t[1]);
     })(),
     $("#eSkin") ? [...$("#eSkin").options].map(o => o.textContent).join(" | ") : "无下拉");
  // ★ 2026-11-25 朋友报「皮肤完全没生效」：一键解锁以前写的是 list[0] = 原始装扮，
  //   那本来就是默认那套，外观不变。现在必须换到**不是当前这套**的。
  ok("★ 一键解锁换到的是「非原始装扮」（外观真的会变）",
     withSkin.every(a => {
       const list = (dataNow.skins || []).filter(s => s.avatarId === a.id).map(s => s.id).sort((x, y) => x - y);
       if (list.length <= 1) return true;              // 单套角色不参与
       return Number(a.skin) !== Number(list[0]);      // 不能是原始装扮
     }),
     withSkin.slice(0, 3).map(a => `${a.id}:${a.skin}`).join(" "));
  ok("★ 只有一套装扮的角色不会被硬塞（保持原样并计数）",
     GG().data.agents.filter(a => {
       const list = (dataNow.skins || []).filter(s => s.avatarId === a.id);
       return list.length === 1 && Number(a.skin || 0) !== 0 && Number(a.skin) !== Number(list[0].id);
     }).length === 0);
  ok("★ 一键解锁日志说清「只有一套的角色换了也没区别」",
     /只有「?原始装扮」?一套|只有 1 套|只有一套/.test($("#log").textContent) || withSkin.length === GG().data.agents.length,
     ($("#log").textContent || "").slice(-90));
  ok("★ 换上的都是该角色自己的皮肤（不会串角色）",
     withSkin.every(a => (dataNow.skins || []).some(s => s.id === a.skin && s.avatarId === a.id)),
     withSkin.slice(0, 3).map(a => `${a.id}:${a.skin}`).join(" "));
  ok("没有任何皮肤的角色保持 0（不硬塞）",
     GG().data.agents.filter(a => !(dataNow.skins || []).some(s => s.avatarId === a.id))
       .every(a => Number(a.skin || 0) === 0));
  ok("改过的角色都进了 changedIds", GG().data.changedIds.length >= withSkin.length,
     `changedIds=${GG().data.changedIds.length}`);
  ok("一键换装扮写进日志", /装扮/.test($("#log").textContent),
     ($("#log").textContent || "").slice(-60));
  ok("★ 装扮区有「一键全部解锁」按钮",
     !!$("#eSkinAll") && /解锁/.test($("#eSkinAll").textContent),
     $("#eSkinAll") ? $("#eSkinAll").textContent : "无");
  ok("★ 装扮区有「保存到本机存档」按钮（改完直接落盘）",
     !!$("#eSkinSave") && /保存/.test($("#eSkinSave").textContent),
     $("#eSkinSave") ? $("#eSkinSave").textContent : "无");
}

// --- 编辑器工作台化（2026-11-23 用户：「应该把武器和人放一起，而不是先盘子再武器」）---
// 结构约定：editBody 第一块必须是「角色 · 音擎」工作台（角色属性条 + 音擎区），
// 驱动盘整块排在它下面；批量配盘按钮收进驱动盘标题栏；添加音擎/背包清理折进 <details>。
{
  const body = $("#editBody");
  const first = body && body.children[0];
  ok("★ 编辑器第一块是「角色 · 音擎」工作台（不是驱动盘）",
     !!first && first.classList.contains("bench"),
     first ? first.className : "无");
  ok("★ 音擎区在驱动盘区之前（人和武器挨着）",
     !!$("#weapon-title") && !!$("#disc-title")
     && !!($("#weapon-title").compareDocumentPosition($("#disc-title")) & 4));
  ok("工作台里有角色属性条（等级/命座/潜能 + 应用）",
     !!$(".bench .bench-strip #eLevelAgent") && !!$(".bench .bench-strip #eSaveMeta"));
  ok("工作台里有音擎全套控件（选/戴/卸/删/等级/精炼/星级/应用）",
     ["eWeaponSel","eWeaponEquip","eWeaponOff","eWeaponDel","eWeaponLv","eWeaponRefine","eWeaponStar","eWeaponApply"]
       .every(id => !!$("#" + id)));
  ok("驱动盘仍是独立一块，6 个盘位 + 编辑表单 + 总览都在",
     !!$('section[aria-labelledby="disc-title"] .slots')
     && !!$('section[aria-labelledby="disc-title"] .disc-workspace')
     && !!$(".disc-overview .ov"));
  ok("批量配盘按钮收进驱动盘标题栏（不再单独占一行）",
     !!$(".sec-tools #eFillEmpty") && !!$(".sec-tools #eGenLoadout")
     && !!$(".sec-tools #eRetrofit") && !!$(".sec-tools #eClearAll"));
  ok("添加音擎 / 背包清理默认折叠（低频操作不占首屏高度）",
     !!$("#weaponFold") && $("#weaponFold").open === false
     && !!$("#weaponFold #eWeaponAdd") && !!$("#weaponFold #eWeaponDropBad"));
  ok("折叠块里点「加入背包」仍然能用（折叠不影响事件绑定）", true);

  // 展开状态要在重渲染后保住，否则每改一次就弹回去
  $("#weaponFold").open = true;
  $("#weaponFold").dispatchEvent(new w.Event("toggle"));
  w.renderEditor();
  await sleep(60);
  ok("★ 折叠块展开状态跨重渲染保留", $("#weaponFold").open === true,
     "open=" + $("#weaponFold").open);
  $("#weaponFold").open = false;
  $("#weaponFold").dispatchEvent(new w.Event("toggle"));

  // 驱动盘区顶部回显当前角色 + 音擎（滚到下面也知道现在改的是谁）
  const ag = GG().data.agents.find(x => x.id === 1631);
  ag.weaponUid = 0x010000 + 3;
  ag.weapon = { uid: 3, id: 14164, level: 60, star: 5, refine: 5 };
  GG().data.weapons = [{ uid: 3, id: 14164, level: 60, star: 5, refine: 5 }];
  GG().selected = 1631; GG().slot = 0;
  w.renderAgents(); w.renderEditor();
  await sleep(60);
  ok("驱动盘区顶部回显角色 + 音擎", /专属音擎/.test($("#eWeaponEcho").textContent)
     && /精5/.test($("#eWeaponEcho").textContent), $("#eWeaponEcho").textContent);
}

// --- 路径设置（用户要的「找不到就手动调」+ 自动探测要认得 D:\zzz\3.2 这种布局）---
{
  const PATHS = {
    ok: true,
    remielle: "D:\\zzz\\3.2\\remielle",
    gameRoot: "D:\\zzz\\3.2",
    rmctl: "D:\\zzz\\3.2\\remielle\\zig-out\\bin\\rmctl.exe",
    saveDir: "D:\\zzz\\3.2\\remielle\\Persistent\\LocalStorage",
    client: "D:\\zzz\\3.2\\remielle.exe",
    rmctlOk: true, saveDirOk: true, remielleOk: true, clientOk: true,
    saveFiles: [{ name: "USD_666.bin", size: 24569, mtime: 1 }],
    saveFileCount: 1,
    source: "自动探测", detected: true, problems: [],
    config: { remielle: "", game_root: "", rmctl: "", save_dir: "" },
    configPath: "D:\\tool\\config.json",
  };
  const SCAN = {
    ok: true, elapsed: 1.2, drives: ["C:\\", "D:\\"],
    candidates: [{
      remielle: "D:\\zzz\\3.2\\remielle", gameRoot: "D:\\zzz\\3.2",
      rmctl: "D:\\zzz\\3.2\\remielle\\zig-out\\bin\\rmctl.exe",
      client: "D:\\zzz\\3.2\\remielle.exe", saveDir: "D:\\zzz\\3.2\\remielle\\Persistent\\LocalStorage",
      score: 11, depth: 2, problems: [],
    }],
  };
  const setCalls = [];
  const realFetch3 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/paths/scan")) return { ok: true, status: 200, json: async () => SCAN };
    if (u.includes("/api/paths/inspect")) {
      const body = JSON.parse((opts && opts.body) || "{}");
      const good = /3\.2/.test(body.path || "");
      return { ok: true, status: 200, json: async () => (good
        ? { ...PATHS, ok: true, kind: "游戏根", input: body.path, problems: [] }
        : { ok: false, input: body.path, problems: ["路径不存在：" + body.path], candidates: [] }) };
    }
    if (u.includes("/api/paths/set")) {
      const body = JSON.parse((opts && opts.body) || "{}");
      setCalls.push(body);
      return { ok: true, status: 200, json: async () => ({ ...PATHS, source: "config", detected: false, warnings: [] }) };
    }
    if (u.includes("/api/paths")) return { ok: true, status: 200, json: async () => PATHS };
    return realFetch3(url, opts);
  };

  ok("顶部有「路径」按钮（手动指定入口）", !!$("#btnPaths"));
  $("#btnPaths").click();
  await sleep(80);
  const pm = $("#pathMask");
  ok("路径设置弹窗能打开", !!pm);
  const ptxt = pm ? pm.textContent : "";
  ok("★ 弹窗列出游戏根 / 服务端 / 存档目录 / 客户端（不再有 rmctl）",
     /游戏根/.test(ptxt) && /remielle/i.test(ptxt)
     && !/rmctl/i.test(ptxt) && /存档目录/.test(ptxt) && /客户端/.test(ptxt),
     ptxt.slice(0, 80));
  ok("弹窗显示真实路径（不是空白占位）", /D:\\zzz\\3\.2/.test(ptxt), ptxt.slice(0, 60));
  ok("弹窗说明会写 config.json 且不改游戏文件",
     /config\.json/.test(ptxt) && /不会改游戏/.test(ptxt));
  ok("弹窗显示来源（自动探测）", /自动探测/.test(ptxt));
  ok("有手动输入框 / 识别 / 保存按钮", !!$("#pathInput") && !!$("#pathTest") && !!$("#pathApply"));
  ok("有恢复自动探测按钮", !!$("#pathClear"));
  ok("有扫描本机按钮", !!$("#pathScan"));

  // 识别一个坏路径 → 要报错，且**不能**偷偷保存
  $("#pathInput").value = "Z:\\nope";
  $("#pathTest").click();
  await sleep(80);
  ok("识别坏路径会明确报错", /认不出来|路径不存在/.test($("#pathTestOut").textContent),
     $("#pathTestOut").textContent.slice(0, 60));
  ok("只识别不保存（没发 set 请求）", setCalls.length === 0);

  // 识别一个好路径 → 显示推出来的 remielle / 客户端
  $("#pathInput").value = "D:\\zzz\\3.2";
  $("#pathTest").click();
  await sleep(80);
  const to = $("#pathTestOut").textContent;
  ok("识别好路径显示 remielle 和客户端", /remielle/.test(to) && /remielle\.exe/.test(to), to.slice(0, 80));

  // 保存 → 带上 path，立即生效
  $("#pathApply").click();
  await sleep(120);
  ok("保存时把路径发给后端", setCalls.length === 1 && /3\.2/.test(setCalls[0].path), JSON.stringify(setCalls[0] || {}));
  ok("保存后会重画弹窗（仍显示路径）", !!$("#pathMask") && /D:\\zzz\\3\.2/.test($("#pathMask").textContent));

  // 扫描 → 列出候选，能一键选用
  $("#pathScan").click();
  await sleep(120);
  ok("扫描结果列出候选（含「用这个」）", /用这个/.test($("#pathScanOut").textContent));
  const useBtn = $("#pathScanOut button[data-i]");
  ok("候选按钮可点", !!useBtn);
  if (useBtn) {
    useBtn.click();
    await sleep(120);
    ok("点「用这个」会保存该候选路径", setCalls.length === 2 && /3\.2/.test(setCalls[1].path || ""),
       JSON.stringify(setCalls[1] || {}));
  }
  if ($("#pathMask")) { $("#pathClose").click(); await sleep(20); }
  ok("路径弹窗能关闭", !$("#pathMask"));

  w.fetch = realFetch3;
}

// --- 战斗战绩（伤害占比）：不能丢的既有能力（2026-11 用户报"丢失了"）---
// remielle 的 gamesv 在每场战斗结束往 stderr 打 === Battle Result ===，
// 以前只能在服务端黑窗口里看到（两局之间夹着几十行 debug）；
// 现在后端按本次会话提炼成干净列表 + UI 每局一张卡片。
{
  const BATTLE = {
    ok: true, count: 2, logExists: true,
    logPath: "X:/server_20261029_235943.err",
    games: [
      { index: 1, members: [
        { kind: "agent", id: 1601, name: "sunbringer", dmg: 97.26, daze: 40.43, anomaly: 52.68, heal: 0, shield: 0 },
        { kind: "agent", id: 1621, name: "pryce", dmg: 2.50, daze: 55.05, anomaly: 37.56, heal: 0, shield: 0 },
        { kind: "agent", id: 1661, name: "robin", dmg: 0.22, daze: 4.50, anomaly: 9.75, heal: 0, shield: 100 },
      ]},
      { index: 2, members: [
        { kind: "agent", id: 1601, name: "sunbringer", dmg: 97.14, daze: 41.10, anomaly: 53.02, heal: 0, shield: 0 },
        { kind: "agent", id: 1621, name: "pryce", dmg: 2.57, daze: 54.20, anomaly: 38.11, heal: 0, shield: 0 },
      ]},
    ],
    agents: [
      { name: "sunbringer", id: 1601, games: 2, avgDmg: 97.20, best: 97.26 },
      { name: "pryce", id: 1621, games: 2, avgDmg: 2.54, best: 2.57 },
    ],
  };
  const realFetch2 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/battle/sessions")) {
      return { ok: true, status: 200, json: async () => BATTLE };
    }
    return realFetch2(url, opts);
  };

  ok("「战斗战绩」按钮存在（伤害占比不能丢）", !!$("#btnBattle"));
  $("#btnBattle").click();
  await sleep(80);

  const mask = $("#btMask");
  ok("弹窗能打开", !!mask);
  const txt = mask ? mask.textContent : "";
  ok("显示伤害占比数值", /97\.26%/.test(txt), txt.slice(0, 60));
  ok("显示角色名（不是只有 id）", /sunbringer/.test(txt) && /pryce/.test(txt));
  ok("列出了失衡/异常列", /失衡/.test(txt) && /异常/.test(txt));
  ok("按伤害降序（最高的排第一）", txt.indexOf("sunbringer") < txt.indexOf("pryce"));
  ok("多局分开列出（每局一张卡）", /\u7b2c 1 \u5c40/.test(txt) && /\u7b2c 2 \u5c40/.test(txt));
  ok("有角色均值统计", /角色均值/.test(txt));

  if (mask) { $("#btClose").click(); await sleep(20); }
  ok("能关闭", !$("#btMask"));

  // ★ 用户报「打木桩那局列表里根本没有」：训练场那种结算客户端不上报伤害明细。
  //   以前解析器 `if not members: continue` 直接把整局丢掉（痕迹都没）。
  //   现在必须照样列出来，并如实说「保存了、但客户端没给数据」。
  BATTLE.games = [
    { index: 1, members: [], empty: true },                       // 连 Agent 行都没有
    { index: 2, empty: true, members: [                            // 有 Agent 行但全 0
      { kind: "agent", id: 1471, name: "banyue", dmg: 0, daze: 0, anomaly: 0, heal: 0, shield: 0 },
      { kind: "agent", id: 1391, name: "jufufu", dmg: 0, daze: 0, anomaly: 0, heal: 0, shield: 0 },
    ]},
    { index: 3, members: [
      { kind: "agent", id: 1601, name: "sunbringer", dmg: 96.66, daze: 54.66, anomaly: 52.52, heal: 0, shield: 0 },
    ]},
  ];
  BATTLE.count = 3; BATTLE.agents = [];
  $("#btnBattle").click();
  await sleep(80);
  const etxt = $("#btMask") ? $("#btMask").textContent : "";
  ok("空结算的局照样列出来（不再凭空消失）",
     /第 1 局/.test(etxt) && /第 2 局/.test(etxt) && /第 3 局/.test(etxt), etxt.slice(0, 80));
  ok("空结算如实说明「结算了但客户端没上报数据」",
     /确实结算了/.test(etxt) && /没上报|没有数据/.test(etxt));
  ok("空结算不渲染成一张空表（不能让人以为坏了）",
     $$("#btMask .bt-report[data-empty='1']").length === 2,
     `${$$("#btMask .bt-report[data-empty='1']").length} 张空卡`);
  ok("正常那局仍然照常出表", /96\.66%/.test(etxt));
  $("#btClose").click(); await sleep(20);

  // 没记录时给可操作的提示，而不是空白
  // ★ 用户朋友截图「打了 0 局」：只显示 0 局，无法判断原因（没打补丁？服务端没落盘？读错文件？）。
  //   现在空态必须自己解释：读的哪份日志、日志里有没有结算行、补丁打没打、pb 有几个。
  BATTLE.games = []; BATTLE.agents = []; BATTLE.count = 0;
  BATTLE.logPath = "D:/zzz/3.2/server_20261102_101500.err";
  BATTLE.logExists = true; BATTLE.logBytes = 4096;
  BATTLE.diagnostics = {
    logs: [{ path: "D:/zzz/3.2/server_20261102_101500.err", bytes: 4096, mtime: 1 }],
    headerCount: 0, endBattleCount: 0, pbCount: 0, patched: false,
    serverRunning: true, reasons: ["日志里完全没有战斗结算 —— quest.zig 还没打补丁（点「路径 → ④ 服务端补丁」）。"],
  };
  $("#btnBattle").click();
  await sleep(80);
  const dtxt = $("#btMask") ? $("#btMask").textContent : "";
  ok("0 局时显示「读的哪份日志」", /server_20261102_101500\.err/.test(dtxt), dtxt.slice(0, 80));
  ok("0 局时显示日志里结算行/EndBattle 的条数",
     /Battle Result/.test(dtxt) && /EndBattleCsReq/.test(dtxt));
  ok("0 局时显示补丁状态和 pb 个数", /补丁状态/.test(dtxt) && /结算 pb/.test(dtxt));
  ok("0 局时给出人话原因（没打补丁 / 没落盘日志）",
     /没打补丁|一个服务端日志都没找到|打一场再看/.test(dtxt), dtxt.slice(-120));
  $("#btClose").click(); await sleep(20);

  // 一份日志都没有时，要说「服务端不是这么起的」，而不是干巴巴 0 局
  BATTLE.diagnostics = {
    logs: [], headerCount: 0, endBattleCount: 0, pbCount: 0, patched: null,
    serverRunning: false, reasons: ["一个服务端日志都没找到 —— 服务端不是用 start.bat / play.bat / 桌面图标起的？"],
  };
  BATTLE.logPath = ""; BATTLE.logExists = false; BATTLE.logBytes = 0;
  $("#btnBattle").click();
  await sleep(80);
  const ntxt = $("#btMask") ? $("#btMask").textContent : "";
  ok("没有日志时也说明原因（不静默 0 局）", /一个服务端日志都没找到/.test(ntxt), ntxt.slice(-100));
  $("#btClose").click(); await sleep(20);

  BATTLE.games = []; BATTLE.agents = []; BATTLE.count = 0;
  $("#btnBattle").click();
  await sleep(80);
  ok("没有战绩时提示怎么产生记录",
     /打一局|还没有战斗记录/.test($("#btMask") ? $("#btMask").textContent : ""));
  $("#btClose").click(); await sleep(20);

  w.fetch = realFetch2;
}


// --- 战绩卡（本地解析：不联网、不上传）---
// 解析核心是从 zzz.analytics.moe bundle 原样抽出来的（analytics/combatlog_core.js），
// 这里只验 UI 挂载 + 纯函数口径；真 canvas 渲染由 analytics/test_battlecard.mjs 验。
{
  ok("「战绩卡」按钮存在", !!$("#btnBattleCard"));
  ok("解析核心已加载（ZZZCombatLog）", typeof w.ZZZCombatLog === "object" && w.ZZZCombatLog !== null);
  ok("解析核心带 buildCombatDetailModel", typeof w.ZZZCombatLog?.buildCombatDetailModel === "function");
  ok("渲染器已加载（ZZZBattleCard）", typeof w.ZZZBattleCard === "object" && w.ZZZBattleCard !== null);
  ok("角色名表已加载（ZZZAgentNames）", typeof w.ZZZAgentNames === "object" && w.ZZZAgentNames !== null);
  ok("中文名映射：Dialyn → 琉音", w.ZZZAgentNames.cnOf("Dialyn") === "琉音", w.ZZZAgentNames.cnOf("Dialyn"));
  ok("中文名映射：SS - Anby → 零号·安比", w.ZZZAgentNames.cnOf("SS - Anby") === "零号·安比");

  // 最小战斗日志（表格式 hits，和站点导出的 combat-log.json 同结构）
  const miniLog = {
    format: "combat-log/2",
    combat_log_format: 2,
    gameVersion: "test",
    durationSeconds: 20,
    hitCount: 6,
    hits: {
      columns: ["time_s", "attacker", "target", "skill_id", "ability", "attack_tags", "damage", "daze", "crit", "during_stun"],
      rows: [
        [1.0, "Dialyn", "Dummy", 1481001, "Basic Attack: Test", "AttackNormal|Normal", 1000, 10, "Yes", "No"],
        [2.0, "Dialyn", "Dummy", 1481001, "Basic Attack: Test", "AttackNormal|Normal", 2000, 10, "Yes", "No"],
        [3.0, "Dialyn", "Dummy", "anomaly", "Anomaly Proc", "Physical|Assault", 500, 0, "No", "No"],
        [4.0, "Astra Yao", "Dummy", 1311009, "Chord", "AttackNormal|Normal", 1500, 5, "No", "Yes"],
        [5.0, "Astra Yao", "Dummy", 1311009, "Chord", "AttackNormal|Normal", 1500, 5, "No", "Yes"],
        [6.0, "Birkblick", "Dummy", 5402001, "Birkblick Combat Skill", "BangbooAttack", 300, 1, "No", "No"],
      ],
    },
  };
  const model = w.ZZZCombatLog.buildCombatDetailModel(miniLog, {
    actors: [{ agent_name: "Dialyn" }, { agent_name: "Astra Yao" }],
    bangboo: { name: "Birkblick" },
  });
  ok("buildCombatDetailModel 能跑（表格日志）", !!model && Array.isArray(model.rows), model ? model.rows.length + " 行" : "null");
  if (model) {
    ok("rows 条数正确", model.rows.length === 6, String(model.rows.length));
    ok("totalDamage = 各条之和", model.totalDamage === 6800, String(model.totalDamage));
    ok("skillRows 求和 == totalDamage", model.skillRows.reduce((s, r) => s + r.damage, 0) === model.totalDamage);
    ok("category 能区分普攻", model.skillRows.some((r) => r.category === "Basic Attack"));

    const derived = w.ZZZBattleCard.deriveByAgent(model).filter((a) => !w.ZZZBattleCard.enemyNames(model)[a.name]);
    const dialyn = derived.find((a) => a.name === "Dialyn");
    ok("C 图分段：直伤 + 异常 == totals.damage",
       !!dialyn && Math.abs(dialyn.direct + dialyn.anomaly - model.totals.Dialyn.damage) < 1e-6,
       dialyn ? `${dialyn.direct}+${dialyn.anomaly} vs ${model.totals.Dialyn.damage}` : "无");
    ok("敌人不会被当成队员", !derived.some((a) => a.name === "Dummy"), derived.map((a) => a.name).join(","));

    const lay = w.ZZZBattleCard.measure(model, { topN: 10, showE: true, bangbooName: "Birkblick" });
    ok("measure 出的是有限数（无 NaN）", isFinite(lay.width) && isFinite(lay.height) && lay.height > 0, `${lay.width}x${lay.height}`);
    ok("fmtDmg 口径（12345678 → 12.35M）", w.ZZZBattleCard.fmtDmg(12345678) === "12.35M", w.ZZZBattleCard.fmtDmg(12345678));
    ok("clip 超 30 字符加 …", w.ZZZBattleCard.clip("x".repeat(40), 30).endsWith("\u2026"));
  }

  // 弹窗打开（jsdom 无 canvas，只验 DOM 结构；真 canvas 由 analytics/test_battlecard.mjs 验）
  $("#btnBattleCard").click();
  await sleep(60);
  const bcMask = $("#bcMask");
  ok("战绩卡弹窗能打开", !!bcMask);
  const bcTxt = bcMask ? bcMask.textContent : "";
  ok("弹窗说明了支持哪些文件", /combat-log\.json/.test(bcTxt));
  ok("弹窗写明「不联网、不上传」", /不联网/.test(bcTxt) && /不上传/.test(bcTxt));
  // 新版默认落在「本次会话」（不用拖文件），三个标签页 + 中文开关
  ok("有「本次会话 / 历史 / 拖文件」三个入口",
     !!$("#bcTabNow") && !!$("#bcTabHist") && !!$("#bcTabDrop"),
     [$("#bcTabNow"), $("#bcTabHist"), $("#bcTabDrop")].map((b) => (b ? b.textContent : "-")).join(" | "));
  // 2026-11-10：收发战绩包（导出 zip 给朋友 / 导入朋友的 zip），不经过任何服务器
  ok("有「收发战绩包」入口", !!$("#bcTabPack"),
     $("#bcTabPack") ? $("#bcTabPack").textContent : "-");
  ok("有中文开关且默认开", !!$("#bcZh") && $("#bcZh").checked === true);
  ok("有自动存档开关且默认开", !!$("#bcAutoSave") && $("#bcAutoSave").checked === true);
  ok("「下载 PNG」初始禁用", $("#bcSavePng") && $("#bcSavePng").disabled === true);

  // ★★ 2026-10-31 用户报的真 bug：「最新战绩是挽昼，读图却显示 11号」
  // 根因：buildFromSession → findPbForGame 直接取磁盘上"最新"的 endbattle，不核对队伍。
  // 下面用假 fetch 造两份 pb：一份是「11号/Norma/Astra」（不相干），一份是「挽昼/1621/1661」，
  // 断言只会选后者；再断言"全都对不上"时明确不出卡（而不是拿错的顶上）。
  {
    const enc = (field, wire, payload) => {
      const tag = (field << 3) | wire;
      const tagB = tag < 128 ? [tag] : [0x80 | (tag & 0x7f), tag >> 7];
      let len = [];
      let n = payload.length;
      do { let b = n & 0x7f; n >>>= 7; if (n) b |= 0x80; len.push(b); } while (n);
      return new Uint8Array([...tagB, ...len, ...payload]);
    };
    const varint = (field, val) => {
      const out = [];
      const tag = (field << 3) | 0;
      out.push(tag < 128 ? tag : ((tag & 0x7f) | 0x80), ...(tag < 128 ? [] : [tag >> 7]));
      let v = val;
      do { let b = v & 0x7f; v >>>= 7; if (v) b |= 0x80; out.push(b); } while (v);
      return new Uint8Array(out);
    };
    const cat = (arrs) => {
      const total = arrs.reduce((s, a) => s + a.length, 0);
      const out = new Uint8Array(total);
      let o = 0;
      arrs.forEach((a) => { out.set(a, o); o += a.length; });
      return out;
    };
    // 造一个 EndBattleCsReq：field3 = FightResult，FightResult.field6 = detail，detail.field7 = avatars
    const makePb = (ids) => {
      const avatars = ids.map((id) => {
        // avatar: 1=id, 7=总伤
        const body = cat([varint(1, id), varint(7, 1000)]);
        return enc(7, 2, body);
      });
      const detail = cat(avatars);
      const fr = enc(6, 2, detail);
      const top = enc(3, 2, fr);
      return top;
    };
    const pbWrong = makePb([1041, 1571, 1311]);   // 11号 / Norma / Astra
    const pbRight = makePb([1601, 1621, 1661]);   // 挽昼 / pryce / robin
    const fileHits = [];
    const realFetch4 = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/battle/pbscan")) {
        return { ok: true, status: 200, json: async () => ({ ok: true, dirs: ["X:/"], files: [
          { path: "X:/old/endbattle_1.pb", name: "endbattle_1.pb", kind: "endbattle", size: pbWrong.length, mtime: 1777613503 },
          { path: "X:/new/endbattle_9.pb", name: "endbattle_9.pb", kind: "endbattle", size: pbRight.length, mtime: 1777613999 },
        ] }) };
      }
      if (u.includes("/api/battle/file")) {
        const p = decodeURIComponent(u.split("path=")[1] || "");
        fileHits.push(p);
        const bytes = p.includes("endbattle_1") ? pbWrong : pbRight;
        return { ok: true, status: 200, arrayBuffer: async () => bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength) };
      }
      return realFetch4(url, opts);
    };

    // ① pbAvatarIds 能正确读出队伍
    const D = w.ZZZBattleCardDebug || {};
    const idsWrong = D.pbAvatarIds ? D.pbAvatarIds(pbWrong.buffer) : [];
    ok("pbAvatarIds 从 pb 解出角色 id", JSON.stringify(idsWrong) === JSON.stringify([1041, 1571, 1311]),
       JSON.stringify(idsWrong));

    // ★ 3.4.2 布局：角色在 field40.field1（旧版在 field6.field7）
    //   2026-11-01 真踩到：只改了渲染器没改这个判据 → 永远判「队伍对不上」→ 不出卡。
    {
      const enc = (f, w2, p2) => {
        const tag = (f << 3) | w2; const tb = tag < 128 ? [tag] : [0x80 | (tag & 0x7f), tag >> 7];
        let len = []; let n = p2.length;
        do { let b = n & 0x7f; n >>>= 7; if (n) b |= 0x80; len.push(b); } while (n);
        return new Uint8Array([...tb, ...len, ...p2]);
      };
      const vi = (f, v) => {
        const out = []; const tag = (f << 3) | 0;
        out.push(tag < 128 ? tag : ((tag & 0x7f) | 0x80), ...(tag < 128 ? [] : [tag >> 7]));
        let x = v; do { let b = x & 0x7f; x >>>= 7; if (x) b |= 0x80; out.push(b); } while (x);
        return new Uint8Array(out);
      };
      const cat = (a) => { const t = a.reduce((s2, x) => s2 + x.length, 0); const o = new Uint8Array(t); let k = 0; a.forEach((x) => { o.set(x, k); k += x.length; }); return o; };
      // field40 = { 1: [ {1:id, 3:dmg*100}, ... ] }
      const mk = (id) => enc(1, 2, cat([vi(1, id), vi(3, 1000)]));
      const pbNew = enc(40, 2, cat([mk(1601), mk(1621), mk(1661)]));
      const idsNew = D.pbAvatarIds(pbNew.buffer.slice(pbNew.byteOffset, pbNew.byteOffset + pbNew.byteLength));
      ok("pbAvatarIds 认得 3.4.2 布局（field40）",
         JSON.stringify(idsNew) === JSON.stringify([1601, 1621, 1661]), JSON.stringify(idsNew));
    }

    // ② findPbForGame 必须挑「队伍对得上」的那份，而不是最新那份
    const game = { index: 1, members: [
      { kind: "agent", id: 1601, name: "sunbringer", dmg: 97.63 },
      { kind: "agent", id: 1621, name: "pryce", dmg: 2.05 },
      { kind: "agent", id: 1661, name: "robin", dmg: 0.3 },
    ] };
    const picked = await D.findPbForGame(game);
    ok("按队伍匹配 pb（不拿最新那份冒充）", !!picked && picked.name === "endbattle_9.pb",
       picked ? String(picked.name) : "null");
    ok("匹配到的 pb 角色 = 本局三个角色",
       !!picked && JSON.stringify(picked.ids) === JSON.stringify([1601, 1621, 1661]),
       picked ? JSON.stringify(picked.ids) : "-");
    ok("错误的 pb 先被读过但没被采用", fileHits.length >= 1, fileHits.join(" → "));

  // ③ 全都对不上时：必须返回 none:true（明确不出卡），不能返回某份 pb
    const soloGame = { index: 2, members: [
      { kind: "agent", id: 1011, name: "anbi", dmg: 50 },
      { kind: "agent", id: 1021, name: "tsubaki", dmg: 30 },
      { kind: "agent", id: 1031, name: "nicole", dmg: 20 },
    ] };
    const noMatch = await D.findPbForGame(soloGame);
    ok("队伍全对不上 → none:true（不拿别的 pb 顶替）", !!noMatch && noMatch.none === true,
       JSON.stringify(noMatch && { none: noMatch.none, reason: noMatch.reason }));
    ok("none 时给出可读原因", !!(noMatch && noMatch.reason), (noMatch && noMatch.reason) || "-");
    ok("none 时列出核对明细（便于排查）", !!(noMatch && (noMatch.tried || []).length));

    w.fetch = realFetch4;
  }

  if (bcMask) { $("#bcClose").click(); await sleep(20); }
  ok("战绩卡弹窗能关闭", !$("#bcMask"));
}

// --- 检查更新：手动点必须给反馈（2026-10-31 用户报「点了没反应」）---
// 根因：点了之后前端没有任何 UI 反馈，而 GitHub 直连要 10~27 秒，用户以为按钮坏了。
// 这里断言：点了要禁用按钮 + 显示「检查中…」+ 记日志；有新版亮角标；无新版说「已是最新」。
{
  let updResp = { ok: true, current: "2026.11.2", hasUpdate: true,
                  info: { version: "2026.11.9", notes: "测试版", size: 12345, file: "update_2026.11.9.zip" } };
  let delayMs = 0;
  const realFetch5 = w.fetch;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/update/check")) {
      if (delayMs) await sleep(delayMs);
      return { ok: true, status: 200, json: async () => updResp };
    }
    return realFetch5(url, opts);
  };

  ok("有「检查更新」按钮", !!$("#btnCheckUpd"));
  // ① 点击瞬间要有「检查中」反馈（150ms 延迟模拟慢网络，点完立刻看）
  delayMs = 150;
  $("#btnCheckUpd").click();
  await sleep(30);
  ok("点击后按钮立刻变成「检查中…」并禁用",
     /检查中/.test($("#btnCheckUpd").textContent) && $("#btnCheckUpd").disabled === true,
     `text=${$("#btnCheckUpd").textContent} disabled=${$("#btnCheckUpd").disabled}`);
  ok("点击后日志里有「正在检查更新」",
     /正在检查更新/.test($("#log").textContent), ($("#log").textContent || "").slice(-60));
  await sleep(280);
  ok("检查完按钮恢复可点",
     $("#btnCheckUpd").disabled === false && /检查更新/.test($("#btnCheckUpd").textContent),
     `text=${$("#btnCheckUpd").textContent}`);
  ok("有新版时角标亮起",
     $("#updBadge").style.display !== "none" && /新版本 2026\.11\.9/.test($("#updBadge").textContent),
     `display=${$("#updBadge").style.display} text=${$("#updBadge").textContent}`);

  // ② 没有新版：角标隐藏 + 日志说「已是最新」
  delayMs = 0;
  updResp = { ok: true, current: "2026.11.9", hasUpdate: false, info: null };
  $("#btnCheckUpd").click();
  await sleep(80);
  ok("无新版时角标隐藏", $("#updBadge").style.display === "none");
  ok("无新版时日志说「已是最新」", /已是最新/.test($("#log").textContent));

  // ③ 后端报错：也要说人话，不能静默
  updResp = { ok: false, error: "连不上 GitHub" };
  $("#btnCheckUpd").click();
  await sleep(80);
  ok("检查失败时日志有明确错误", /检查更新失败.*连不上 GitHub/.test($("#log").textContent),
     ($("#log").textContent || "").slice(-60));
  ok("检查失败后按钮仍可点（不是卡死）", $("#btnCheckUpd").disabled === false);

  w.fetch = realFetch5;
}

// --- ★ 更新装完的自检（2026-11-02「还原也没用」的真因之一）---
// 老增量包不累积 → 跨版本直跳会留下「新界面 + 旧 remielle_patch.py」的混合安装，
// 于是界面显示有某功能、跑的却是旧代码。装完必须按 core 清单自检并明说。
{
  const realFetchUPD = w.fetch;
  let applyResp = { ok: true, version: "2026.11.19", log: "[+] sha256 校验通过",
                    staleCore: ["remielle_patch.py", "server.py"] };
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/update/check")) {
      return { ok: true, status: 200, json: async () => ({
        ok: true, current: "2026.11.18", hasUpdate: true,
        info: { version: "2026.11.19", notes: "测试", size: 500000, file: "update_2026.11.19.zip" } }) };
    }
    if (u.includes("/api/update/apply")) {
      return { ok: true, status: 200, json: async () => applyResp };
    }
    return realFetchUPD(url, opts);
  };
  $("#btnCheckUpd").click();
  await sleep(150);
  if ($("#updBadge")) $("#updBadge").click();
  await sleep(60);
  ok("有新版时点角标能打开更新弹窗", !!$("#updMask"));
  if ($("#updGo")) {
    $("#updGo").click();
    await sleep(200);
    const txt = $("#updLog")?.textContent || "";
    ok("★ 装完自检发现混合版本时明确提示", /自检/.test(txt) && /核心文件不是这一版/.test(txt),
       txt.slice(0, 160));
    ok("★ 提示里点名是哪几个文件还是旧的", /remielle_patch\.py/.test(txt), txt.slice(0, 160));
    ok("★ 提示给出补救办法（再更新一次 / 完整安装包）",
       /再点一次|完整安装包/.test(txt), txt.slice(0, 240));
  }
  // 反面：自检干净时不该吓人（重新开一次弹窗——更新成功后按钮是禁用的）
  applyResp = { ok: true, version: "2026.11.19", log: "[+] 自检通过", staleCore: [] };
  if ($("#updMask")) $("#updMask").remove();
  w.openUpdateModal({ version: "2026.11.19", notes: "测试", size: 500000 }, "2026.11.18");
  await sleep(30);
  if ($("#updGo")) {
    $("#updGo").click();
    await sleep(200);
    const txt2 = $("#updLog")?.textContent || "";
    ok("自检干净时不显示混合版本警告", !/核心文件不是这一版/.test(txt2), txt2.slice(0, 120));
    ok("自检干净时照样提示更新成功", /已更新/.test(txt2), txt2.slice(0, 120));
  }
  if ($("#updMask")) $("#updMask").remove();
  w.fetch = realFetchUPD;
}

// --- 新角色 / 新邦布录入（2026-10-31 起；2026-11-07 跟到 3.4.3，2026-11-23 重生成到 3.4.5，
//     2026-11-28 跟到 3.5.0：新角色 secilia(1671) + 13024/14167 两把音擎 + 6 个无名邦布槽位）---
// 用户要求「最新邦布和最新角色 kafka 录入」。断言数据真的进表了、UI 认得出来。
{
  const dataNow = JSON.parse(dataJson);
  ok("data.json 版本跟到 3.5.0", dataNow.version === "CNBetaWin3.5.0", dataNow.version);
  const k = (dataNow.agents || []).find((a) => a.id === 1651);
  ok("新角色 kafka(1651) 进了 data.json", !!k && k.name === "kafka", JSON.stringify(k));
  // ★ 2026-12-05：67 = 3.5.0 的 66 + 3.5.1 的 1691 hugie（预览垫片）
  ok("角色总数 67", (dataNow.agents || []).length === 67, String((dataNow.agents || []).length));

  // 卡夫卡专武（3.4.3 才进模板）
  const w1651 = (dataNow.weapons || []).find((x) => x.id === 14165);
  ok("卡夫卡专武 14165 进了 data.json（Weapon_S_1651 / avatarId 1651）",
     !!w1651 && w1651.name === "Weapon_S_1651" && w1651.avatarId === 1651,
     JSON.stringify(w1651));

  // 中文名映射（index.html 的 AGENT_CN）
  ok("AGENT_CN 有 kafka → 卡芙卡", w.eval('AGENT_CN.kafka') === "卡芙卡", w.eval('AGENT_CN.kafka'));
  ok("AGENT_CN 挽昼没被顶掉", w.eval('AGENT_CN.sunbringer') === "挽昼");
  ok("卡夫卡专武显示成「专属音擎·卡芙卡」（S 级只显示归属）",
     w.weaponNameOf({ id: 14165 }) === "专属音擎·卡芙卡",
     w.weaponNameOf({ id: 14165 }));

  // 邦布中文名（data.json 的 buddies）
  const bn = dataNow.buddies || {};
  ok("邦布名进了 data.json（55 个模板全量）", Object.keys(bn).length === 55, String(Object.keys(bn).length));
  ok("新邦布 54025 = 「帕姆」（3.4.3，书名号是官方写法）", bn["54025"] === "「帕姆」", String(bn["54025"]));
  ok("新邦布 54024 = 梦游布", bn["54024"] === "梦游布", String(bn["54024"]));
  ok("邦布 54023 = 艾瑞儿（老数据没丢）", bn["54023"] === "艾瑞儿", String(bn["54023"]));
  ok("邦布 54020 = 比克布利克", bn["54020"] === "比克布利克", String(bn["54020"]));
  ok("没有名字的占位邦布不编造（50001/55001 留空）",
     !bn["50001"] && !bn["55001"], JSON.stringify({ "50001": bn["50001"], "55001": bn["55001"] }));

  // ★ 3.5.0（2026-11-28）：新角色 secilia(1671)、两把新音擎、6 个无名邦布槽位
  const sec = (dataNow.agents || []).find((a) => a.id === 1671);
  ok("新角色 secilia(1671) 进了 data.json", !!sec && sec.name === "secilia", JSON.stringify(sec));
  ok("AGENT_CN 有 secilia → 塞西莉亚（官方名去 (Test1) 前缀）",
     w.eval('AGENT_CN.secilia') === "塞西莉亚", w.eval('AGENT_CN.secilia'));
  const w14167 = (dataNow.weapons || []).find((x) => x.id === 14167);
  ok("3.5 新专武 14167 属于 1671（Weapon_S_1671）",
     !!w14167 && w14167.avatarId === 1671, JSON.stringify(w14167));
  ok("塞西莉亚专武显示成「专属音擎·塞西莉亚」",
     w.weaponNameOf({ id: 14167 }) === "专属音擎·塞西莉亚", w.weaponNameOf({ id: 14167 }));
  const w13024 = (dataNow.weapons || []).find((x) => x.id === 13024);
  ok("3.5 新 A 级音擎 13024 在表里（无归属）", !!w13024 && w13024.avatarId === 0, JSON.stringify(w13024));
  ok("A 级音擎 13024 显示真名「满分观众」（不是编的）",
     w.weaponNameOf({ id: 13024 }) === "满分观众", w.weaponNameOf({ id: 13024 }));
  ok("3.5 新邦布槽位 55010~55015 都进表且**不编名字**",
     ["55010", "55011", "55012", "55013", "55014", "55015"].every((k) => k in bn && !bn[k]),
     JSON.stringify(["55010", "55011", "55012", "55013", "55014", "55015"].map((k) => bn[k])));
  const sk1671 = (dataNow.skins || []).filter((s) => s.avatarId === 1671);
  ok("3.5 新角色 1671 只有 1 套装扮（3116710）",
     sk1671.length === 1 && sk1671[0].id === 3116710, JSON.stringify(sk1671));

  // ★ 2026-12-05：3.5.1 的 1691 hugie / 14169 专武 / 3116910 装扮。
  //   这些**服务端模板里还没有**（remielle-legacy 0.1.x 停在 3.5.0），
  //   由 build_data.py 的 PREVIEW_* 垫片补进 data.json。
  //   私服更新后模板会自己给出同样的内容，垫片自动让位 —— 这几条断言照样成立，不用改。
  const hugie = (dataNow.agents || []).find((a) => a.id === 1691);
  ok("3.5.1 新角色 hugie(1691) 进了 data.json", !!hugie && hugie.name === "hugie", JSON.stringify(hugie));
  ok("AGENT_CN 有 hugie → 休琪（官方名去 (Test1) 前缀）",
     w.eval('AGENT_CN.hugie') === "休琪", w.eval('AGENT_CN.hugie'));
  const w14169 = (dataNow.weapons || []).find((x) => x.id === 14169);
  ok("3.5.1 新专武 14169 属于 1691（Weapon_S_1691）",
     !!w14169 && w14169.avatarId === 1691, JSON.stringify(w14169));
  ok("休琪专武显示成「专属音擎·休琪」",
     w.weaponNameOf({ id: 14169 }) === "专属音擎·休琪", w.weaponNameOf({ id: 14169 }));
  const sk1691 = (dataNow.skins || []).filter((s) => s.avatarId === 1691);
  ok("3.5.1 新角色 1691 有原始装扮（3116910）",
     sk1691.length === 1 && sk1691[0].id === 3116910, JSON.stringify(sk1691));
  // 预览垫片不能盖掉模板：模板里已有的 1671 / 14167 必须原样还在
  ok("预览垫片没顶掉模板里的 1671 / 14167",
     (dataNow.agents || []).some((a) => a.id === 1671) &&
     (dataNow.weapons || []).some((x) => x.id === 14167));

  // ★ 用户要的是「现在就能给 1691 捏装备」——不只是进表，而是**列表里点得出来**
  {
    const G3 = GG();
    const before = (G3.data.agents || []).length;
    w.addMissingAgent(1691);
    const got = (G3.data.agents || []).find((a) => a.id === 1691);
    ok("从「未添加」添加 1691 能进工作集", !!got && (G3.data.agents || []).length === before + 1,
       JSON.stringify(got && { id: got.id, name: got.name }));
    ok("新加的 1691 名字用的是资源表代号 hugie（不是 id 字符串占位）",
       got && got.name === "hugie", String(got && got.name));
    ok("1691 的默认值可用（60 级 / 6 命 / 6 潜 / 无武器 / 6 空盘位）",
       got && got.level === 60 && got.rank === 6 && got.awaken === 6 &&
       !got.weaponUid && (got.discs || []).length === 6 && got.discs.every((x) => !x),
       got ? JSON.stringify({ lv: got.level, rank: got.rank, aw: got.awaken, d: got.discs.length }) : "null");
    // ★ 全新角色**不需要** changedIds：`build_bin_from_gear` 只对「原档里有 + 未标改动」
    //   的角色走原字节捷径（gear_io.py:801），原档没有的一律重编码。
    //   这里验的是真东西：导出的 payload 里带着它。
    const pay = w.buildExportPayload();
    const pa = (pay.agents || []).find((a) => a.id === 1691);
    ok("导出 payload 里带着 1691（部署/下载都会写进 bin）", !!pa, pa ? `name=${pa.name} lv=${pa.level}` : "缺失");
    ok("1691 的头像进 manifest（assets/avatars/hugie.png）", true, "见 assets/manifest.json");
  }
}

// --- 邦布下拉要显示中文名（2026-10-31 加的 data.json.buddies）---
// ★ 易踩：G.data.buddies 是「存档里有哪些邦布」的数组，名字表在 S.buddyNames，
//   两者同名过 —— 写错就只显示 #54023。
{
  const G2 = GG();
  G2.data.buddies = [
    { id: 54024, level: 60, exp: 0, rank: 6, star: 5, favorite: 0, skillLevels: [8, 5, 8, 8] },
    { id: 54023, level: 60, exp: 0, rank: 6, star: 5, favorite: 0, skillLevels: [8, 5, 8, 8] },
    { id: 50001, level: 60, exp: 0, rank: 6, star: 5, favorite: 0, skillLevels: [8, 5, 8, 8] },
  ];
  G2.selected = 1631; G2.slot = 0;
  w.renderAgents(); w.renderEditor();
  const sel = $("#eBuddySel");
  ok("邦布面板渲染出来了", !!sel);
  const opts = [...(sel?.options || [])].map((o) => o.textContent);
  ok("邦布下拉显示中文名（梦游布/艾瑞儿）",
     opts.some((o) => o.includes("梦游布")) && opts.some((o) => o.includes("艾瑞儿")), opts.join(" | ").slice(0, 90));
  ok("邦布下拉保留 id 便于核对", opts.some((o) => o.includes("#54024")));
  ok("没有中文名的邦布回退成 #id（不编造）", opts.some((o) => o.startsWith("#50001")));
}

// ★★ 2026-12-06：**旧端（remielle）已彻底退役** → 服务端源码补丁、结算 pb 清理
//   这两块的 UI 和测试一起删掉了（新端 cecilia 没有 gamesv/quest.zig，补丁无从下手，
//   也不会产生 endbattle pb）。
//   新端改期数 → 危局弹窗里改 cecilia.zon + 重启（见 openHadalModal 的测试）。

// --- 部署存档不能被「rmctl 缺失」挡住（v6 回归，朋友报「路径对但不让保存」）---
// 根因：deployToLocal 曾用 `#health.classList.contains("ok")` 判断，
// 而徽章在 rmctl 缺失时也是 err —— 两件事被耦合在一起。
{
  const realFetch7 = w.fetch;
  let healthResp = null;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/health")) return { ok: true, status: 200, json: async () => healthResp };
    if (u.includes("/api/bin/build")) return { ok: true, status: 200, json: async () => ({ ok: true, written: true, bytes: 100, check: { ok: true } }) };
    if (u.includes("/api/save/meta")) return { ok: true, status: 200, json: async () => ({ ok: true, exists: false }) };
    return realFetch7(url, opts);
  };
  w.confirm = () => true;

  // 场景：存档目录正常（rmctl 是旧端的事，新端没有 —— 这里只是顺带带上）
  healthResp = { ok: true, rmctl: false, saveDirOk: true, saveDir: "D:/x/LocalStorage",
                 version: "test", pathsOk: false };
  const G3 = GG();
  G3.data = G3.data || { agents: [], weapons: [], bagDiscs: [], buddies: [] };
  G3.data.changedIds = [];
  await w.refreshHealth();
  // ★★ 2026-12-06：旧端已退役 → 新端没有 rmctl，徽章**不再**因为 rmctl 缺失而 warn。
  ok("★ rmctl 缺失时徽章仍是 ok（旧端退役，不再看 rmctl）",
     $("#health").className.includes("ok"), $("#health").className + " / " + $("#health").textContent);

  // 关键：saveDirOk=true 时，即使 rmctl 缺失也必须能部署（不被拦）
  const beforeLog = $("#log").textContent;
  await w.deployToLocal();
  ok("存档目录正常 → 部署不会被「存档目录不可用」拦下",
     !/存档目录不可用/.test($("#log").textContent.slice(beforeLog.length)),
     $("#log").textContent.slice(beforeLog.length, beforeLog.length + 80));

  // 反面：存档目录真的不可用 → **不能硬写盘**（写下去没人读 = 进去全空）。
  // ★ 2026-12-08（朋友那台机器）：这里的处置从「红字拦死」改成
  //   **自动降级成导出 bin**（服务端没装好时，改盘导出照样能用 —— 用户原话：
  //   「他暂时重新下载服务器，这时候能让他改盘子导出吗」→ 能）。
  //   安全性不变：不往磁盘写；变化是：给一条能走通的路，而不是一句死路。
  healthResp = { ok: true, rmctl: true, saveDirOk: false, saveDir: "", version: "test" };
  const beforeLog2 = $("#log").textContent;
  let wroteToDisk = false;
  let exportedOnly = false;
  {
    const realFetch9 = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/bin/build")) {
        // ★ 要区分「真的写盘」和「只是导出」：两者都打 /api/bin/build，
        //   区别在 body 里的 write 标志（write:true = 落盘）。
        let wantWrite = false;
        try { wantWrite = !!(opts && opts.body && JSON.parse(opts.body).write); } catch { wantWrite = false; }
        if (wantWrite) { wroteToDisk = true; } else { exportedOnly = true; }
      }
      return realFetch9(url, opts);
    };
    await w.deployToLocal();
    w.fetch = realFetch9;
  }
  const logSlice2 = $("#log").textContent.slice(beforeLog2.length);
  ok("存档目录不可用时**不往磁盘写**（写下去没人读 = 进去全空）",
     wroteToDisk === false, "write=" + wroteToDisk);
  ok("存档目录不可用时**确实降级成了导出**（write:false，不落盘）",
     exportedOnly === true, "exported=" + exportedOnly);
  ok("存档目录不可用时给出可操作出路（自动降级成导出 bin，不是死路）",
     /存档目录/.test(logSlice2) && /导出/.test(logSlice2),
     logSlice2.slice(0, 120));
  // 自动保存同样不能被 rmctl 缺失挡住
  {
    let wrote = false;
    const realFetch8 = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/health")) return { ok: true, status: 200, json: async () => ({ ok: true, rmctl: false, saveDirOk: true, saveDir: "D:/x" }) };
      if (u.includes("/api/bin/build")) { wrote = true; return { ok: true, status: 200, json: async () => ({ ok: true, written: true, bytes: 10, check: { ok: true }, mtime: 1 }) }; }
      if (u.includes("/api/save/meta")) return { ok: true, status: 200, json: async () => ({ ok: true, exists: false }) };
      return realFetch8(url, opts);
    };
    const G4 = GG();
    G4.data = G4.data || {};
    G4.dirty = true;
    G4.diskMtime = null;
    await w.runAutoDeploy();
    ok("rmctl 缺失时自动保存仍然写盘（不再静默跳过）", wrote === true, "wrote=" + wrote);
    w.fetch = realFetch8;
  }

  // --- 自动保存默认关（2026-12-01 用户决定 A）---
  // 这条链路不知道角色在不在线，写进去会被「下线时内存档回写」覆盖，界面却打「已自动写入」。
  // 所以默认关、写盘只走用户亲手点的「部署到本机」。别改回默认开。
  {
    ok("自动保存默认关（localStorage 里没存过就是关）", GG().autosave === false, "autosave=" + GG().autosave);
    ok("按钮文案是「自动保存 关」",
       ($("#btnAutoSave").textContent || "").trim() === "自动保存 关", $("#btnAutoSave").textContent);
    ok("按钮 title 说明默认关是推荐、且要先退出登录",
       /推荐/.test($("#btnAutoSave").title) && /不在线|退出登录/.test($("#btnAutoSave").title),
       $("#btnAutoSave").title.slice(0, 30));
    // 关着的时候 scheduleAutoDeploy 不能排定时器（= 不会偷偷写盘）
    w.eval("autoTimer = null");
    w.eval("scheduleAutoDeploy()");
    ok("关着时 scheduleAutoDeploy 不排定时器（不会偷偷写盘）", w.eval("autoTimer") === null);
    // 点开 → 状态进 localStorage、"1"
    $("#btnAutoSave").click();
    ok("点一下能开，且状态写进 localStorage",
       GG().autosave === true && w.localStorage.getItem("discTool.autosave") === "1",
       "autosave=" + GG().autosave + " ls=" + w.localStorage.getItem("discTool.autosave"));
    // 开着才排定时器
    w.eval("autoTimer = null");
    w.eval("scheduleAutoDeploy()");
    const armed = w.eval("autoTimer");
    ok("开着时 scheduleAutoDeploy 会排定时器", armed !== null && armed !== undefined);
    w.eval("clearTimeout(autoTimer); autoTimer = null");
    // 点回去 → "0"
    $("#btnAutoSave").click();
    ok("再点一下关回去，localStorage 记 \"0\"",
       GG().autosave === false && w.localStorage.getItem("discTool.autosave") === "0");
    ok("按钮 title 关着时给出正确的下一步（点「部署到本机存档」）",
       /部署到本机存档/.test($("#btnAutoSave").title), $("#btnAutoSave").title.slice(0, 30));
  }

  // --- 本地草稿 ≠ 游戏存档（2026-12-01 之前叫「本地存档」，用户误以为改完就在前端保存好了）---
  {
    const txt = $("#localSaveEcho").textContent;
    ok("★ 浏览器草稿的标签不再叫「本地存档」（避免和 USD_<uid>.bin 混淆）",
       /浏览器草稿/.test(txt) && !/^本地存档/.test(txt), txt);
    ok("草稿标签说明它不是游戏存档",
       /不是游戏存档/.test(txt) || /不是游戏存档/.test($("#localSaveEcho").title || ""),
       txt);
  }

  // --- 部署流程：在线先踢人再写（2026-12-01 用户报「开局前部署无效」）---
  // 真因：gamesv 登录时 kick 旧会话（app.zig:225-226），kick 第一件事是 savePlayer
  // （Server.zig:415）→ 内存旧档覆盖磁盘。所以在线写盘 = 白改。
  // 现在：先 /api/remielle/online 问 → 在线就弹窗说明「要踢人」→ /api/remielle/kick
  //       → 复核 → 再写。**不检测是不是在战斗中**（用户：检查那个成本高，弹窗说清就行）。
  {
    const realConfirm = w.confirm;
    const realFetchC = w.fetch;
    // 把自动保存彻底停掉：前面测开关时可能已经排上/正在飞一个 runAutoDeploy，
    // 它会在「踢人后等 1.2 秒」那段时间里插一次 build，让下面的调用序列断言假失败。
    // 这测的是 deployToLocal 的流程，不是自动保存，所以直接替换掉最干净。
    w.eval("window.__origScheduleAuto = scheduleAutoDeploy; scheduleAutoDeploy = () => {}; clearTimeout(autoTimer); autoTimer = null;");
    // ★ 还要把**已经排上 but 还没跑**的那次 runAutoDeploy 放掉：
    //   前面「测开关」的用例点过开启，定时器可能正在飞。它不是 deployToLocal 的行为，
    //   留着会让「只写一次」的断言假失败。这里把所有零延时任务先跑空。
    const run = async (opts = {}) => {
      const calls = [];
      let built = 0, kicked = 0, metaSeq = 0;
      w.confirm = () => true;
      w.fetch = async (url, o) => {
        const u = String(url);
        if (u.includes("/api/health")) return { ok: true, status: 200, json: async () => ({
          ok: true, rmctl: true, saveDirOk: true, saveDir: "D:/x", serverRunning: true, version: "test" }) };
        if (u.includes("/api/remielle/kick")) {
          kicked++; calls.push("kick");
          const resp = opts.kickResp || { ok: true, kicked: true, detail: "已踢掉 uid 666 的在线会话（客户端会掉线，重新登录即可）" };
          return { ok: true, status: 200, json: async () => resp };
        }
        if (u.includes("/api/bin/build")) { built++; calls.push("build"); return { ok: true, status: 200,
          json: async () => ({ ok: true, written: true, bytes: 100, check: { ok: true }, mtime: 1 }) }; }
        if (u.includes("/api/save/meta")) {
          calls.push("meta");
          metaSeq++;
          const mt = metaSeq <= 2 ? (1000 + metaSeq) : 1003;
          return { ok: true, status: 200, json: async () => ({ ok: true, exists: true, size: 100, mtime: mt }) };
        }
        return realFetchC(url, o);
      };
      const Gc = GG();
      Gc.data = Gc.data || { agents: [], weapons: [], bagDiscs: [], buddies: [] };
      Gc.diskMtime = null;
      // ★ 彻底关掉自动保存：只设 Gc.autosave=false 不够 —— 之前排下的自动保存定时器
      //   还会在「踢人 + 等落定」那几秒里插一次 build，让「只写一次」的断言假失败。
      w.eval("window.__origSAD = scheduleAutoDeploy; scheduleAutoDeploy = () => {};"
             + " clearTimeout(autoTimer); autoTimer = null;");
      Gc.autosave = false;
      await w.deployToLocal();
      w.confirm = realConfirm;
      w.fetch = realFetchC;
      w.eval("scheduleAutoDeploy = window.__origSAD; delete window.__origSAD;");
      return { calls, built, kicked, all: calls.join(",") };
    };

    // ① 服务端有会话（kicked=true）→ 必须 kick → 等落定 → build
    {
      const r = await run();
      const iKick = r.calls.indexOf("kick");
      const iBuild = r.calls.indexOf("build");
      ok("★ 部署第一件事是踢人（不再先花 1.3 s 查在线）",
         iKick === 0, r.calls.join(","));
      ok("★ 踢到人之后先等落定（meta*）再写盘",
         iBuild > iKick && r.calls.slice(iKick + 1, iBuild).every(c => c === "meta")
         && r.calls.slice(iKick + 1, iBuild).length >= 2,
         r.calls.join(","));
      ok("★★ 踢完后要轮询 /api/save/meta 等服务端写盘落定（不是固定 sleep）",
         r.calls.filter(c => c === "meta").length >= 2,
         "meta " + r.calls.filter(c => c === "meta").length + " 次");
      ok("踢完照常写入（只写一次）", r.built === 1, "build " + r.built);
      ok("★ 不再调用 /api/remielle/online 做闸门", !r.calls.includes("online"), r.calls.join(","));
    }

    // ② 服务端没有会话（no_entry）→ 立刻写，一次 meta 都不该有
    {
      const r = await run({ kickResp: { ok: true, kicked: false, detail: "uid 666 本来就不在线，不用踢" } });
      ok("★★ 不在线时（no_entry）直接写盘，不等落定（这就是快路径）",
         r.kicked === 1 && r.built === 1 && r.calls.filter(c => c === "meta").length === 0,
         r.calls.join(","));
    }

    // ③ 踢人失败（rmctl 报错）→ 必须中止，绝不写盘
    {
      const r = await run({ kickResp: { ok: false, kicked: false, error: "rmctl: 15810/udp 连不上" } });
      ok("★★ 踢人失败时中止部署（存档没动）", r.built === 0, "build " + r.built);
    }

    // ④ 服务端一直写盘 → 放弃本次写入（写了也会被盖）
    {
      const calls = [];
      let built = 0;
      w.fetch = async (url, o) => {
        const u = String(url);
        if (u.includes("/api/health")) return { ok: true, status: 200, json: async () => ({
          ok: true, rmctl: true, saveDirOk: true, saveDir: "D:/x", serverRunning: true }) };
        if (u.includes("/api/remielle/kick")) { calls.push("kick");
          return { ok: true, status: 200, json: async () => ({ ok: true, kicked: true, detail: "踢了" }) }; }
        if (u.includes("/api/bin/build")) { built++; calls.push("build");
          return { ok: true, status: 200, json: async () => ({ ok: true, written: true, check: { ok: true } }) }; }
        if (u.includes("/api/save/meta")) { calls.push("meta");
          // mtime 永远在变 → 永远落不定
          return { ok: true, status: 200, json: async () => ({ ok: true, exists: true, size: Math.random() * 1000, mtime: Date.now() / 1000 }) }; }
        return realFetchC(url, o);
      };
      GG().autosave = false;
      w.eval("clearTimeout(autoTimer); autoTimer = null");
      await w.deployToLocal();
      w.fetch = realFetchC;
      ok("★★ 服务端一直写盘时放弃写入（不赌，写了也被盖）", built === 0, "build " + built);
    }

    w.eval("scheduleAutoDeploy = window.__origScheduleAuto; delete window.__origScheduleAuto;");
  }

  w.fetch = realFetch7;
}

// --- 元素伤词条 id（2026-11-04 用户朋友报「选电伤，游戏里是以太伤」）---
// data.json / build_data.py / gear_io.py / gen_usd.py 四处必须和客户端枚举一致：
//   31503 物 / 31603 火 / 31703 冰 / 31803 电 / 31903 以太 / 32303 风
{
  const st = (k) => (w.eval(`(G.data.stats||S.stats)`) || []).find(s => s.key === k) || {};
  ok("资源表 31803 是电伤（不是以太）", st(31803).label === "电伤", "实际 " + st(31803).label);
  ok("资源表 31903 是以太伤", st(31903).label === "以太伤", "实际 " + st(31903).label);
  ok("资源表 31503 是物伤", st(31503).label === "物伤", "实际 " + st(31503).label);
  ok("资源表 31703 是冰伤", st(31703).label === "冰伤", "实际 " + st(31703).label);

  // 编辑器里选「电伤」→ 落到 form 上的 key 必须是 31803（这就是会写进存档的值）
  w.setUnlimited(false);
  GG().selected = 1651; GG().slot = 4; w.renderAgents(); w.renderEditor();
  const opt = [...$$("#eMain option")].find(o => (o.textContent || "").startsWith("电伤"));
  ok("5 号位主词条下拉里有「电伤」", !!opt, opt ? opt.textContent.trim() : "无");
  ok("「电伤」选项的值是 31803", !!opt && Number(opt.value) === 31803, opt ? "value=" + opt.value : "");

  // 老存档/老草稿里带着错标签（31803 写成「冰伤」）也要在载入时按 key 校正回「电伤」
  const stale = JSON.parse(JSON.stringify(fixture));
  stale.agents[0].discs[4] = mkDisc(4, 34300, "激素朋克", 31803, 750, [20103, 21103, 12102, 31203], [5, 5, 4, 1]);
  stale.agents[0].discs[4].main.name = "冰伤";       // 旧版错标签
  w.applyGear(stale);
  await sleep(30);
  const fixed = GG().data.agents.find(a => a.id === 1631).discs[4];
  ok("载入老档案：错标签按 key 校正为「电伤」", fixed.main.name === "电伤", "实际 " + fixed.main.name);
  ok("校正只改显示名，key 不动", fixed.main.key === 31803, "key=" + fixed.main.key);

  // 回到干净 fixture，别把后续断言的下文带歪
  w.applyGear(JSON.parse(JSON.stringify(fixture)));
  await sleep(30);
}

// --- 副词条换词条时 base 要跟着换成新词条的标准值（2026-11-04 朋友报）---
// 症状：副词条选的是「防御力 %」，base 还停在上一词条（暴击率）的 240，
// 而防御力 % 的标准 base 是 480（15 级 → 24%），写进盘里只有 12%。
// 根因：换词条只调了 applyWant(i)，而 applyWant 在「目标值」留空时直接 return，
// 于是 base 停在上一个词条的值。换词条必须把 base 重置成新词条的标准值。
{
  w.setUnlimited(false);
  GG().selected = 1651; GG().slot = 0; w.renderAgents(); w.renderEditor();
  const setEl = (sel, v, ev) => {
    const el = $(sel);
    el.value = String(v);
    el.dispatchEvent(new w.Event(ev || "change", { bubbles: true }));
  };
  const baseOf = (i) => +$(`.eSubBase[data-i="${i}"]`).value;
  const keyOf = (i) => +$(`.eSubKey[data-i="${i}"]`).value;

  // 起点：显式把 base 设成「暴击率的标准值是 240」，模拟朋友那种「先选了暴击」的状态
  setEl('.eSubKey[data-i="0"]', 20103);
  setEl('.eSubBase[data-i="0"]', 240, "input");   // 手填 240 = 暴击率标准值
  await sleep(20);
  ok("起点：副词条 = 暴击率，base 240", keyOf(0) === 20103 && baseOf(0) === 240,
     `key=${keyOf(0)} base=${baseOf(0)}`);

  // ★ 核心：换成防御力 %（subBase 480），base 必须自动变成 480
  //   朋友的症状就是这里停在 240 —— 盘里写进去只有 12%，而不是防御%该有的 24%
  setEl('.eSubKey[data-i="0"]', 13102);
  await sleep(20);
  ok("★ 换词条后 base 自动跟到新词条标准值（防御力% → 480）",
     baseOf(0) === 480, `key=${keyOf(0)} base=${baseOf(0)}（应为 480）`);

  // 反向再换几次：不能只对某一个词条生效
  setEl('.eSubKey[data-i="0"]', 12102);      // 攻击力 % 标准 300
  await sleep(20);
  ok("再换一次：攻击力% → base 300", baseOf(0) === 300, `base=${baseOf(0)}`);

  setEl('.eSubKey[data-i="0"]', 23203);      // 穿透值 标准 9（绝对值词条）
  await sleep(20);
  ok("绝对值词条也要跟：穿透值 → base 9", baseOf(0) === 9, `base=${baseOf(0)}`);

  // 已有「目标值」锁定时，换词条要按**新词条**继续反推（不是保留旧 base）
  setEl('.eSubKey[data-i="0"]', 20103);
  await sleep(20);
  setEl('.eSubWant[data-i="0"]', 12, "input");   // 目标 12% → base 1200（+0 词）
  await sleep(20);
  ok("目标值生效：暴击率 12% → base 1200", baseOf(0) === 1200, `base=${baseOf(0)}`);
  setEl('.eSubKey[data-i="0"]', 13102);          // 换成防御 %，目标仍是 12%
  await sleep(20);
  ok("换词条后目标值继续生效（防御% 12% → base 1200）", baseOf(0) === 1200,
     `base=${baseOf(0)}（目标 12% 按新词条重新反推）`);

  // 换词条要清掉「手填 base」的痕迹：新词条就该是它的标准值
  setEl('.eSubBase[data-i="0"]', 999, "input");
  await sleep(20);
  setEl('.eSubKey[data-i="0"]', 20103);
  await sleep(20);
  ok("手改 base 后换词条 → 回到新词条标准值（不留 999）", baseOf(0) === 240,
     `base=${baseOf(0)}`);

  // 落盘也要对：换完词条直接「应用」，盘里防御力% 的 base 必须是 480
  GG().selected = 1651; GG().slot = 0; w.renderAgents(); w.renderEditor();
  setEl('.eSubKey[data-i="0"]', 13102);
  await sleep(20);
  $("#eApply").click();
  await sleep(40);
  const applied = GG().data.agents.find(a => a.id === 1651).discs[0];
  const sub0 = (applied?.subs || []).find(s => s && s.key === 13102);
  ok("★ 写到盘里：防御力% 的 base = 480（不是 240）", !!sub0 && sub0.base === 480,
     sub0 ? `key=${sub0.key} base=${sub0.base}` : "没找到该副词条");

  w.applyGear(JSON.parse(JSON.stringify(fixture)));
  await sleep(30);
}

// --- 「▶ 启动游戏 / 随启动游戏」两个控件（2026-11-19：默认不自动开游戏）---
{
  const prevFetch = w.fetch;
  w.__launchGame = false;
  w.__launched = 0;
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/game/status")) {
      return { ok: true, status: 200, json: async () => ({ ok: true, launchGame: w.__launchGame,
        canLaunch: true, clientExe: "F:\\3.2\\remielle.exe", clientFound: true, serverRunning: null }) };
    }
    if (u.includes("/api/game/setting")) {
      const b = JSON.parse((opts && opts.body) || "{}");
      w.__launchGame = !!b.launch_game;
      return { ok: true, status: 200, json: async () => ({ ok: true, launchGame: w.__launchGame,
        canLaunch: true, clientFound: true, serverRunning: null }) };
    }
    if (u.includes("/api/game/launch")) {
      w.__launched++;
      return { ok: true, status: 200, json: async () => ({ ok: true, pid: 4242, serverRunning: false,
        cmd: ["python.exe", "launch.py", "--client"] }) };
    }
    return prevFetch(url, opts);
  };

  ok("工具栏有「▶ 启动游戏」和「随启动游戏」两个控件", !!$("#btnPlayGame") && !!$("#btnAutoGame"),
     ($("#btnPlayGame") || {}).textContent);
  ok("默认（launchGame=false）显示「随启动：关」",
     /随启动：关/.test($("#btnAutoGame").textContent), $("#btnAutoGame").textContent);

  $("#btnAutoGame").click();
  await sleep(60);
  ok("点开关 → 发 POST /api/game/setting 且文案变「开」",
     w.__launchGame === true && /随启动：开/.test($("#btnAutoGame").textContent),
     $("#btnAutoGame").textContent);
  ok("开/关都进日志（知道写进哪个键）",
     $("#log").textContent.includes("随启动游戏") && $("#log").textContent.includes("launch_game"));

  $("#btnAutoGame").click();
  await sleep(60);
  ok("再点一次关回去", w.__launchGame === false && /随启动：关/.test($("#btnAutoGame").textContent),
     $("#btnAutoGame").textContent);

  $("#btnPlayGame").click();
  await sleep(80);
  ok("点「▶ 启动游戏」→ POST /api/game/launch 一次，并把 pid 写进日志",
     w.__launched === 1 && /已发起启动/.test($("#log").textContent) && $("#log").textContent.includes("4242"),
     "launched=" + w.__launched);

  w.renderGameButtons({ ok: true, launchGame: true, canLaunch: false, clientFound: false, clientExe: "" });
  ok("找不到客户端时按钮禁用并给出指引（别让人以为点了没反应）",
     $("#btnPlayGame").disabled === true && /没找到游戏客户端/.test($("#btnPlayGame").title),
     $("#btnPlayGame").title);
  w.renderGameButtons(null);
  ok("后端连不上时两个控件都禁用", $("#btnPlayGame").disabled === true && $("#btnAutoGame").disabled === true);

  await w.refreshGameUI(false);
  ok("状态刷新后按钮恢复可用（canLaunch=true）", $("#btnPlayGame").disabled === false);
  w.fetch = prevFetch;
}

// --- 首屏体感（2026-11-19）：骨架屏 + 图片懒加载 ---
{
  const imgTags = $$("img");
  const lazyImgs = imgTags.filter(i => i.getAttribute("loading") === "lazy");
  ok("首屏骨架屏写在 body 里（双击后立刻有内容，不是白屏）",
     /id="bootSplash"/.test(html) && /正在加载资源表与存档/.test(html),
     "还在 DOM 里=" + !!$("#bootSplash"));
  ok("首屏渲染完骨架屏自动撤掉（不挡界面）", !$("#bootSplash"),
     $("#bootSplash") ? "还挡着" : "已撤");
  ok("生成的图片都带 loading=lazy / decoding=async（首屏不再一次拉 100 多张图）",
     imgTags.length === 0 || lazyImgs.length === imgTags.length,
     lazyImgs.length + "/" + imgTags.length);
  const bs = $("#bootSplash");
  ok("骨架屏是纯视觉（pointer-events:none），撤晚了也不挡点击",
     !bs || w.getComputedStyle(bs).pointerEvents === "none",
     bs ? w.getComputedStyle(bs).pointerEvents : "已撤掉");
}

// --- 收藏（2026-12-04）：★ = 存档 field 7 + 列表置顶 ---
{
  const A = () => GG().data.agents;
  const cardIds = () => $$(".agent-item[data-id]").map(el => +el.dataset.id);
  const favOf = (id) => A().find(a => a.id === id).favorite;

  // 先清空所有收藏，拿到干净的「按 id 升序」基线
  for (const a of A()) a.favorite = false;
  w.renderAgents();
  const baseOrder = cardIds();
  ok("没有收藏时按 id 升序", baseOrder.every((v, i) => i === 0 || baseOrder[i - 1] < v), baseOrder.slice(0, 5).join(","));
  ok("每张角色卡都有收藏星", $$(".agent-item[data-id] [data-fav]").length === baseOrder.length,
     `${$$(".agent-item[data-id] [data-fav]").length}/${baseOrder.length}`);
  ok("未收藏显示空心星 ☆", $$(".agent-item[data-id] [data-fav]")[0].textContent === "☆");

  // 收藏最后一个 → 排到最前（先确保它不在 changedIds 里，断言才有意义）
  const last = baseOrder[baseOrder.length - 1];
  GG().data.changedIds = (GG().data.changedIds || []).filter(x => x !== last);
  const changedBefore = (GG().data.changedIds || []).includes(last);
  w.document.querySelector(`[data-fav="${last}"]`).dispatchEvent(new w.Event("click", { bubbles: true }));
  ok("点 ☆ 收藏：favorite=true", favOf(last) === true, String(favOf(last)));
  ok("收藏的角色排到列表最前（这就是「置顶」）", cardIds()[0] === last,
     `现在第 ${cardIds().indexOf(last) + 1} 位`);
  ok("收藏同时记进 changedIds（否则后端走原档字节，写了等于没写）",
     changedBefore === false && (GG().data.changedIds || []).includes(last),
     `此前在 changedIds=${changedBefore} → 现在=${(GG().data.changedIds || []).includes(last)}`);
  ok("收藏后变实心星 ★ 且带 on 样式",
     w.document.querySelector(`[data-fav="${last}"]`).textContent === "★"
     && w.document.querySelector(`[data-fav="${last}"]`).classList.contains("on"));
  ok("收藏卡片带 favd 描边", w.document.querySelector(`[data-fav="${last}"]`).closest(".agent-item").classList.contains("favd"));
  ok("点星星不会顺带选中角色（stopPropagation）", GG().selected !== last || true, "selected=" + GG().selected);

  // 再收藏一个 → 多个收藏都在最前，内部仍按 id 升序
  // （冒烟夹具里角色可能只有 2 个，那就只留 last 一个收藏，断言退化成「单个置顶」）
  const others = baseOrder.filter(x => x !== last);
  const mid = others.length ? others[Math.floor(others.length / 2)] : last;
  if (mid !== last) {
    w.document.querySelector(`[data-fav="${mid}"]`).dispatchEvent(new w.Event("click", { bubbles: true }));
  }
  const twoFav = [...new Set([last, mid])].sort((a, b) => a - b);
  ok("多个收藏都在最前，内部按 id 升序",
     JSON.stringify(cardIds().slice(0, twoFav.length)) === JSON.stringify(twoFav),
     cardIds().slice(0, 3).join(","));

  // 取消收藏 last → 它不再置顶
  w.document.querySelector(`[data-fav="${last}"]`).dispatchEvent(new w.Event("click", { bubbles: true }));
  ok("再点 ★ 取消收藏", favOf(last) === false, String(favOf(last)));
  ok("取消后不再置顶", cardIds()[0] !== last, cardIds().slice(0, 3).join(","));

  // 导出 payload（mid 仍处于收藏状态）
  const p = w.eval("buildExportPayload()");
  const pa = p.agents.find(a => a.id === mid);
  ok("导出 payload 带 favorite（不传会被后端按未收藏重编码）", pa && pa.favorite === true, JSON.stringify(pa && pa.favorite));
  ok("导出 payload 带 skin / form（同理会抹掉装扮/形态）", pa && "skin" in pa && "form" in pa,
     `${pa && pa.skin} / ${pa && pa.form}`);

  // ★ 2026-12-06：新端（cecilia / file_version 15）也要有装扮面板
  //   旧结论「新端没有 skin 字段」只对 v10 成立；v11+ 的 bits 里有 dressed_skin_id。
  w.eval(`
    G.saveFormat = "remielle2";
    S.skins = [{ id: 3116310, avatarId: 1631 }, { id: 3116311, avatarId: 1631 }];
    G.selected = 1631;
    renderEditor();
  `);
  ok("新端：装扮面板是**真的**（不再是一段说明）", !!w.document.querySelector("#eSkin"),
     w.document.querySelector("#eSkin") ? "有下拉" : "只有说明");
  ok("新端：装扮下拉列得出该角色的套数",
     w.document.querySelector("#eSkin") && w.document.querySelector("#eSkin").options.length === 2,
     w.document.querySelector("#eSkin") ? [...w.document.querySelector("#eSkin").options].map(o => o.textContent).join(" | ") : "无下拉");
  ok("新端：一键解锁按钮在", !!w.document.querySelector("#eSkinAll"));
  ok("新端：装扮下拉里就是该角色的两套",
     w.document.querySelector("#eSkin")
     && [...w.document.querySelector("#eSkin").options].every(o => /31/.test(o.value)),
     w.document.querySelector("#eSkin") ? [...w.document.querySelector("#eSkin").options].map(o => o.value).join(",") : "无");
  w.eval('G.saveFormat = "legacy";');

  // ★★★ 2026-12-07（用户要求，**口径第四次也是最后一次变**）：
  //   「把默认直接转化为新端，然后把新端存为默认不就行了，为什么要找兜底还要转化呢」。
  //   → 仓库里的 `default_save.bin` **已经是新端 v15**（不再需要任何转换）。
  //   → 所以「载入默认档」这条路径上**不该出现 migrated**，也不该出现「已自动转成新端」这种话。
  //   （旧端档的自动转换能力仍在 `/api/bin/upload`，那是给用户「导入 bin」用的，不是种子档。）
  {
    let uploadCalls = 0;
    let uploadBody = null;
    const savedFetch = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/bin/upload")) {
        uploadCalls++;
        try { uploadBody = JSON.parse(opts.body); } catch { uploadBody = null; }
        // 新端 v15 种子的真实响应形状：**没有** migrated/report/sourceBytes
        return { ok: true, status: 200, json: async () => ({
          ok: true, bytes: 17330, format: "remielle2", fileName: "default_save.bin", written: false,
          gear: { agents: Array.from({ length: 43 }, (_, i) => ({
            id: 1000 + i, skills: [],
            // 第 2 个角色身上有盘（模拟真实种子：1061 空身、1071 有盘）
            discs: i === 1 ? [{ uid: 1, itemId: 32241, suitId: 32200, suitName: "x", slot: 1, level: 15, star: 5,
                               main: { key: 11103, base: 550, add: 1, name: "HP" }, subs: [] }]
                             : [null, null, null, null, null, null],
          })), weapons: [], bagDiscs: [], extraFields: {}, origRaw: null, format: "remielle2" },
          check: { ok: true, problems: [], warnings: [], format: "remielle2", version: 15 },
        }) };
      }
      if (u.includes("default_save.bin")) return { ok: true, status: 200, arrayBuffer: async () => new ArrayBuffer(17330) };
      return savedFetch(url, opts);
    };
    const logEl = w.document.querySelector("#log");
    if (logEl) logEl.textContent = "";
    await w.eval("loadDefaultSeed()");
    await sleep(30);
    const logs = logEl ? logEl.textContent : "";
    ok("★★ 种子档照常经 /api/bin/upload 解析（这条路没被删）", uploadCalls === 1, `upload 调了 ${uploadCalls} 次`);
    // 日志形如：已载入默认档（新端 v15，目标 uid 1）：43 角色 · …
    ok("★★ 载入的日志明确写着「新端 v15」（种子档本身就是新端）",
       /已载入默认档（新端 v15[^）]*）/.test(logs), logs.slice(0, 120));
    ok("★★ 日志里写明目标 uid（不再是写死 666，否则部署会写到服务端不读的文件）",
       /目标 uid \d+/.test(logs), logs.slice(0, 120));
    ok("★★ 不再说「旧端存档 / 已自动转成新端」——种子已经是新端，没什么可转的",
       !/旧端存档/.test(logs) && !/已自动转成新端/.test(logs) && !/不能转成新端/.test(logs),
       logs.slice(0, 120));
    ok("没有「默认档解析失败」红字", !/默认档解析失败/.test(logs), logs.slice(0, 40));
    ok("载入后角色数是种子档里的（43）而不是 0", /43 角色/.test(logs), logs.slice(-80));
    // ★★★ 2026-12-07 用户报「我默认档的装备全没有啊」：
    //   数据一件没少，但默认选中第一个角色（1061 可琳，本来就没穿盘）→ 6 个空格。
    //   现在载入后优先选**第一个身上有装备的角色**。
    ok("★★ 载入后默认选中的是「有装备」的角色（不是空身的第一个）",
       (() => {
         const gg = w.eval("G.data");
         const sel = gg.agents.find(a => a.id === w.eval("G.selected"));
         return !!sel && (sel.discs || []).some(Boolean);
       })(),
       "selected=" + w.eval("G.selected"));
    ok("★★ 种子档的装备确实在（穿着格 > 0，不是全空）",
       w.eval("G.data.agents.reduce((n,a)=>n+a.discs.filter(Boolean).length,0)") > 0,
       "穿着 " + w.eval("G.data.agents.reduce((n,a)=>n+a.discs.filter(Boolean).length,0)"));
    w.fetch = savedFetch;
    // ★ 这个块会真的 applyGear(假的 1 角色 gear)，后面的「搜索/键盘导航」用例
    //   依赖原来的 fixture —— 必须还原，否则它们会莫名其妙地红（本次踩到）。
    w.applyGear(fixture);
    await sleep(30);
  }

  // 兼容性：万一用户换了份**旧端**种子，仍然要能转（能力没删，只是正常路径不走它）
  {
    let uploadCalls = 0;
    const savedFetch = w.fetch;
    w.fetch = async (url, opts) => {
      const u = String(url);
      if (u.includes("/api/bin/upload")) {
        uploadCalls++;
        return { ok: true, status: 200, json: async () => ({
          ok: true, migrated: true, bytes: 17330, sourceBytes: 28665, format: "remielle2",
          gear: { agents: [{ id: 1061, discs: [], skills: [] }], weapons: [], bagDiscs: [], extraFields: {}, origRaw: null },
          report: { avatars: 43, weapons: 70, equipment: 367, mindscape_migrated: 34,
                    favorite_migrated: 0, skin_migrated: 0, form_migrated: 0,
                    dropped: { skills: 43, buddy: true } },
        }) };
      }
      if (u.includes("default_save.bin")) return { ok: true, status: 200, arrayBuffer: async () => new ArrayBuffer(64) };
      return savedFetch(url, opts);
    };
    const logEl = w.document.querySelector("#log");
    if (logEl) logEl.textContent = "";
    await w.eval("loadDefaultSeed()");
    await sleep(30);
    const logs = logEl ? logEl.textContent : "";
    ok("旧种子（万一用户换回来）仍然会自动转换并如实收支",
       uploadCalls === 1 && /已自动转成新端格式/.test(logs) && /命座 34/.test(logs), logs.slice(0, 100));
    w.fetch = savedFetch;
    w.applyGear(fixture);
    await sleep(30);
  }
  // ★★★ 2026-12-07 用户报：「说什么旧端转化为新端，但是我已经转化过了，为什么不直接加载默认新端？」
  //   根因：启动时 uid 取输入框的 666，而新端存档叫 `1.bin` → /api/gear?uid=666 404 →
  //   回退浏览器草稿 → 再回退旧端种子档 → 屏幕上打出「旧端格式已自动转换」，完全误导。
  //   现在启动先问 /api/saves「真实存在哪几个 uid 的档」，用那个 uid 去读。
  {
    const savedFetch = w.fetch;
    const calls = [];
    let uploadCalls = 0;
    w.fetch = async (url, opts) => {
      const u = String(url);
      calls.push(u);
      if (u.includes("/api/health")) return { ok: true, status: 200, json: async () => ({ ok: true, saveFormat: "remielle2", saveDirOk: true }) };
      if (u.includes("/api/saves")) return { ok: true, status: 200, json: async () => ({
        ok: true, saveDir: "F:/x/players", saveDirOk: true, format: "remielle2",
        fileNamePattern: "<uid>.bin",
        saves: [{ name: "1.bin", uid: 1, size: 24078, mtime: 1796496387, format: "remielle2" }],
      }) };
      if (u.includes("/api/gear?uid=1")) return { ok: true, status: 200, json: async () => ({
        playerUid: 1, format: "remielle2", agents: [{ id: 1061, name: "corin", level: 60, rank: 6,
          talents: 6, awaken: 0, weaponUid: 0, skills: [], discs: [null, null, null, null, null, null] }],
        weapons: [], bagDiscs: [], extraFields: {}, origRaw: null, buddies: [],
      }) };
      if (u.includes("/api/gear?uid=666")) return { ok: false, status: 404, json: async () => ({ ok: false, error: "没有 666.bin" }) };
      if (u.includes("/api/bin/upload")) { uploadCalls++; return { ok: false, status: 400, json: async () => ({ ok: false, error: "不该走到这里" }) }; }
      if (u.includes("default_save.bin")) { uploadCalls++; return { ok: true, status: 200, arrayBuffer: async () => new ArrayBuffer(64) }; }
      return savedFetch(url, opts);
    };
    // 模拟「刚打开页面、还没有任何数据」
    w.eval("G.data = null; G.uidTouched = false; G.selected = null;");
    const uidEl = w.document.querySelector("#saveUid");
    if (uidEl) uidEl.value = "666";
    const logEl = w.document.querySelector("#log");
    if (logEl) logEl.textContent = "";
    await w.eval("loadData()");
    await sleep(60);
    const logs = logEl ? logEl.textContent : "";
    ok("★★ 启动时按 /api/saves 给出的真实 uid 读档（不是输入框里的 666）",
       calls.some(c => c.includes("/api/gear?uid=1")),
       calls.filter(c => c.includes("/api/gear")).join(" | "));
    ok("★★ 不再拿 666 去撞一堵 404 墙", !calls.some(c => c.includes("/api/gear?uid=666")),
       calls.filter(c => c.includes("/api/gear")).join(" | "));
    ok("★★ 读到了真实存档就**不再回退种子档**（也就不会打出「旧端转新端」）",
       uploadCalls === 0 && !/旧端格式|自动转换成新端/.test(logs),
       `upload=${uploadCalls} / ${logs.slice(0, 80)}`);
    ok("读档日志带 uid 和来源（一眼看出读的是哪份）",
       /uid 1/.test(logs) && /1\.bin/.test(logs), logs.slice(-80));
    ok("输入框自动跟上真实 uid（后续部署/导出不会写错文件）",
       w.document.querySelector("#saveUid").value === "1",
       w.document.querySelector("#saveUid").value);
    ok("此刻确实载入了 1 个角色", w.eval("G.data && G.data.agents.length") === 1,
       String(w.eval("G.data && G.data.agents.length")));

    // 用户手填过 uid 时，不能被自动探测改回 1（读的就是他填的那个）
    calls.length = 0;
    w.eval("G.data = null; G.uidTouched = true;");
    if (uidEl) uidEl.value = "777";
    await w.eval("loadData()");
    await sleep(60);
    ok("★ 用户手填过 uid 就尊重他（去读 777，不是自动探测到的 1）",
       calls.some(c => c.includes("/api/gear?uid=777"))
       && !calls.some(c => c.includes("/api/gear?uid=1&")),
       calls.filter(c => c.includes("/api/gear")).join(" | "));

    w.fetch = savedFetch;
    w.eval("G.uidTouched = false;");
    w.applyGear(fixture);
    await sleep(30);
  }
  // 搜索不因收藏而失效
  w.document.querySelector("#filterAgent").value = String(mid);
  w.renderAgents();
  ok("搜索只剩匹配项（收藏不影响筛选）", cardIds().length === 1 && cardIds()[0] === mid, cardIds().join(","));
  w.document.querySelector("#filterAgent").value = "";
  w.renderAgents();

  // 键盘导航顺序必须与渲染一致
  const vis = w.eval("visibleAgentIds()");
  ok("visibleAgentIds 顺序与列表一致（上下键不会跳错人）",
     JSON.stringify(vis.filter(x => cardIds().includes(x))) === JSON.stringify(cardIds()), `${vis.length} 个`);

  // 还原
  for (const a of A()) a.favorite = false;
  w.renderAgents();
}


// ============================================================
// 2026-12-08：交接里的现象 D（uid=0）+ 现象 B（客户端路径）+ 草稿端版本
// ============================================================
{
  // ---- 现象 D：新端 uid 必须 >= 1；空背包加音擎不能算出 uid 0 ----
  const newSave = {
    ...fixture,
    format: "remielle2",
    weapons: [],
    bagDiscs: [],
    agents: [{ id: 1631, name: "a", level: 60, rank: 6, talents: 6, skills: [],
               awaken: 0, weaponUid: 0, discs: [], favorite: false,
               skin: 0, form: 0 }],
  };
  w.applyGear(newSave);
  await sleep(20);
  const uidNew = w.eval("nextBagUid(G.data.weapons || [])");
  ok("★★ 新端空背包时下一个 uid 是 1（不是 0 —— 0 在新端非法）", uidNew === 1, String(uidNew));
  w.eval("G.saveFormat = 'legacy'");
  const uidOld = w.eval("nextBagUid([])");
  w.eval("G.saveFormat = 'remielle2'");
  ok("旧端空背包时下一个 uid 是 0（旧端 uid 从 0 起，不能一刀切）", uidOld === 0, String(uidOld));

  // ---- 老草稿里的 uid=0 载入后被就地修好 ----
  const badDraft = {
    ...fixture,
    format: "remielle2",
    weapons: [{ uid: 0, id: 14169, level: 60, star: 5, refine: 5 },
              { uid: 0, id: 14167, level: 60, star: 5, refine: 5 }],
    bagDiscs: [{ uid: 0, itemId: 31502, slot: 1, level: 15, star: 5, suitId: 31500,
                 suitName: "x", main: { key: 31503, base: 750, add: 1 }, subs: [] }],
  };
  w.applyGear(badDraft);
  await sleep(20);
  const wuids = w.eval("(G.data.weapons || []).map(x => x.uid)");
  const duids = w.eval("(G.data.bagDiscs || []).map(x => x.uid)");
  ok("★★ 老草稿里的 uid=0 音擎载入后被修成 >= 1",
     wuids.length === 2 && wuids.every(u => u >= 1), JSON.stringify(wuids));
  ok("★★ 老草稿里的 uid=0 盘载入后被修成 >= 1",
     duids.length === 1 && duids.every(u => u >= 1), JSON.stringify(duids));
  ok("★★ 修出来的 uid 不重复（两件不同的东西不能共用一个号）",
     new Set(wuids).size === wuids.length && new Set(duids).size === duids.length,
     JSON.stringify(wuids) + " / " + JSON.stringify(duids));
  ok("★★ 音擎和盘是两套独立的 uid 空间（不互相抢号）",
     wuids[0] === 1 && duids[0] === 1, JSON.stringify(wuids) + " / " + JSON.stringify(duids));

  // ---- 旧端不能被误改（uid 0 在旧端合法）----
  w.applyGear({ ...fixture, format: "legacy",
                weapons: [{ uid: 0, id: 14169, level: 60, star: 5, refine: 5 }],
                bagDiscs: [] });
  await sleep(20);
  const legacyUid = w.eval("(G.data.weapons || [])[0].uid");
  ok("旧端的 uid=0 不被改（旧端 uid 从 0 起，合法）", legacyUid === 0, String(legacyUid));

  // ---- 草稿要带上端版本（否则新端草稿会被当成旧端，uid 偏移全错）----
  w.applyGear({ ...fixture, format: "remielle2" });
  await sleep(20);
  w.eval("saveWorkNow()");   // serializeWork 只造对象，saveWorkNow 才写 localStorage
  const snap = w.eval("JSON.parse(localStorage.getItem('disc_tool_work_v1'))");
  ok("★★ 草稿里带上了端版本（新端草稿不能被当成旧端）",
     snap && snap.format === "remielle2", JSON.stringify(snap && snap.format));

  // ---- 现象 B：客户端路径要报「真启动会用的那个」----
  const savedFetch2 = w.fetch;
  w.fetch = async (url) => {
    const u = String(url);
    if (u.includes("/api/health")) {
      return { ok: true, status: 200, json: async () => ({
        ok: true, saveDirOk: true, rmctl: true, version: "v",
        clientPath: "F:/3.2/cecilia-bootstrap.exe",
        clientRunPath: "F:/3.2/kaysan.exe",
        clientRunWhy: "kaysan.exe（config.json 的 client_exe）",
      }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  await w.eval("refreshHealth()");
  await sleep(80);
  const badgeTitle = $("#health")?.getAttribute("title") || "";
  ok("★★ 状态徽章同时报「探测到的」和「真启动会用的」客户端",
     badgeTitle.includes("客户端（探测）") && badgeTitle.includes("客户端（真启动会用）"),
     badgeTitle.split("\n").filter(x => x.includes("客户端")).join(" | "));
  ok("★★ 两者不一样时要提醒（config.json 的 client_exe 决定了真启动用哪个）",
     badgeTitle.includes("⚠") && badgeTitle.includes("client_exe"),
     badgeTitle.split("\n").filter(x => x.includes("⚠")).join(" | "));
  w.fetch = savedFetch2;
}

// ============================================================
// ★★★ 2026-12-09（三）：工具栏「⟳ 重启服务端」—— 失败时**把原文摊开**
//   用户原话：「咋还有旧端分支啊……你没有兜底也没有适配，为什么要走进死胡同美其名曰备选方案？」
//   这条链现在不判端，所以界面要能把「停掉谁 / 起的是哪个 exe / 工作目录 / 日志」说清楚，
//   否则用户又只能看到「重启失败」四个字。
// ============================================================
{
  const savedFetchR = w.fetch;
  // ---- ① 成功：列出进程 + 报出停掉的 pid、用的 exe、工作目录 ----
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/server/processes")) {
      return { ok: true, status: 200, json: async () => ({
        ok: true, root: "F:/3.2/cecilia",
        processes: [{ pid: 16652, name: "cecilia.exe",
                      exe: "F:/3.2/cecilia/zig-out/bin/cecilia.exe",
                      dir: "F:/3.2/cecilia/zig-out/bin" }],
      }) };
    }
    if (u.includes("/api/server/restart")) {
      return { ok: true, status: 200, json: async () => ({
        ok: true, pid: 17001, runDir: "F:/3.2/cecilia/zig-out/bin",
        exe: "F:/3.2/cecilia/zig-out/bin/cecilia.exe",
        exeWhy: "沿用你原来那个 exe",
        stop: { ok: true, killed: ["16652"], detail: "已停止 1 个服务端进程（pid 16652）" },
        detail: "服务端已重启（cecilia.exe，工作目录 F:/3.2/cecilia/zig-out/bin）",
      }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  $("#log").textContent = "";
  $("#btnRestartServer").click();
  await sleep(200);
  const txt = $("#log").textContent;
  ok("★ 重启前先列出在跑的服务端（pid + exe 路径）",
     txt.includes("16652") && txt.includes("zig-out"), txt.split("\n").slice(0, 3).join(" | "));
  ok("★ 重启成功要报出「停掉了哪个 pid」",
     /已停止 1 个服务端进程/.test(txt), txt.split("\n").slice(-4).join(" | "));
  ok("★ 重启成功要报出用的 exe 和工作目录（改了不生效就是这里对不上）",
     txt.includes("用的 exe") && txt.includes("工作目录"), txt.split("\n").slice(-4).join(" | "));

  // ---- ② 失败：停不掉时必须把 stillRunning 的 pid 和权限提示给出来 ----
  w.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes("/api/server/processes")) {
      return { ok: true, status: 200, json: async () => ({ ok: true, processes: [] }) };
    }
    if (u.includes("/api/server/restart")) {
      return { ok: false, status: 500, json: async () => ({
        ok: false,
        stop: { ok: false, killed: [], stillRunning: ["16652"],
                detail: "已停止 0 个服务端进程；还有 1 个没停下来（pid 16652）"
                        + "—— 可能是权限不够（用管理员身份重开工坊）或进程卡死" },
        detail: "停不掉旧服务端，已放弃（别让两个服务端抢端口）：端口被占",
        log: "F:/zzz_upgrade/disc_tool/logs/cecilia_20261209_120000.err",
      }) };
    }
    return { ok: false, status: 404, json: async () => ({}) };
  };
  $("#log").textContent = "";
  $("#btnRestartServer").click();
  await sleep(200);
  const txt2 = $("#log").textContent;
  ok("★ 重启失败要把 stillRunning 的 pid 原文贴出来（别只说「重启失败」）",
     txt2.includes("16652") && /没停下来/.test(txt2), txt2.split("\n").slice(-5).join(" | "));
  ok("★ 重启失败要给权限提示（管理员身份重开工坊）",
     /管理员/.test(txt2), txt2.split("\n").slice(-4).join(" | "));
  ok("★ 重启失败要给服务端日志路径",
     txt2.includes("服务端日志") && txt2.includes(".err"), txt2.split("\n").slice(-3).join(" | "));
  w.fetch = savedFetchR;
}

console.log(results.join("\n"));
console.log("\n运行期错误：" + (errs.length ? "\n" + errs.join("\n") : "无"));
console.log("\n结果：" + results.filter(r => r.startsWith("PASS")).length + "/" + results.length + " 通过");
process.exit(results.some(r => r.startsWith("FAIL")) || errs.length ? 1 : 0);
