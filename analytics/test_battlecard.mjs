#!/usr/bin/env node
/**
 * test_battlecard.mjs — 真浏览器 + 真 HTTP 全链路回归（战绩卡）
 *
 * 为什么不用 jsdom：战绩卡要 canvas 2D 真渲染（jsdom 没 canvas），
 * 「图上不许有 NaN / 不能空白 / PNG 能导出」只有真浏览器能验。
 *
 * 覆盖：
 *   ① 三个 analytics 脚本加载（core / card / names / zh / pb_card）
 *   ② 中文词条：技能名 / 分类（Endbattle.pb 的 action_id → 中文）
 *   ③ 只给 endbattle.pb 也能出卡（简化版），且 技能+异常 == 官方声明总伤害
 *   ④ 完整 combat-log.json → C/D 对账 + E 图
 *   ⑤ canvas 非空白、PNG 能导出
 *   ⑥ 自动存档：POST /api/battle/cards/save → 按天目录 → 列表 / 读回 / 删除
 *   ⑦ 「本次会话」标签页能从 /api/battle/sessions 列局
 *
 * 用法：
 *   $env:DISC_TOOL_PORT=8799; $env:SAVE_DIR=<沙箱>; python server.py   （另开一个窗口）
 *   node analytics/test_battlecard.mjs --port 8799
 */
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, "..");

const argv = process.argv.slice(2);
const argOf = (k, d) => {
  const i = argv.indexOf(k);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : d;
};
const PORT = argOf("--port", "8799");
const BASE = `http://127.0.0.1:${PORT}/`;

const BROWSERS = [
  process.env.EDGE_PATH,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
].filter(Boolean);
const browser = BROWSERS.find((p) => fs.existsSync(p));
if (!browser) {
  console.error("找不到 Edge/Chrome");
  process.exit(2);
}

const SAMPLES = path.join(ROOT, "_cache", "analytics", "samples");
const LOG = [
  path.join(SAMPLES, "run1_combat-log.json"),
  path.join(SAMPLES, "run_1793250970379_4l6fq8k.json"),
].find((p) => fs.existsSync(p));
const PB = [
  "C:/Users/kaua/Downloads/Protobuf Decoder V2/Protobuf Decoder V2/endbattle_1.pb",
  path.join(SAMPLES, "endbattle_1.pb"),
].find((p) => fs.existsSync(p));
if (!LOG && !PB) {
  console.error("缺样例文件（_cache/analytics/samples/）");
  process.exit(2);
}

const profile = fs.mkdtempSync(path.join(os.tmpdir(), "bcbrowser-"));
const cdpPort = 9400 + Math.floor(Math.random() * 400);

const child = spawn(browser, [
  "--headless=new",
  "--disable-gpu",
  "--no-first-run",
  "--no-default-browser-check",
  "--hide-scrollbars",
  "--user-data-dir=" + profile,
  "--remote-debugging-port=" + cdpPort,
  "--window-size=1500,1100",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function cdpTarget() {
  for (let i = 0; i < 80; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${cdpPort}/json/list`);
      const list = await r.json();
      const page = list.find((t) => t.type === "page");
      if (page) return page.webSocketDebuggerUrl;
    } catch { /* not up yet */ }
    await sleep(250);
  }
  throw new Error("CDP 没起来");
}

function wsClient(url) {
  const ws = new WebSocket(url);
  let id = 0;
  const pending = new Map();
  const events = [];
  ws.addEventListener("message", (ev) => {
    const msg = JSON.parse(ev.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(JSON.stringify(msg.error)));
      else resolve(msg.result);
    } else if (msg.method) events.push(msg);
  });
  const ready = new Promise((res, rej) => {
    ws.addEventListener("open", res);
    ws.addEventListener("error", rej);
  });
  return {
    ready, events,
    send(method, params = {}) {
      const mid = ++id;
      ws.send(JSON.stringify({ id: mid, method, params }));
      return new Promise((resolve, reject) => pending.set(mid, { resolve, reject }));
    },
    close: () => ws.close(),
  };
}

const results = [];
const ok = (name, cond, extra) => results.push(`${cond ? "PASS" : "FAIL"}  ${name}${extra ? " · " + extra : ""}`);

async function evalJs(c, expression, awaitPromise = false) {
  const r = await c.send("Runtime.evaluate", { expression, awaitPromise, returnByValue: true });
  if (r.exceptionDetails) {
    throw new Error("页面异常：" + JSON.stringify(r.exceptionDetails).slice(0, 600));
  }
  return r.result.value;
}

async function main() {
  // 先把服务端确认起来
  const health = await fetch(BASE + "api/health").then((r) => r.json()).catch(() => null);
  if (!health || !health.ok) {
    console.error(`服务端没跑（${BASE}api/health）。先起：$env:DISC_TOOL_PORT=${PORT}; python server.py`);
    process.exit(3);
  }

  const wsUrl = await cdpTarget();
  const c = wsClient(wsUrl);
  await c.ready;
  await c.send("Page.enable");
  await c.send("Runtime.enable");
  await c.send("Log.enable");
  await c.send("Page.navigate", { url: BASE });
  await sleep(2600);

  // ---------- ① 脚本加载
  const env = JSON.parse(await evalJs(c, `JSON.stringify({
    core: typeof window.ZZZCombatLog,
    card: typeof window.ZZZBattleCard,
    names: typeof window.ZZZAgentNames,
    zh: typeof window.ZZZZhTerms,
    pb: typeof window.ZZZPbCard,
    fn: typeof window.parseBattleFolder,
    btn: !!document.getElementById('btnBattleCard')
  })`));
  ok("combatlog_core.js 已加载", env.core === "object", env.core);
  ok("battlecard.js 已加载", env.card === "object", env.card);
  ok("agent_names.js 已加载", env.names === "object", env.names);
  ok("zh_terms.js 已加载（中文）", env.zh === "object", env.zh);
  ok("pb_card.js 已加载（pb 降级出卡）", env.pb === "object", env.pb);
  ok("工具栏「战绩卡」按钮存在", env.btn === true);

  // ---------- ② 中文词条
  const zhCheck = JSON.parse(await evalJs(c, `JSON.stringify({
    ult: ZZZZhTerms.skillInfo(1041017),
    ba: ZZZZhTerms.skillInfo(1041026),
    chain: ZZZZhTerms.skillInfo(1041016),
    termBurn: ZZZZhTerms.term('Burn'),
    termUlt: ZZZZhTerms.term('Ultimate'),
    cnDialyn: ZZZAgentNames.cnOf('Dialyn')
  })`));
  ok("技能 id → 中文名（1041017 = 终结技）", /终结技/.test(zhCheck.ult.zh), zhCheck.ult.zh);
  ok("技能 id → 分类正确（1041017 = Ultimate）", zhCheck.ult.cat === "Ultimate", zhCheck.ult.cat);
  ok("连携技能识别成 Chain Attack", zhCheck.chain.cat === "Chain Attack", `${zhCheck.chain.zh} / ${zhCheck.chain.cat}`);
  ok("异常名中文（Burn → 灼烧）", zhCheck.termBurn === "灼烧", zhCheck.termBurn);
  ok("分类中文（Ultimate → 终结技）", zhCheck.termUlt === "终结技", zhCheck.termUlt);
  ok("角色中文名（Dialyn → 琉音）", zhCheck.cnDialyn === "琉音", zhCheck.cnDialyn);

  // ---------- ③ 只有 pb 也能出卡
  if (PB) {
    const pbB64 = fs.readFileSync(PB).toString("base64");
    const pbRes = await evalJs(c, `(async () => {
      const bin = Uint8Array.from(atob(${JSON.stringify(pbB64)}), ch => ch.charCodeAt(0));
      const fr = ZZZCombatLog.getFightResult(ZZZCombatLog.decodeProtobuf(bin));
      const r = ZZZPbCard.buildFromPb(fr, ZZZCombatLog, ZZZAgentNames, ZZZZhTerms);
      const m = r.model;
      const sum = m.skillRows.reduce((s, x) => s + x.damage, 0);
      const totalsSum = m.agentOrder.reduce((s, a) => s + (m.totals[a] ? m.totals[a].damage : 0), 0);
      const mism = m.agentOrder.map(a => (m.totals[a] || {}).pbMismatch || 0).filter(x => x !== 0);
      return {
        ok: true,
        score: r.score,
        total: m.totalDamage,
        sum, totalsSum,
        mismatchCount: mism.length,
        rows: m.rows.length,
        pbOnly: !!m.pbOnly,
        agents: m.agentOrder,
        top: m.skillRows.slice(0, 5).map(x => [x.ability, x.category, x.damage]),
        zhNames: m.skillRows.filter(x => /[\\u4e00-\\u9fa5]/.test(x.ability)).length,
        totalSkills: m.skillRows.length
      };
    })()`, true);
    ok("只有 endbattle.pb 也能出模型（简化版）", pbRes.ok === true, `${pbRes.agents.length} 人`);
    ok("pb 简化版标记正确（无时间轴）", pbRes.pbOnly === true && pbRes.rows === 0);
    ok("pb：技能+异常 == 官方声明总伤害（每人 0 差额）", pbRes.mismatchCount === 0,
       `sum=${pbRes.sum} totals=${pbRes.totalsSum}`);
    ok("pb：skillRows 求和 == model.totalDamage", Math.abs(pbRes.sum - pbRes.total) < 1e-6,
       `${pbRes.sum} vs ${pbRes.total}`);
    ok("pb：技能名已翻成中文", pbRes.zhNames > pbRes.totalSkills * 0.5,
       `${pbRes.zhNames}/${pbRes.totalSkills} 条含中文`);
    ok("pb：连携/大招各自成条", pbRes.top.some((t) => /终结技/.test(t[0])) &&
       pbRes.top.some((t) => t[1] === "Chain Attack" || /连携技/.test(t[0])),
       pbRes.top.map((t) => t[0] + "[" + t[1] + "]").join(", ").slice(0, 120));
    ok("pb：评分取到了", typeof pbRes.score === "number" && pbRes.score > 0, String(pbRes.score));
  }

  // ---------- ④ 完整日志 → 对账 + E 图
  if (LOG) {
    const logText = fs.readFileSync(LOG, "utf8");
    const full = await evalJs(c, `(async () => {
      const f = new File([${JSON.stringify(logText)}], "combat-log.json", { type: "application/json" });
      const r = await window.parseBattleFolder([f]);
      if (!r.ok) return { ok: false, error: r.error };
      const s = r.summary;
      return { ok: true, rows: s.rows, total: s.totalDamage, cOk: s.cOk, dOk: s.dOk,
               dSum: s.dSum, windows: s.stunWindows, agents: s.agentOrder, teamSource: r.teamSource };
    })()`, true);
    ok("完整 combat-log.json 解析成功", full.ok === true, full.error || `${full.rows} 行`);
    ok("C 图对账（直伤+异常 == totals）", full.cOk === true);
    ok("D 图对账（skillRows == totalDamage）", full.dOk === true, `${full.dSum} vs ${full.total}`);
    ok("E 图有失衡窗口", full.windows > 0, full.windows + " 段");
  }

  // ---------- ⑤ 真 UI：打开弹窗 → 出卡 → canvas 非空白 → 导出 PNG
  await evalJs(c, `window.openBattleCardModal()`);
  await sleep(700);
  ok("战绩卡弹窗打开", await evalJs(c, `!!document.getElementById('bcMask')`));
  ok("默认在「本次会话」页", await evalJs(c, `!!document.getElementById('bcTabNow')`));

  // 用「拖文件」页走完整出卡（真实 File 对象）
  if (LOG) {
    const logText = fs.readFileSync(LOG, "utf8");
    const ui = await evalJs(c, `(async () => {
      document.getElementById('bcTabDrop').click();
      await new Promise(r => setTimeout(r, 200));
      const drop = document.getElementById('bcDrop');
      const dt = new DataTransfer();
      dt.items.add(new File([${JSON.stringify(logText)}], "combat-log.json", { type: "application/json" }));
      drop.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
      await new Promise(r => setTimeout(r, 2500));
      const host = document.getElementById('bcCanvasHost');
      const cv = host && host.querySelector('canvas');
      let blank = true;
      if (cv) {
        const px = cv.getContext('2d').getImageData(0, 0, cv.width, cv.height).data;
        let opaque = 0;
        for (let i = 3; i < px.length; i += 4) if (px[i]) opaque++;
        blank = opaque < px.length / 4 / 20;
      }
      return {
        hasCanvas: !!cv,
        w: cv ? cv.width : 0, h: cv ? cv.height : 0,
        blank,
        saveEnabled: !document.getElementById('bcSavePng').disabled,
        text: (document.getElementById('bcOut') || {}).textContent || '',
        zhSkill: window.__lastDrawOpts ? window.__lastDrawOpts.zh !== false : false
      };
    })()`, true);
    ok("弹窗里渲染出 canvas", ui.hasCanvas && ui.w > 0, `${ui.w}x${ui.h}`);
    ok("canvas 不是空白", ui.blank === false);
    ok("「下载 PNG」已可用", ui.saveEnabled === true);
    ok("D 图技能名显示中文", ui.zhSkill === true);

    const png = await evalJs(c, `new Promise((res) => {
      const cv = document.querySelector('#bcCanvasHost canvas');
      if (!cv) return res('');
      cv.toBlob((b) => { if (!b) return res('');
        const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(',')[1] || ''); fr.readAsDataURL(b);
      }, 'image/png');
    })`, true);
    if (png) {
      const outPng = path.join(ROOT, "cards", "_browser_check.png");
      fs.mkdirSync(path.dirname(outPng), { recursive: true });
      fs.writeFileSync(outPng, Buffer.from(png, "base64"));
      ok("canvas.toBlob 导出 PNG", fs.statSync(outPng).size > 20000,
         `${(fs.statSync(outPng).size / 1024).toFixed(0)} KB`);
    }
  }

  // ---------- ⑥ 自动存档：直接打 API（模拟前端 saveCard 的请求体）
  const saveRes = await fetch(BASE + "api/battle/cards/save", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      summary: {
        tag: "selftest",
        totalDamage: 12345678,
        durationSec: 175.6,
        rows: 1689,
        skillRows: 43,
        agentOrder: ["Dialyn", "SS - Anby", "Astra Yao"],
        agentNamesZh: ["琉音", "零号·安比", "耀嘉音"],
        cOk: true, dOk: true, pbOnly: false,
      },
      pngBase64: "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
      tag: "selftest",
      keepRaw: false,
    }),
  }).then((r) => r.json()).catch((e) => ({ ok: false, error: e.message }));

  ok("自动存档：POST 成功", saveRes.ok === true, saveRes.dir || saveRes.error);
  const savedDay = saveRes.day;
  ok("存档目录按天分（YYYY-MM-DD）", /^\d{4}-\d{2}-\d{2}$/.test(savedDay || ""), savedDay);

  const days = await fetch(BASE + "api/battle/cards/days").then((r) => r.json());
  ok("按天列表能读到刚存的那天", (days.days || []).some((d) => d.day === savedDay),
     (days.days || []).map((d) => `${d.day}(${d.runs})`).join(", "));

  const runs = await fetch(BASE + `api/battle/cards/runs?day=${savedDay}`).then((r) => r.json());
  const myRun = (runs.runs || []).find((r) => (r.meta || {}).tag === "selftest");
  ok("当天场次列表能读到这一场", !!myRun, (runs.runs || []).length + " 场");
  ok("meta 里记了中文队伍名",
     myRun && (myRun.meta.agentNamesZh || []).includes("琉音"),
     myRun ? JSON.stringify(myRun.meta.agentNamesZh) : "-");

  const pngResp = await fetch(BASE + `api/battle/cards/png?day=${savedDay}&id=${encodeURIComponent(myRun ? myRun.id : "")}`);
  ok("能按 day/id 取回 card.png", pngResp.ok, pngResp.status + " " + pngResp.headers.get("content-type"));

  const del = await fetch(BASE + "api/battle/cards/delete", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ day: savedDay, id: myRun ? myRun.id : "" }),
  }).then((r) => r.json());
  ok("删除接口能删掉这一场", del.ok === true, del.deleted || del.error);
  const after = await fetch(BASE + `api/battle/cards/runs?day=${savedDay}`).then((r) => r.json());
  ok("删完列表里就没有了", !(after.runs || []).some((r) => myRun && r.id === myRun.id));

  // ---------- ⑦ 目录遍历防护
  const evil = await fetch(BASE + "api/battle/file?path=" + encodeURIComponent("C:/Windows/win.ini"));
  ok("读文件接口拦住任意路径", evil.status === 403 || evil.status === 404, String(evil.status));

  // ---------- ⑧ 扫本机战斗文件
  const scan = await fetch(BASE + "api/battle/pbscan").then((r) => r.json());
  ok("扫描接口能列出本机战斗文件", scan.ok === true && Array.isArray(scan.files),
     `${(scan.files || []).length} 个 · 查了 ${(scan.dirs || []).length} 个目录`);

  // ---------- ⑨ 本次会话列表
  const sessions = await fetch(BASE + "api/battle/sessions").then((r) => r.json()).catch(() => null);
  ok("本次会话接口可用", !!sessions && sessions.ok === true, `games=${sessions ? (sessions.games || []).length : "?"}`);

  // 截图
  const shot = await c.send("Page.captureScreenshot", { format: "png" });
  fs.writeFileSync(path.join(ROOT, "cards", "_browser_modal.png"), Buffer.from(shot.data, "base64"));

  const errs = c.events
    .filter((e) => e.method === "Runtime.exceptionThrown")
    .map((e) => (e.params && e.params.exceptionDetails && e.params.exceptionDetails.text) || "exception");
  ok("页面无未捕获异常", errs.length === 0, errs.slice(0, 2).join(" | "));

  c.close();
}

main()
  .catch((e) => {
    console.error("测试崩了：" + e.stack);
    process.exitCode = 1;
  })
  .finally(async () => {
    if (!argv.includes("--keep")) {
      child.kill();
      await sleep(300);
      try { fs.rmSync(profile, { recursive: true, force: true }); } catch { /* Windows 偶发锁住 */ }
    }
    console.log(results.join("\n"));
    const fails = results.filter((r) => r.startsWith("FAIL")).length;
    console.log(`\n结果：${results.length - fails}/${results.length} 通过`);
    if (!process.exitCode) process.exitCode = fails ? 1 : 0;
  });
