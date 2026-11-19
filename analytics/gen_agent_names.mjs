#!/usr/bin/env node
/**
 * gen_agent_names.mjs — 生成 analytics/agent_names.js
 *
 * 三个来源拼起来：
 *   ① data.json            agents[].id ↔ agents[].name（内部代号 anbi/tsubaki/…）
 *   ② index.html 的 AGENT_CN  代号 → 中文名
 *   ③ 站点 data/agents_registry.json  英文名 ↔ id（战斗日志里 attacker 就是英文名）
 *
 * ③ 是唯一不在本仓库里的东西（战斗日志用英文名，游戏资源表里没有英文名字段），
 * 所以缓存一份在 _cache/analytics/agents_registry.json：
 *   curl -sSL -o _cache/analytics/agents_registry.json https://zzz.analytics.moe/data/agents_registry.json
 *
 * 生成物 analytics/agent_names.js 提交进仓库；新角色出来后重跑一次即可。
 * 生成物缺失时前端会降级成「显示日志里的英文名」，不会崩。
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

const data = JSON.parse(fs.readFileSync(path.join(ROOT, "data.json"), "utf8"));
const html = fs.readFileSync(path.join(ROOT, "index.html"), "utf8");

// --- ① id → 内部代号
const codeById = new Map(data.agents.map((a) => [Number(a.id), String(a.name)]));

// --- ② 代号 → 中文名：抠 index.html 里的 AGENT_CN 对象
const m = html.match(/const AGENT_CN\s*=\s*\{([\s\S]*?)\n\};/);
if (!m) throw new Error("index.html 里没找到 AGENT_CN");
const cnByCode = {};
for (const pair of m[1].matchAll(/([A-Za-z_$][\w$]*)\s*:\s*"([^"]*)"/g)) {
  cnByCode[pair[1]] = pair[2];
}

// --- ③ 英文名 → id
const regPath = path.join(ROOT, "_cache", "analytics", "agents_registry.json");
if (!fs.existsSync(regPath)) {
  console.error(`缺 ${path.relative(ROOT, regPath)}，先下载：`);
  console.error("  curl -sSL -o _cache/analytics/agents_registry.json https://zzz.analytics.moe/data/agents_registry.json");
  process.exit(2);
}
const reg = JSON.parse(fs.readFileSync(regPath, "utf8"));

const byEn = {};
const byId = {};
let missing = [];
for (const [en, v] of Object.entries(reg)) {
  const id = Number(v && v.id);
  const code = codeById.get(id);
  if (!code) { missing.push(`${en} (id ${id})`); continue; }
  const cn = cnByCode[code] || "";
  const rec = { id, en, code, cn, element: (v && v.element) || "", role: (v && v.class) || "" };
  byEn[en] = rec;
  byId[String(id)] = rec;
}
if (missing.length) console.warn("跳过（data.json 里没有这个 id）：" + missing.join(", "));

const noCn = Object.entries(byEn).filter(([, v]) => !v.cn).map(([en]) => en);
if (noCn.length) console.warn("缺中文名（会在卡片上显示英文名）：" + noCn.join(", "));

// --- ④ 邦布表（id → 英文名）：用来从战斗日志里认出「这是邦布，不是队员」
const bangbooPath = path.join(HERE, "bangboos.json");
const bangboos = fs.existsSync(bangbooPath) ? JSON.parse(fs.readFileSync(bangbooPath, "utf8")) : {};
if (!Object.keys(bangboos).length) console.warn("缺 analytics/bangboos.json（邦布名），邦布会被当成队员");

const out = `/* 自动生成（analytics/gen_agent_names.mjs）——别手改。
 * 英文名 ↔ 角色 id ↕ 内部代号 ↕ 中文名；外加邦布表
 * 来源：站点 data/agents_registry.json + data.json + index.html 的 AGENT_CN + bangboos.json
 * 共 ${Object.keys(byEn).length} 个角色 / ${Object.keys(bangboos).length} 个邦布
 */
(function (g) {
  var T = {
    byEn: ${JSON.stringify(byEn, null, 2).replace(/\n/g, "\n    ")},
    byId: ${JSON.stringify(byId, null, 2).replace(/\n/g, "\n    ")},
    bangboos: ${JSON.stringify(bangboos, null, 2).replace(/\n/g, "\n    ")}
  };
  T.lookup = function (name) {
    if (!name) return null;
    var s = String(name).trim();
    if (T.byEn[s]) return T.byEn[s];
    var k = Object.keys(T.byEn).find(function (e) { return e.toLowerCase() === s.toLowerCase(); });
    return k ? T.byEn[k] : null;
  };
  T.lookupId = function (id) { return T.byId[String(id)] || null; };
  T.cnOf = function (name) {
    var r = T.lookup(name);
    if (r && r.cn) return r.cn;
    // 邦布没有中文名表，原样显示英文名（比编一个中文名靠谱）
    return String(name || "");
  };
  T.isBangboo = function (name) {
    var s = String(name || "").toLowerCase();
    return Object.keys(T.bangboos).some(function (k) { return String(T.bangboos[k]).toLowerCase() === s; });
  };
  if (typeof module !== "undefined" && module.exports) module.exports = T;
  if (g) g.ZZZAgentNames = T;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
`;

fs.writeFileSync(path.join(HERE, "agent_names.js"), out, "utf8");
console.log(`agent_names.js：${Object.keys(byEn).length} 个角色（缺中文名 ${noCn.length}）`);
