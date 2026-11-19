#!/usr/bin/env node
/**
 * gen_zh_terms.mjs — 生成 analytics/zh_terms.js（中文技能名 / 异常名 / 术语）
 *
 * 数据源：站点的 /data/i18n/terms.zh-Hans.json（约 380KB JSON，结构）：
 *   { meta, entities:{英文→中文}, names:{英文→中文}, skills:{技能id→中文}, text:{英文→中文}, auto:[...] }
 *
 * 我们只要三样（够画卡用，顺便裁掉 80% 体积）：
 *   skills  技能 id → 中文名（D 图用，如 1381015 → 「终结技：虚空突袭」）
 *   names   英文名 → 中文名（角色/邦布，补 agent_names.js 没覆盖的）
 *   terms   英文术语 → 中文（异常名 Burn→灼烧、分类 Ultimate→终结技 等）
 *
 * 用法：
 *   curl -sSL -o _cache/analytics/terms.zh-Hans.json \
 *        https://zzz.analytics.moe/data/i18n/terms.zh-Hans.json
 *   node analytics/gen_zh_terms.mjs
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

const SRC = [
  path.join(ROOT, "_cache", "analytics", "terms.zh-Hans.json"),
  path.join(ROOT, "_cache", "analytics", "terms_zh.json"),
].find((p) => fs.existsSync(p));

if (!SRC) {
  console.error("缺中文词条表，先下载：");
  console.error("  curl -sSL -o _cache/analytics/terms.zh-Hans.json https://zzz.analytics.moe/data/i18n/terms.zh-Hans.json");
  process.exit(2);
}

const raw = JSON.parse(fs.readFileSync(SRC, "utf8"));
const skills = raw.skills && typeof raw.skills === "object" ? raw.skills : {};
const names = raw.names && typeof raw.names === "object" ? raw.names : {};
const text = raw.text && typeof raw.text === "object" ? raw.text : {};
const entities = raw.entities && typeof raw.entities === "object" ? raw.entities : {};

// 画卡真正会用到的英文术语：伤害分类（combatLogCategory 产出的那批）+ 异常名 + 面板词
const WANTED_TERMS = [
  // 分类（D 图分类列 / C 图说明）
  "Basic Attack", "Dash Attack", "Dodge Counter", "Special Attack", "EX Special",
  "EX Special Attack", "Ultimate", "Chain Attack", "Assist", "Assist Follow-Up",
  "Quick Assist", "Defensive Assist", "Defensive Assist Follow-Up", "Bangboo",
  "Anomaly", "Other", "MaimWound", "Summon / Pet", "Stage Damage",
  // 异常 / 属性
  "Burn", "Shock", "Corruption", "Shatter", "Assault", "Windswept", "Vortex",
  "Disorder", "Abloom", "Physical", "Fire", "Ice", "Electric", "Ether", "Wind",
  // 卡面用词
  "DMG", "Daze", "Anomaly Buildup", "Stun", "CRIT Rate", "CRIT DMG", "ATK", "DEF", "HP",
  "PEN Ratio", "Impact", "Energy Regen", "Anomaly Mastery", "Anomaly Proficiency",
  "Damage Distribution", "Damage by Skill Category", "Source DPS Ranking",
  "Damage In and Out of Stun", "Cumulative damage", "Cumulative Daze",
  "Time up", "Score", "Total Damage", "DPS", "Duration",
];

const terms = {};
for (const k of WANTED_TERMS) {
  const v = text[k] || entities[k] || names[k];
  if (v) terms[k] = v;
}

// ★ text 才是「整串技能名」的真源（技能 id 表只覆盖到 1381010 左右，新角色的
//   技能 id 常常不在里面；而 text 有 4000+ 条 "Ultimate: Voidstrike" → 中文）。
//   只挑「像技能/术语」的键，把面板长文案（套装效果那种几百字的）滤掉。
const SKILLISH = /^(Basic Attack|Dash Attack|Dodge Counter|Special Attack|EX Special Attack|Ultimate|Chain Attack|Quick Assist|Defensive Assist|Assist|Assist Follow-Up|Aftershock|Pet Summon|Summon|Chain Attack|Anomaly|Burn|Shock|Corruption|Shatter|Assault|Windswept|Vortex|Disorder|Abloom)\b|^[A-Z][\w' \-]{1,40}$/;
const shots = {};
for (const [en, zh] of Object.entries(text)) {
  if (typeof zh !== "string" || !zh) continue;
  if (zh.length > 40) continue;          // 长文案不是技能名
  if (!SKILLISH.test(en)) continue;
  shots[en] = zh;
}

// ★ sub_skills.json 是「action_id → 英文技能名 + 分类」的表（站点的
//   Damage Event Parse 就靠它把 action_id 变成可读名字）。
//   endbattle.pb 里只有 action_id，所以这张表是 pb 出卡的必需品。
//   我们不复制它的英文名（已经能从 text/skills 翻成中文），只留
//   id → 英文名 + 分类，用于：① 查中文 ② 兜住没中文的（显示英文而不是 id）
const SUB = path.join(ROOT, "_cache", "analytics", "sub_skills.json");
const subSkills = fs.existsSync(SUB) ? JSON.parse(fs.readFileSync(SUB, "utf8")) : {};
if (!Object.keys(subSkills).length) {
  console.warn("缺 _cache/analytics/sub_skills.json —— pb 出卡时技能名会显示成「技能 <id>」");
}
// action_id → 英文名（查中文用）。**只留名字**，分类从名字前缀现推（catOfName），
// 这样体积从 90KB 降到 ~60KB，而且不存在「sub 的 category 和 move_name 对不上」的坑
// （实测 sub 的 category 字段确实有错位，比如 1041008 被标成 Basic Attack）。
const sub = {};
for (const [id, v] of Object.entries(subSkills)) {
  const name = String((v && v.move_name) || "").trim();
  if (!name) continue;
  sub[id] = name;
}

// 技能名前缀（"Ultimate: Voidstrike" 这种 ability 串的首段）也要能翻
const PREFIX = [
  "Basic Attack", "Dash Attack", "Dodge Counter", "Special Attack", "EX Special Attack",
  "Ultimate", "Chain Attack", "Quick Assist", "Defensive Assist", "Assist Follow-Up",
  "Assist", "Aftershock", "Chain Attack", "Pet Summon", "Summon",
];

const out = `/* 自动生成（analytics/gen_zh_terms.mjs）——别手改。
 * 中文技能名 / 异常名 / 术语（来自站点 /data/i18n/terms.zh-Hans.json）
 * 技能 ${Object.keys(skills).length} 条 · 整串技能名 ${Object.keys(shots).length} 条 · 名字 ${Object.keys(names).length} 条 · 术语 ${Object.keys(terms).length} 条
 */
(function (g) {
  var T = {
    skills: ${JSON.stringify(skills)},\n    sub: ${JSON.stringify(sub)},
    shots: ${JSON.stringify(shots)},
    names: ${JSON.stringify(names)},
    terms: ${JSON.stringify(terms)},
    prefixes: ${JSON.stringify(PREFIX)}
  };

  /**
   * 技能 id（数字或字符串）→ 中文技能名；查不到返回空串。
   *
   * ★ 顺序很重要：**先 sub_skills 再 skills**。
   *   实测 terms.skills 那张表（id→中文）和游戏里的 action_id 有错位
   *   （1041008 实际是终结技，skills 表却写「终结技：轰鸣烈焰」而 sub 说是普攻… 两张表
   *   在部分 id 上互相矛盾）；而 sub_skills 的英文名有 36/46 能和真实 combat-log 的
   *   ability 逐字对上，是**站点自己画 Damage Event Parse 用的那张表**。
   *   所以以 sub 为准 → 拿它的英文名去 shots（官方技能全名表）翻中文。
   */
  T.skill = function (id) {
    if (id == null) return "";
    var k = String(id);
    var subName = T.sub[k];
    if (subName && T.shots[subName]) return T.shots[subName];
    if (subName) return subName;
    if (T.skills[k]) return T.skills[k];
    return "";
  };

  /** 技能 id → 英文名（没中文时兜底，绝不显示裸 id） */
  T.skillEn = function (id) {
    var s = id == null ? "" : (T.sub[String(id)] || "");
    return s;
  };

  /** 技能 id → 站点自己的分类（"Ultimate" / "EX Special" …） */
  T.skillCat = function (id) {
    return "";  // 分类由 skillInfo 从名字前缀推，sub 的 category 字段实测有错位
  };

  /**
   * 技能 id → { zh, en, cat, catEn }（pb 出卡的唯一入口）
   *
   * ⚠ 为什么以 skills 表为准而不是 sub_skills：实测 sub_skills 的 action_id
   *   有错位（1041008 实际是「终结技：轰鸣烈焰」，sub 里却标成 Basic Attack）。
   *   skills（terms 里的 id→中文名）和游戏内一致：1041008 / 1041017 都指向终结技。
   *   所以：skills 优先；没有才回退 sub_skills 的英文名；分类从中文名前缀推。
   */
  var CN_PREFIX = [
    ["强化特殊技", "EX Special", "强化特殊技"],
    ["普通攻击", "Basic Attack", "普通攻击"],
    ["特殊技", "Special Attack", "特殊技"],
    ["终结技", "Ultimate", "终结技"],
    ["连携技", "Chain Attack", "连携技"],
    ["闪避反击", "Dodge Counter", "闪避反击"],
    ["冲刺攻击", "Dash Attack", "冲刺攻击"],
    ["快速支援", "Quick Assist", "快速支援"],
    ["支援突击", "Assist Follow-Up", "支援突击"],
    ["招架支援", "Defensive Assist", "招架支援"],
    ["追加攻击", "Aftershock", "追加攻击"],
    ["支援", "Assist", "支援"]
  ];
  var EN_PREFIX = [
    ["EX Special Attack", "EX Special", "强化特殊技"],
    ["Basic Attack", "Basic Attack", "普通攻击"],
    ["Special Attack", "Special Attack", "特殊技"],
    ["Ultimate", "Ultimate", "终结技"],
    ["Chain Attack", "Chain Attack", "连携技"],
    ["Dodge Counter", "Dodge Counter", "闪避反击"],
    ["Dash Attack", "Dash Attack", "冲刺攻击"],
    ["Quick Assist", "Quick Assist", "快速支援"],
    ["Assist Follow-Up", "Assist Follow-Up", "支援突击"],
    ["Defensive Assist", "Defensive Assist", "招架支援"],
    ["Aftershock", "Aftershock", "追加攻击"],
    ["Assist", "Assist", "支援"]
  ];
  function catOfName(name) {
    var s = String(name || "");
    for (var i = 0; i < CN_PREFIX.length; i++) {
      if (s.indexOf(CN_PREFIX[i][0]) === 0) return { cat: CN_PREFIX[i][1], catZh: CN_PREFIX[i][2] };
    }
    for (var j = 0; j < EN_PREFIX.length; j++) {
      if (s.indexOf(EN_PREFIX[j][0]) === 0) return { cat: EN_PREFIX[j][1], catZh: EN_PREFIX[j][2] };
    }
    return null;
  }

  T.skillInfo = function (id) {
    var k = id == null ? "" : String(id);
    var enName = T.sub[k] || "";      // sub_skills：action_id → 英文技能名（站点画 Parse 表就用它）

    // 中文名：拿英文整串去 shots 翻（官方技能全名表）。
    var zhName = enName && T.shots[enName] ? T.shots[enName] : "";
    if (!zhName && !enName && T.skills[k]) zhName = T.skills[k]; // sub 缺这条才用 skills 兜底
    // 分类从名字前缀推（中文名优先，因为它确定带了「终结技：」这类前缀）
    var c = catOfName(zhName) || catOfName(enName);
    return {
      zh: zhName || enName,
      en: enName || zhName,
      cat: c ? c.cat : "",
      catZh: c ? c.catZh : ""
    };
  };

  /** 英文术语 → 中文；查不到原样返回 */
  T.term = function (s) {
    var k = String(s == null ? "" : s).trim();
    if (!k) return "";
    return T.terms[k] || T.shots[k] || T.names[k] || k;
  };

  /**
   * ability 串翻译。优先级（都不命中就保留英文，绝不编造）：
   *   ① 整串精确匹配（shots：站点的技能全名表）
   *   ② 技能 id 查官方名（skills）
   *   ③ 「前缀: 正文」逐段翻：前缀查 terms，正文查 shots / names
   *   ④ 「X (Y)」括号形式：只翻括号外的 X（如 Abloom (Execution…) → 异放）
   */
  T.ability = function (ability, skillId) {
    var s = String(ability == null ? "" : ability).trim();
    if (!s) return "";
    if (T.shots[s]) return T.shots[s];
    var byId = T.skill(skillId);
    if (byId) return byId;

    // 找「分类前缀 + 本名」的中文（本名可能带变体后缀，用下面的 loop 试）
    var m = /^([^:：]+)[:：]\\s*(.+)$/.exec(s);
    var prefixZh = "";
    var body = "";
    if (m) {
      var head = m[1].trim();
      body = m[2].trim();
      prefixZh = T.terms[head] || T.names[head] || head;
    }
    // 站点的 shots 表键都是「带分类前缀」的整串，所以补前缀再查
    function look(h) {
      if (T.shots[h]) return T.shots[h];
      if (prefixZh && prefixZh !== m[1]) return "";  // 前缀本身没翻出来就别拼
      return "";
    }
    function tryBody(b) {
      var full = m ? m[1].trim() + ": " + b : b;
      var v = T.shots[full];
      if (v) return v;
      // 去掉尾部 1~4 个词再试（"Azure Flash White Thunder" → "Azure Flash"）
      var w = b.split(/\\s+/);
      for (var cut = 1; cut <= 4 && w.length > cut; cut++) {
        var h = w.slice(0, w.length - cut).join(" ");
        var tail = w.slice(w.length - cut).join(" ");
        var vv = T.shots[m ? m[1].trim() + ": " + h : h];
        if (vv) return vv + " " + tail;
      }
      var d = /^(.+?)\\s+-\\s+/.exec(b);
      if (d) {
        var vd = T.shots[m ? m[1].trim() + ": " + d[1].trim() : d[1].trim()];
        if (vd) return vd + " " + b.slice(d[0].length).trim();
      }
      return "";
    }
    if (m) {
      var zhBody2 = tryBody(body);
      // tryBody 返回的是站点的**完整**中文名（已含「特殊技：」这类前缀），
      // 只有回退到「去尾词」时尾部才是纯英文；这里按是否已含前缀来决定拼不拼。
      if (zhBody2) {
        return zhBody2.indexOf(prefixZh) === 0 ? zhBody2 : zhBody2;
      }
    }

    // "Abloom (Execution - Merciless Abyss)" / "Burn (xx)" → 只保留主词的中文
    var p = /^([^()（）]+)[（(]/.exec(s);
    if (p) {
      var main = p[1].trim();
      var zhMain = T.terms[main] || T.shots[main] || T.names[main];
      if (zhMain && zhMain !== main) {
        var inner = s.slice(p[0].length - 1).replace(/[)）]\\s*$/, "").trim();
        var zhInner = T.shots[inner] || T.names[inner] || "";
        return zhInner ? zhMain + "（" + zhInner + "）" : zhMain;
      }
    }

    // ④ combat-log 的 ability 常是「<分类前缀>: <本名> <变体后缀>」，站点的 text 表
    //    只收了「<分类前缀>: <本名>」那条。例：'Special Attack: Azure Flash White Thunder'
    //    表里只有 'Special Attack: Azure Flash' → 特殊技：苍光。
    //    按「去掉尾词」逐级回退，命中就复用中文名、尾巴原样留着（不编造）。
    var words = s.split(/\s+/);
    for (var cut = 1; cut <= 4 && words.length > cut; cut++) {
      var head2 = words.slice(0, words.length - cut).join(" ");
      var hit = T.shots[head2];
      if (hit) return hit + " " + words.slice(words.length - cut).join(" ");
    }
    // ⑤ 连字符变体：'X - Y' 只查 'X'
    var dash = /^(.+?)\s+-\s+/.exec(s);
    if (dash && T.shots[dash[1].trim()]) {
      return T.shots[dash[1].trim()] + " " + s.slice(dash[0].length).trim();
    }

    return T.term(s);
  };

  if (typeof module !== "undefined" && module.exports) module.exports = T;
  if (g) g.ZZZZhTerms = T;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
`;

fs.writeFileSync(path.join(HERE, "zh_terms.js"), out, "utf8");
console.log(`zh_terms.js：技能 ${Object.keys(skills).length} · 整串 ${Object.keys(shots).length} · 名字 ${Object.keys(names).length} · 术语 ${Object.keys(terms).length}`);
console.log(`  ${(Buffer.byteLength(out) / 1024).toFixed(0)} KB（原表 ${(fs.statSync(SRC).size / 1024).toFixed(0)} KB）`);
