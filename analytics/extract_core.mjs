#!/usr/bin/env node
/**
 * extract_core.mjs — 从 zzz.analytics.moe 的 bundle 里抽取「战斗日志解析」那段逻辑。
 *
 * 站点没有单独的解析脚本，全部内联在 bundle.<hash>.js 里（约 1.28MB，压缩混淆）。
 * 但它把关键函数挂到了 window 上、pb 那组还带 module.exports，所以可以按
 * 「函数名 + 花括号配平」原样切出来，在 Node / 浏览器里直接跑。
 *
 * ★ 红线：**函数体一个字符都不改**。改了就和站点口径不一致。
 *   本脚本只做三件事：定位 → 按配平切出整条声明 → 补分号。
 *
 * 用法：
 *   node analytics/extract_core.mjs --bundle _cache/analytics/bundle.1ec624ea2c.js \
 *        --out analytics/combatlog_core.js
 *   node analytics/extract_core.mjs --check    # 只校验现有产物和 bundle 是否一致
 */
import fs from "node:fs";
import path from "node:path";
import { createHash } from "node:crypto";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

/** 必须抽的函数（缺一不可，实测） */
const FUNCS = [
  "isCombatLogTable",
  "expandCombatLogTable",
  "combatLogModelRows",
  "isCombatLogObject",
  "resolveAnomalyAbility",
  "combatLogCategory",
  "findDocumentedEnemy",
  "normalizedEnemyName",
  "backfillCombatHitFactors",
  "buildCombatDetailModel",
  "canonicalizeAgentName",
];

/** 必须抽的常量 */
const CONSTS = [
  "COMBAT_LOG_SKILL_CATEGORY",
  "COMBAT_LOG_ANOMALY_ELEMENT",
  "COMBAT_LOG_ANOMALY_NAMES",
  "DOCUMENTED_ENEMIES",
  "COMBAT_LOG_MODEL_COLUMNS",
  "AGENT_NAME_ALIASES",
];

/** 外部 stub（buildCombatDetailModel 里只读不写） */
const STUBS = ["APP_STATE", "expandedCombatLogModelTables"];

// ---------------------------------------------------------------- 扫描器
//
// 压缩代码里同时有字符串、模板串、正则、注释，简单的 indexOf('}') 会切歪。
// 下面是一个够用的词法扫描：遇到引号 / 反引号（含 ${} 嵌套）/ 注释 / 正则 就整段跳过。

const REGEX_PREV = new Set("(,=:[!&|?{};+-*%~^<>".split(""));
const REGEX_KEYWORDS = ["return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else", "yield", "await"];

function skipString(src, i) {
  const q = src[i];
  i++;
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") { i += 2; continue; }
    if (c === q) return i + 1;
    i++;
  }
  throw new Error("unterminated string at " + i);
}

function skipTemplate(src, i) {
  i++; // `
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") { i += 2; continue; }
    if (c === "`") return i + 1;
    if (c === "$" && src[i + 1] === "{") {
      i = skipBalanced(src, i + 1, "{", "}");
      continue;
    }
    i++;
  }
  throw new Error("unterminated template at " + i);
}

function skipLineComment(src, i) {
  while (i < src.length && src[i] !== "\n") i++;
  return i;
}

function skipBlockComment(src, i) {
  const end = src.indexOf("*/", i + 2);
  if (end < 0) throw new Error("unterminated comment at " + i);
  return end + 2;
}

function skipRegex(src, i) {
  i++; // /
  let inClass = false;
  while (i < src.length) {
    const c = src[i];
    if (c === "\\") { i += 2; continue; }
    if (c === "[") inClass = true;
    else if (c === "]") inClass = false;
    else if (c === "/" && !inClass) {
      i++;
      while (i < src.length && /[a-z]/i.test(src[i])) i++; // flags
      return i;
    } else if (c === "\n") {
      throw new Error("newline in regex at " + i);
    }
    i++;
  }
  throw new Error("unterminated regex at " + i);
}

function prevSignificant(src, i) {
  let j = i - 1;
  while (j >= 0 && /\s/.test(src[j])) j--;
  return j;
}

function looksLikeRegex(src, i) {
  const j = prevSignificant(src, i);
  if (j < 0) return true;
  const ch = src[j];
  if (REGEX_PREV.has(ch)) return true;
  if (/[A-Za-z0-9_$]/.test(ch)) {
    // 可能是 return / typeof 之类关键字后面跟正则
    let k = j;
    while (k >= 0 && /[A-Za-z0-9_$]/.test(src[k])) k--;
    const word = src.slice(k + 1, j + 1);
    return REGEX_KEYWORDS.includes(word);
  }
  return false;
}

/** 从 src[i] === open 开始，返回配对闭合符之后的下标 */
function skipBalanced(src, i, open, close) {
  let depth = 0;
  while (i < src.length) {
    const c = src[i];
    if (c === '"' || c === "'") { i = skipString(src, i); continue; }
    if (c === "`") { i = skipTemplate(src, i); continue; }
    if (c === "/" && src[i + 1] === "/") { i = skipLineComment(src, i); continue; }
    if (c === "/" && src[i + 1] === "*") { i = skipBlockComment(src, i); continue; }
    if (c === "/" && looksLikeRegex(src, i)) { i = skipRegex(src, i); continue; }
    if (c === open) { depth++; i++; continue; }
    if (c === close) {
      depth--;
      i++;
      if (depth === 0) return i;
      continue;
    }
    if (c === "{" && open !== "{") { i = skipBalanced(src, i, "{", "}"); continue; }
    i++;
  }
  throw new Error(`unbalanced ${open}${close}`);
}

// ---------------------------------------------------------------- 抽取

/** 切一条 `function name(...){...}` / `const name=...;` 声明 */
function sliceDecl(src, name, kind) {
  const needle = kind === "function" ? `function ${name}(` : `const ${name}=`;
  const at = src.indexOf(needle);
  if (at < 0) return null;
  let end;
  if (kind === "function") {
    let i = at + needle.length - 1; // 指向 (
    i = skipBalanced(src, i, "(", ")");
    while (i < src.length && /\s/.test(src[i])) i++;
    if (src[i] !== "{") throw new Error(`${name}: 参数表之后不是 { (index ${i})`);
    end = skipBalanced(src, i, "{", "}");
  } else {
    // const NAME= 之后一直读到配平的 ; （跳过对象/数组/括号里的分号）
    let i = at + needle.length;
    let depth = 0;
    while (i < src.length) {
      const c = src[i];
      if (c === '"' || c === "'") { i = skipString(src, i); continue; }
      if (c === "`") { i = skipTemplate(src, i); continue; }
      if (c === "/" && src[i + 1] === "/") { i = skipLineComment(src, i); continue; }
      if (c === "/" && src[i + 1] === "*") { i = skipBlockComment(src, i); continue; }
      if (c === "/" && looksLikeRegex(src, i)) { i = skipRegex(src, i); continue; }
      if (c === "(" || c === "[" || c === "{") depth++;
      else if (c === ")" || c === "]" || c === "}") depth--;
      else if (c === ";" && depth === 0) { end = i; break; }
      i++;
    }
    if (end == null) throw new Error(`${name}: 找不到声明结尾`);
  }
  return src.slice(at, end);
}

/** 这条声明里覆盖了哪些「我们要的名字」——压缩代码里 `const A=...,B=...` 一条会带好几个 */
function covers(decl, names) {
  const out = [];
  for (const n of names) {
    const esc = n.replace(/\$/g, "\\$");
    const re = new RegExp(`(?:^|[,;{]|\\bconst\\s+|\\bfunction\\s+)${esc}\\s*[=(]`);
    if (re.test(decl)) out.push(n);
  }
  return out;
}

function findBundle(root) {
  const cacheDir = path.join(root, "_cache", "analytics");
  if (!fs.existsSync(cacheDir)) return null;
  const files = fs
    .readdirSync(cacheDir)
    .filter((f) => /^bundle\..*\.js$/.test(f))
    .map((f) => ({ f, m: fs.statSync(path.join(cacheDir, f)).mtimeMs }))
    .sort((a, b) => b.m - a.m);
  return files.length ? path.join(cacheDir, files[0].f) : null;
}

function build(root, bundlePath) {
  const src = fs.readFileSync(bundlePath, "utf8");
  const chunks = [];
  const taken = new Set();
  const report = { funcs: [], consts: [], skipped: [], stubs: [] };

  const allWanted = [...CONSTS, ...FUNCS, ...STUBS];
  const push = (decl, name, kind) => {
    const cov = covers(decl, allWanted);
    if (!cov.length) return false;
    if (cov.some((n) => taken.has(n))) return false; // 同一条声明已经被整条搬过了
    cov.forEach((n) => taken.add(n));
    chunks.push({ name, kind, decl, covers: cov });
    return true;
  };

  // pb 解码那组：直接切到 `const LEAF_SCORE_PER_DAMAGE` 之前（本身自带 module.exports）
  const pbStart = src.indexOf("function decodeProtobuf(");
  const pbEnd = src.indexOf("const LEAF_SCORE_PER_DAMAGE");
  let pbSlice = "";
  if (pbStart >= 0 && pbEnd > pbStart) {
    pbSlice = src.slice(pbStart, pbEnd).trimEnd();
    if (!pbSlice.endsWith(";")) pbSlice += ";";
    report.pb = true;
    // 这组的名字也要进 exports（它们不在 chunks 里，taken 得手工标上）
    ["decodeProtobuf", "decodePbWireFormat", "getFightResult", "unwrapPbValue", "pbField"].forEach((n) =>
      taken.add(n),
    );
  } else {
    report.pb = false;
  }

  // 常量 & 函数：按 bundle 里的原始出现顺序拼回去（保证声明顺序和站点一致）
  const items = [];
  for (const name of CONSTS) {
    const decl = sliceDecl(src, name, "const");
    if (decl == null) {
      report.skipped.push(`const ${name}（bundle 里找不到）`);
      continue;
    }
    items.push({ name, kind: "const", decl, at: src.indexOf(decl) });
  }
  for (const name of FUNCS) {
    const decl = sliceDecl(src, name, "function");
    if (decl == null) {
      report.skipped.push(`function ${name}（bundle 里找不到）`);
      continue;
    }
    items.push({ name, kind: "function", decl, at: src.indexOf(decl) });
  }
  items.sort((a, b) => a.at - b.at);

  for (const it of items) {
    if (it.kind === "const") {
      it.decl = it.decl.replace(/,$/, ""); // 连写声明的尾逗号 → 分号
      if (!it.decl.endsWith(";")) it.decl += ";";
    }
    const ok = push(it.decl, it.name, it.kind);
    if (!ok) report.skipped.push(`${it.kind} ${it.name}（声明名已被前面的整条声明带走）`);
    else {
      const cov = chunks[chunks.length - 1].covers;
      (it.kind === "const" ? report.consts : report.funcs).push(...cov);
    }
  }

  // 只有真的没被别的声明带走，才需要 stub
  const stubs = STUBS.filter((n) => !taken.has(n));
  stubs.forEach((n) => taken.add(n));
  report.stubs = stubs;

  const stubCode = stubs
    .map((n) => (n === "APP_STATE" ? "const APP_STATE = {};" : `const ${n} = new WeakMap();`))
    .join("\n");

  const body = chunks.map((c) => c.decl).join("\n\n");
  const exportsList = [...new Set([...report.consts, ...report.funcs, "decodeProtobuf", "getFightResult", "unwrapPbValue", "pbField"])]
    .filter((n) => taken.has(n))
    .sort();

  const out = `/* =============================================================================
 * combatlog_core.js — 战斗日志解析核心（从 zzz.analytics.moe 原样抽出的函数）
 *
 * ★ 自动生成，**不要手改**：函数体必须和站点 bundle 逐字一致，改了就和站点口径
 *   不一致，失去「用网站的脚本」这个意义。重新生成：
 *       node analytics/extract_core.mjs
 *   来源 bundle SHA1：${sha1(src)}
 *   生成时间：${new Date().toISOString()}
 *
 * 抽取内容（${report.funcs.length} 个函数 / ${report.consts.length} 个常量 / ${stubs.length} 个 stub）：
 *   函数：${report.funcs.join(", ")}
 *   常量：${report.consts.join(", ")}
 *   stub：${stubs.join(", ") || "（无）"}
 *
 * 站点没有把「一次性加工」的逻辑暴露出来，所以下面这些函数都是原样搬过来的：
 *   - buildCombatDetailModel(combatLog, runMeta)  ← 主入口，返回 rows/totals/skillRows/...
 *   - decodeProtobuf / getFightResult / unwrapPbValue / pbField  ← .pb 落盘那组
 *
 * 用法（浏览器，动态 import 之后从 globalThis 拿）：
 *   const core = globalThis.ZZZCombatLog;
 *   const model = core.buildCombatDetailModel(combatLog, { actors:[{agent_name:"Anby"}], bangboo:{name:"Plugboo"} });
 * 用法（Node）：
 *   const core = require("./analytics/combatlog_core.js");
 * ========================================================================== */
(function (global) {
${stubCode ? stubCode + "\n" : ""}
/* ---- pb 解码（bundle 原文，自带 module.exports 守卫）---- */
${pbSlice}

/* ---- 以下按 bundle 原始顺序原样抽出，未改动任何函数体 ---- */
${body}

var ZZZCombatLogApi = {
${exportsList.map((n) => `  ${n}: ${n}`).join(",\n")}
};

if (typeof module !== "undefined" && module.exports) module.exports = ZZZCombatLogApi;
if (global) global.ZZZCombatLog = ZZZCombatLogApi;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
`;

  return { out, report, chunks, pbSlice };
}

function sha1(s) {
  return createHash("sha1").update(s).digest("hex");
}

// ---------------------------------------------------------------- main

const args = process.argv.slice(2);
const argOf = (k, dflt) => {
  const i = args.indexOf(k);
  return i >= 0 && args[i + 1] ? args[i + 1] : dflt;
};

const bundleArg = argOf("--bundle", null);
const outArg = argOf("--out", path.join(HERE, "combatlog_core.js"));
const bundlePath = bundleArg ? path.resolve(bundleArg) : findBundle(ROOT);

if (!bundlePath || !fs.existsSync(bundlePath)) {
  console.error("找不到 bundle：先把它放到 _cache/analytics/bundle.<hash>.js，或用 --bundle 指定");
  process.exit(2);
}

const { out, report } = build(ROOT, bundlePath);

if (args.includes("--check")) {
  const old = fs.existsSync(outArg) ? fs.readFileSync(outArg, "utf8") : "";
  const same = old.includes(`来源 bundle SHA1：${sha1(fs.readFileSync(bundlePath, "utf8"))}`);
  console.log(same ? "OK：产物与当前 bundle 一致" : "MISMATCH：产物不是用这个 bundle 生成的，需要重新抽取");
  process.exit(same ? 0 : 1);
}

if (args.includes("--verify")) {
  // 严格校验：每一条声明（去掉我们补的分号）都必须能在 bundle 里**原样**找到，
  // 也就是说它是 bundle 的连续子串 —— 任何字符被改动都会失败。
  const src = fs.readFileSync(bundlePath, "utf8");
  const { chunks, pbSlice } = build(ROOT, bundlePath);
  let bad = 0;
  for (const c of chunks) {
    const probe = c.decl.endsWith(";") ? c.decl.slice(0, -1) : c.decl;
    if (!src.includes(probe)) {
      console.log(`FAIL  ${c.kind} ${c.name}：在 bundle 里找不到逐字一致的片段`);
      bad++;
    }
  }
  if (pbSlice && !src.includes(pbSlice.replace(/;$/, ""))) {
    console.log("FAIL  pb 解码组：逐字对不上");
    bad++;
  }
  const old = fs.existsSync(outArg) ? fs.readFileSync(outArg, "utf8") : "";
  for (const c of chunks) {
    if (!old.includes(c.decl)) {
      console.log(`FAIL  ${c.kind} ${c.name}：产物 ${path.relative(ROOT, outArg)} 里没有这条声明`);
      bad++;
    }
  }
  const want = `${CONSTS.length} 常量 + ${FUNCS.length} 函数 + pb 组`;
  console.log(bad ? `\n${bad} 条不合格` : `OK：${chunks.length} 条声明逐字来自 bundle，且都写进了产物（应有 ${want}）`);
  process.exit(bad ? 1 : 0);
}

fs.writeFileSync(outArg, out, "utf8");
const kb = (Buffer.byteLength(out) / 1024).toFixed(1);
console.log(`bundle : ${path.relative(ROOT, bundlePath)}`);
console.log(`输出   : ${path.relative(ROOT, outArg)}  (${kb} KB)`);
console.log(`函数   : ${report.funcs.length} 个 → ${report.funcs.join(", ")}`);
console.log(`常量   : ${report.consts.length} 个 → ${report.consts.join(", ")}`);
console.log(`stub   : ${report.stubs.join(", ") || "（无）"}`);
if (report.skipped.length) {
  console.log(`跳过   : ${report.skipped.join("; ")}`);
}
