#!/usr/bin/env node
/**
 * make_card.mjs — 命令行出「战绩卡」PNG（离线，不联网、不上传）
 *
 * 流程：
 *   ① Node 里跑 combatlog_core.js（站点原样抽出的 buildCombatDetailModel）
 *   ② 生成一张只带画布的临时 HTML，把 model 塞进去
 *   ③ headless Edge --screenshot 截成 PNG
 *
 * 用法：
 *   node analytics/make_card.mjs --log combat-log.json [--pb endbattle.pb] [--out card.png]
 *   node analytics/make_card.mjs --dir <战斗文件夹>      # 自动找 combat-log.json / *.pb / *loadout*.json
 *   node analytics/make_card.mjs --log a.json --actors "Sigrid,Roxy,Sunna" --bangboo "Ultra Jake"
 *
 *   --top N     D 图条数（默认 10）
 *   --scale S   输出倍率（默认 2）
 *   --no-e      不画 E 图（失衡窗口）
 *   --json      把对账摘要打到 stdout
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const require = createRequire(import.meta.url);
const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

const core = require(path.join(HERE, "combatlog_core.js"));
const names = require(path.join(HERE, "agent_names.js"));
const zhTerms = require(path.join(HERE, "zh_terms.js"));
const card = require(path.join(HERE, "battlecard.js"));
const bangbooTable = names.bangboos;

const argv = process.argv.slice(2);
const arg = (k, dflt) => {
  const i = argv.indexOf(k);
  return i >= 0 && argv[i + 1] && !argv[i + 1].startsWith("--") ? argv[i + 1] : dflt;
};
const has = (k) => argv.includes(k);

// ---------------------------------------------------------------- 找文件

function pickFiles(dirOrFile) {
  const p = path.resolve(dirOrFile);
  if (!fs.statSync(p).isDirectory()) {
    const low = path.basename(p).toLowerCase();
    if (low.endsWith(".pb")) return { pb: p };
    if (low.endsWith(".json") && low.includes("loadout")) return { loadout: p };
    return { log: p };
  }
  const out = {};
  for (const d of fs.readdirSync(p, { withFileTypes: true })) {
    if (!d.isFile()) continue;
    const low = d.name.toLowerCase();
    const full = path.join(p, d.name);
    if (low.endsWith(".pb")) { if (!out.pb) out.pb = full; continue; }
    if (!low.endsWith(".json")) continue;
    if (low.includes("loadout")) { if (!out.loadout) out.loadout = full; continue; }
    if (!out.log) out.log = full;
  }
  return out;
}

// ---------------------------------------------------------------- 装备（可选）
//
// 支持两种输入：
//   ① 站点导出的 *loadout*.json：{ avatars:[{ avatar_id, mindscape, weapon:{id,refine} }] }
//   ② 本工具「导出 JSON」的存档： { agents:[{ name(中文), talents, weapon:{id,...} }] }
// --save 不给 loadout 时，会自动在存档目录找 USD_*.bin 并用 python gear_io 解析（可选）。

const dataJson = (() => {
  try {
    return JSON.parse(fs.readFileSync(path.join(ROOT, "data.json"), "utf8"));
  } catch {
    return { weapons: [], agents: [] };
  }
})();
const weaponNames = (() => {
  try {
    return JSON.parse(fs.readFileSync(path.join(ROOT, "assets", "weapon_names.json"), "utf8"));
  } catch {
    return {};
  }
})();

/** 音擎显示口径（与 index.html 的 weaponNameOf() 一致）：
 *  S 级 → 「专属音擎·角色中文名」；A/B 级 → 真实中文名；认不出 → 音擎 #id */
function weaponLabel(w) {
  const id = Number(w && w.id) || 0;
  if (!id) return "";
  const tpl = (dataJson.weapons || []).find((x) => Number(x.id) === id) || {};
  const raw = String(tpl.name || "");
  const tier = (raw.match(/^Weapon_([SAB])_/i) || [])[1];
  const tierUp = tier ? tier.toUpperCase() : "";
  if (tierUp === "S") {
    let avatarId = Number(tpl.avatarId) || 0;
    if (!avatarId) {
      const last2 = String(id).slice(-2);
      for (let s = 0; s <= 9; s++) {
        const cand = Number(`1${last2}${s}`);
        if (names.lookupId(cand)) { avatarId = cand; break; }
      }
    }
    const rec = avatarId ? names.lookupId(avatarId) : null;
    if (rec && rec.cn) return "专属音擎·" + rec.cn;
    if (rec) return "专属音擎·" + rec.en;
  }
  const zh = weaponNames[String(id)] || weaponNames[id];
  if (zh) return zh;
  if (tierUp) return `${tierUp}级音擎 #${id}`;
  return `音擎 #${id}`;
}

function readLoadout(loadoutPath) {
  if (!loadoutPath || !fs.existsSync(loadoutPath)) return {};
  let j;
  try {
    j = JSON.parse(fs.readFileSync(loadoutPath, "utf8"));
  } catch {
    return {};
  }
  const out = {};

  // ① 站点 loadout.json
  (Array.isArray(j.avatars) ? j.avatars : []).forEach((av) => {
    const rec = names.lookupId(av && av.avatar_id);
    if (!rec) return;
    const w = av.weapon || null;
    out[rec.en] = {
      mindscape: av.mindscape != null ? "M" + av.mindscape : "",
      weapon: w ? weaponLabel(w) : "",
      phase: w && w.refine ? `R${w.refine}` : "",
    };
  });

  // ② 本工具导出的存档 JSON（agents[].name 是中文名）
  //    有 id 就用 id（最靠谱，中文名偶尔带全角标记对不上）；没 id 才按中文名反查
  (Array.isArray(j.agents) ? j.agents : []).forEach((a) => {
    if (!a) return;
    let rec = a.id != null ? names.lookupId(a.id) : null;
    if (!rec && a.name) rec = Object.values(names.byEn).find((r) => r.cn && r.cn === String(a.name).trim()) || null;
    if (!rec) return;
    const w = a.weapon || null;
    out[rec.en] = {
      mindscape: a.talents != null ? "M" + a.talents : a.rank != null ? "M" + a.rank : "",
      weapon: w ? weaponLabel(w) : "",
      phase: w && w.refine ? `R${w.refine}` : "",
    };
  });
  return out;
}

// ---------------------------------------------------------------- 浏览器

const BROWSERS = [
  process.env.EDGE_PATH,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  path.join(process.env.LOCALAPPDATA || "", "Microsoft/Edge/Application/msedge.exe"),
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
].filter(Boolean);

const findBrowser = () => BROWSERS.find((p) => p && fs.existsSync(p)) || null;

// ---------------------------------------------------------------- 组装 model

function buildModel(log, pb, opts) {
  const info = pb && fs.existsSync(pb) ? card.pbInfo(fs.readFileSync(pb), core, names) : { actors: [], bangbooId: null, score: null };

  let team = (opts.actors ? opts.actors.split(",").map((s) => s.trim()).filter(Boolean) : null) || [];
  let bangboo = opts.bangboo || "";
  const inferred = card.inferTeam(log, core, bangbooTable);

  // .pb 里的队伍要先验证「确实出现在这份日志里」——.pb 和 combat-log.json
  // 不是同一场时（用户拖错文件夹 / 只挑了一个 pb），不能拿它当队伍，
  // 否则 buildCombatDetailModel 会把不认识的人整队滤掉，占比全错。
  // 判定：pb 里每个角色都必须在日志里当过我方 attacker。
  if (!team.length && info.actors.length) {
    const namesInLog = new Set([...inferred.team, ...inferred.bangboo].map((n) => String(n).toLowerCase()));
    const hit = info.actors.filter((a) => namesInLog.has(String(a.agent_name).toLowerCase())).length;
    if (hit === info.actors.length) team = info.actors.map((a) => a.agent_name);
    else {
      console.warn(
        `! ${path.basename(pb)} 的队伍（${info.actors.map((a) => a.agent_name).join(" / ")}）` +
          `只有 ${hit}/${info.actors.length} 人出现在这份日志里 —— 不是同一场，改用日志反推的队伍。`,
      );
    }
  }
  if (!team.length) team = inferred.team;
  if (!bangboo) bangboo = inferred.bangboo[0] || "";
  if (!bangboo && info.bangbooId) bangboo = bangbooTable[String(info.bangbooId)] || "";

  const actors = team.slice(0, 3).map((n) => ({ agent_name: n }));
  const runMeta = { actors: actors, bangboo: bangboo ? { name: bangboo } : undefined };
  const model = core.buildCombatDetailModel(log, runMeta);
  return { model, runMeta, bangboo, info };
}

/** 只留画图要用的字段，减小塞进 HTML 的体积 */
function slimModel(model) {
  const keep = (r) => ({
    timeSec: r.timeSec,
    attacker: r.attacker,
    target: r.target,
    damage: r.damage,
    isAnomaly: r.isAnomaly,
    category: r.category,
  });
  return {
    rows: (model.rows || []).map(keep),
    dealt: (model.dealt || []).map(keep),
    agentOrder: model.agentOrder || [],
    totals: model.totals || {},
    skillRows: (model.skillRows || []).map((s) => ({
      agent: s.agent, ability: s.ability, category: s.category, hits: s.hits, damage: s.damage, daze: s.daze,
    })),
    stunWindows: model.stunWindows || [],
    totalDmgSeries: model.totalDmgSeries || [],
    durationSec: model.durationSec,
    totalDamage: model.totalDamage,
    anomalyDamage: model.anomalyDamage,
    enemy: model.enemy ? { fought: model.enemy.fought, state: model.enemy.state } : null,
    meta: {
      gameVersion: (model.meta && model.meta.gameVersion) || "",
      hitCount: (model.meta && model.meta.hitCount) || 0,
    },
  };
}

// ---------------------------------------------------------------- 主流程

/** 只有 .pb：走 pb_card.js 的降级模型出图（C 图 + D 图，无 E） */
function renderFromPbOnly(pbPath, outArg) {
  const P = require(path.join(HERE, "pb_card.js"));
  const fr = core.getFightResult(core.decodeProtobuf(fs.readFileSync(pbPath)));
  if (!fr || !Object.keys(fr).length) {
    console.error("这个 pb 解不出结算数据（不是 endbattle 文件？）：" + pbPath);
    process.exit(3);
  }
  const built = P.buildFromPb(fr, core, names, zhTerms);
  const model = built.model;
  if (!model || !(model.totalDamage > 0)) {
    console.error("pb 里没有可用伤害数据");
    process.exit(3);
  }
  model._source = path.basename(pbPath);

  const out = path.resolve(outArg || path.join(ROOT, "cards", path.basename(pbPath).replace(/\.pb$/i, "") + ".png"));
  const drawOpts = {
    topN: 10,
    showE: false,          // pb 没有逐条命中时间
    zh: !has("--en"),
    zhOverride: true,
    score: built.score,
    nameOf: null,          // 在页面里挂（见下）
  };
  const lay = card.measure(model, drawOpts);
  const scale = Math.max(1, Number(arg("--scale", 2)) || 2);

  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "zzzpbcard-"));
  const htmlPath = path.join(tmp, "card.html");
  const toUrl = (p) => "file:///" + p.replace(/\\/g, "/");
  fs.writeFileSync(htmlPath, `<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;padding:0;background:#0c0d10}canvas{display:block}
</style></head><body><canvas id="card"></canvas>
<script src="${toUrl(path.join(HERE, "agent_names.js"))}"></script>
<script src="${toUrl(path.join(HERE, "zh_terms.js"))}"></script>
<script src="${toUrl(path.join(HERE, "battlecard.js"))}"></script>
<script>
window.__model = ${JSON.stringify(model).replace(/</g, "\\u003c")};
window.__opts = ${JSON.stringify(drawOpts).replace(/</g, "\\u003c")};
(function(){
  window.__opts.nameOf = window.ZZZAgentNames.cnOf;
  var lay = window.ZZZBattleCard.measure(window.__model, window.__opts), S = ${scale};
  var cv = document.getElementById("card");
  cv.width = Math.round(lay.width*S); cv.height = Math.round(lay.height*S);
  cv.style.width = lay.width+"px"; cv.style.height = lay.height+"px";
  var ctx = cv.getContext("2d"); ctx.setTransform(S,0,0,S,0,0);
  window.ZZZBattleCard.draw(ctx, window.__model, window.__opts);
})();
</script></body></html>`, "utf8");

  fs.mkdirSync(path.dirname(out), { recursive: true });
  const browser = findBrowser();
  if (!browser) { console.error("找不到 Edge/Chrome"); process.exit(4); }
  const args = ["--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
    "--no-default-browser-check", "--user-data-dir=" + path.join(tmp, "profile"),
    "--force-device-scale-factor=" + scale,
    "--window-size=" + Math.round(lay.width) + "," + Math.round(lay.height),
    "--virtual-time-budget=10000", "--screenshot=" + out, toUrl(htmlPath)];
  try { execFileSync(browser, args, { stdio: ["ignore", "ignore", "pipe"], timeout: 120000 }); }
  catch (e) { if (!fs.existsSync(out)) { console.error("截图失败"); process.exit(5); } }
  fs.rmSync(tmp, { recursive: true, force: true });

  const sum = (model.skillRows || []).reduce((s, r) => s + (Number(r.damage) || 0), 0);
  const dOk = Math.abs(sum - model.totalDamage) < 1e-6;
  const cOk = model.agentOrder.every((a) => {
    const t = model.totals[a] || {};
    return !t.damage || Math.abs((t.direct || 0) + (t.anomaly || 0) - t.damage) < Math.max(1, t.damage * 1e-4);
  });
  console.log(`png        : ${out} (${(fs.statSync(out).size / 1024).toFixed(0)} KB, ${Math.round(lay.width)}x${Math.round(lay.height)} @${scale}x)`);
  console.log(`来源       : ${path.basename(pbPath)}（只有 pb · 简化版，无 E 图时间轴）`);
  console.log(`agentOrder : ${model.agentOrder.join(" / ")}`);
  console.log(`totalDamage: ${model.totalDamage}   score: ${built.score == null ? "-" : built.score}`);
  console.log(`[${cOk ? "OK" : "FAIL"}] C 图各段之和 == 该角色总伤害`);
  console.log(`[${dOk ? "OK" : "FAIL"}] D 图 skillRows 求和 == totalDamage（${sum} vs ${model.totalDamage}）`);
  if (!cOk || !dOk) process.exit(6);
}

function main() {
  const dirArg = arg("--dir", null);
  let files;
  if (dirArg) files = pickFiles(dirArg);
  else {
    const logArg = arg("--log", null);
    const pbArg2 = arg("--pb", null);
    if (!logArg && !pbArg2) {
      console.error("用法：node analytics/make_card.mjs --log combat-log.json [--pb endbattle.pb] [--out card.png]");
      console.error("      node analytics/make_card.mjs --pb endbattle.pb        # 只有结算 pb（简化版，无 E 图）");
      console.error("      node analytics/make_card.mjs --dir <战斗文件夹>");
      process.exit(2);
    }
    files = {};
    if (logArg) files.log = path.resolve(logArg);
    if (pbArg2) files.pb = path.resolve(pbArg2);
    const lo = arg("--loadout", null);
    if (lo) files.loadout = path.resolve(lo);
  }

  // 只有 .pb 也能出卡（简化版：C 图 + D 图；没有逐条命中时间，画不了 E）
  if ((!files.log || !fs.existsSync(files.log)) && files.pb && fs.existsSync(files.pb)) {
    return renderFromPbOnly(files.pb, arg("--out", null));
  }
  if (!files.log || !fs.existsSync(files.log)) {
    console.error("找不到 combat-log.json：" + (files.log || "(未指定)"));
    console.error("（也可以只给 --pb endbattle.pb —— 那样出简化版，没有失衡时间轴）");
    process.exit(2);
  }

  const log = JSON.parse(fs.readFileSync(files.log, "utf8"));
  if (!core.isCombatLogObject(log)) {
    console.error("这个 JSON 不是战斗日志（顶层应有 hits 且 format 以 combat-log 开头 / 有 fields）。");
    process.exit(3);
  }

  const opts = { actors: arg("--actors", ""), bangboo: arg("--bangboo", "") };
  const built = buildModel(log, files.pb, opts);
  const model = built.model;
  if (!model) {
    console.error("buildCombatDetailModel 返回 null —— 日志里没有可用的 hits 行。");
    process.exit(3);
  }

  const topN = Number(arg("--top", 10)) || 10;
  const showE = !has("--no-e");
  const drawOpts = {
    topN: topN,
    showE: showE,
    zh: !has("--en"),          // 默认中文；--en 出英文版
    bangbooName: built.bangboo,
    score: built.info.score,
    equipment: readLoadout(files.loadout),
    stamp: new Date().toISOString().slice(0, 19).replace("T", " "),
  };

  const lay = card.measure(model, drawOpts);
  const out = path.resolve(arg("--out", path.join(ROOT, "cards", path.basename(files.log).replace(/\.json$/i, "") + ".png")));
  fs.mkdirSync(path.dirname(out), { recursive: true });
  const scale = Math.max(1, Number(arg("--scale", 2)) || 2);

  // 临时 HTML
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "zzzcard-"));
  const htmlPath = path.join(tmp, "card.html");
  const toUrl = (p) => "file:///" + p.replace(/\\/g, "/");
  const payload = { model: slimModel(model), opts: drawOpts };
  const html = `<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;padding:0;background:#0c0d10}canvas{display:block}
</style></head><body><canvas id="card"></canvas>
<script src="${toUrl(path.join(HERE, "agent_names.js"))}"></script>
<script src="${toUrl(path.join(HERE, "zh_terms.js"))}"></script>
<script src="${toUrl(path.join(HERE, "battlecard.js"))}"></script>
<script>
window.__payload = ${JSON.stringify(payload).replace(/</g, "\\u003c")};
(function(){
  var p = window.__payload, card = window.ZZZBattleCard;
  // 函数没法走 JSON，进页面后再挂上（中文名显示用）
  p.opts.nameOf = window.ZZZAgentNames.cnOf;
  var lay = card.measure(p.model, p.opts), S = ${scale};
  var cv = document.getElementById("card");
  cv.width = Math.round(lay.width*S); cv.height = Math.round(lay.height*S);
  cv.style.width = lay.width+"px"; cv.style.height = lay.height+"px";
  var ctx = cv.getContext("2d");
  ctx.setTransform(S,0,0,S,0,0);
  card.draw(ctx, p.model, p.opts);
})();
</script></body></html>`;
  fs.writeFileSync(htmlPath, html, "utf8");

  const browser = findBrowser();
  if (!browser) {
    console.error("找不到 Edge/Chrome（可用 EDGE_PATH 环境变量指定）");
    process.exit(4);
  }

  const W = Math.round(lay.width);
  const H = Math.round(lay.height);
  const args = [
    "--headless=new",
    "--disable-gpu",
    "--hide-scrollbars",
    "--no-first-run",
    "--no-default-browser-check",
    "--user-data-dir=" + path.join(tmp, "profile"),
    "--force-device-scale-factor=" + scale,
    "--window-size=" + W + "," + H,
    "--virtual-time-budget=10000",
    "--screenshot=" + out,
    toUrl(htmlPath),
  ];
  try {
    execFileSync(browser, args, { stdio: ["ignore", "ignore", "pipe"], timeout: 120000 });
  } catch (e) {
    if (!fs.existsSync(out)) {
      console.error("截图失败：" + (e.stderr ? String(e.stderr).slice(0, 800) : e.message));
      process.exit(5);
    }
  }
  if (!fs.existsSync(out)) {
    console.error("截图没生成：" + out);
    process.exit(5);
  }
  fs.rmSync(tmp, { recursive: true, force: true });

  // ---------------- 对账（验收 1~3）----------------
  const agents = card.deriveByAgent(model).filter((a) => !card.enemyNames(model)[a.name]);
  const total = model.totalDamage;
  const cDetail = agents.map((a) => {
    const t = (model.totals[a.name] || {}).damage || 0;
    const diff = Math.abs(a.direct + a.anomaly - t);
    return { agent: a.name, totals: t, direct: a.direct, anomaly: a.anomaly, diffPct: t > 0 ? (diff / t) * 100 : 0 };
  });
  const cOk = cDetail.every((d) => d.diffPct < 0.01);
  const srcSum = (model.skillRows || []).reduce((s, r) => s + (Number(r.damage) || 0), 0);

  const summary = {
    log: files.log,
    pb: files.pb || null,
    png: out,
    pngBytes: fs.statSync(out).size,
    canvas: { width: W, height: H, scale },
    rows: (model.rows || []).length,
    totalDamage: total,
    durationSec: model.durationSec,
    agentOrder: model.agentOrder,
    bangboo: built.bangboo || null,
    score: built.info.score,
    skillRows: (model.skillRows || []).length,
    stunWindows: (model.stunWindows || []).length,
    check: {
      cPathSumsOk: cOk,
      cDetail,
      dSkillRowsSum: srcSum,
      dOk: Math.abs(srcSum - total) < 1e-6,
    },
  };

  if (has("--json")) console.log(JSON.stringify(summary, null, 2));
  else {
    console.log(`png        : ${out} (${(summary.pngBytes / 1024).toFixed(0)} KB, ${W}x${H} @${scale}x)`);
    console.log(`rows       : ${summary.rows}   skillRows: ${summary.skillRows}   stunWindows: ${summary.stunWindows}`);
    console.log(`totalDamage: ${summary.totalDamage}   durationSec: ${summary.durationSec}`);
    console.log(`agentOrder : ${summary.agentOrder.join(" / ")}`);
    console.log(`bangboo    : ${summary.bangboo || "-"}   score: ${summary.score == null ? "-" : summary.score}`);
    console.log(`[${cOk ? "OK" : "FAIL"}] C 图各段之和 == 该角色 totals.damage（误差 <0.01%）`);
    console.log(`[${summary.check.dOk ? "OK" : "FAIL"}] D 图 skillRows 求和 == model.totalDamage（${srcSum} vs ${total}）`);
  }

  if (!cOk || !summary.check.dOk) process.exit(6);
}

main();
