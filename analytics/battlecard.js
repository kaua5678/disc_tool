/* =============================================================================
 * battlecard.js — 战绩卡渲染（C 图 + D 图 + E 图）
 *
 * 纯 canvas 2D，不碰 DOM、不联网、不上传。
 * 同一份代码三处复用：
 *   ① index.html 里拖入战斗文件 → 直接画到 <canvas> → 导出 PNG
 *   ② analytics/make_card.mjs 命令行 → headless Edge 截图出 PNG
 *   ③ 冒烟测试里用假 ctx 验证不吐 NaN
 *
 * 数据全部来自 combatlog_core.js 的 buildCombatDetailModel()（站点原样抽出的函数），
 * 这里只负责「怎么画」，不参与任何伤害计算 —— 保证和站点口径一致。
 * ========================================================================== */
(function (g) {
  "use strict";

  // 角色固定配色：C/D 两图同色（第 4 位起给邦布/额外成员）
  var AGENT_COLORS = ["#ff6b6b", "#4ecdc4", "#ffd93d", "#a78bfa", "#60a5fa", "#f472b6", "#34d399"];

  var THEME = {
    bg: "#0c0d10",
    panel: "#15171c",
    panel2: "#1b1e25",
    line: "#2a2f3a",
    text: "#e8eaef",
    muted: "#8b93a7",
    dim: "#6b7280",
    acc: "#f1d900",
    direct: 0.92,
    anomalyAlpha: 0.38,
  };

  var FONT = '"Microsoft YaHei","PingFang SC","Segoe UI",sans-serif';
  var MONO = '"Cascadia Mono","Consolas","JetBrains Mono",monospace';

  // 中文词典（analytics/zh_terms.js 提供；缺失就整体退化成英文，不报错）
  function zh() {
    return (typeof globalThis !== "undefined" && globalThis.ZZZZhTerms) || null;
  }
  /** 分类英文 → 中文（"Basic Attack" → "普通攻击"） */
  function cat2zh(c) {
    var T = zh();
    return T ? T.term(c) : c;
  }
  /** ability 英文 → 中文（带技能 id 时优先用 id 官方名） */
  function ab2zh(ability, skillId) {
    var T = zh();
    return T ? T.ability(ability, skillId) : ability;
  }
  /** 卡面固定文案：中文界面用中文，opts.zh === false 时用英文 */
  function zhOn(opts, cn, en) {
    return opts && opts.zh === false ? en : cn;
  }

  // ---------------------------------------------------------------- 工具

  function num(v) {
    var n = Number(v);
    return isFinite(n) ? n : 0;
  }

  /** 12345678 → "12.3M" */
  function fmtDmg(v) {
    var n = num(v);
    var a = Math.abs(n);
    if (a >= 1e9) return (n / 1e9).toFixed(2) + "B";
    if (a >= 1e6) return (n / 1e6).toFixed(2) + "M";
    if (a >= 1e3) return (n / 1e3).toFixed(1) + "K";
    return String(Math.round(n));
  }
  function fmtInt(v) {
    return Math.round(num(v)).toLocaleString("en-US");
  }
  function fmtPct(v, digits) {
    var n = num(v);
    return n.toFixed(digits == null ? 1 : digits) + "%";
  }
  /** 超过 n 字符就截断加 …（站点进度条标签用 30） */
  function clip(s, n) {
    s = String(s == null ? "" : s);
    return s.length > n ? s.slice(0, n - 1) + "\u2026" : s;
  }

  /** 按像素宽度截断（卡片头部用，避免长名字压到隔壁卡） */
  function fitText(ctx, s, maxW) {
    s = String(s == null ? "" : s);
    if (!s || !(maxW > 0)) return "";
    if (ctx.measureText(s).width <= maxW) return s;
    var lo = 0, hi = s.length;
    while (lo < hi) {
      var mid = Math.ceil((lo + hi) / 2);
      if (ctx.measureText(s.slice(0, mid) + "\u2026").width <= maxW) lo = mid;
      else hi = mid - 1;
    }
    return lo > 0 ? s.slice(0, lo) + "\u2026" : "";
  }

  function agentColor(name, opts) {
    var order = (opts && opts.agentOrder) || [];
    var i = order.indexOf(name);
    if (i < 0) i = 0;
    return AGENT_COLORS[i % AGENT_COLORS.length];
  }

  /** 斜纹 pattern（异常伤害用），由调用方传入的 ctx 生成并缓存 */
  function hatchPattern(ctx, color, alpha, angleDeg) {
    var S = 8;
    var c = document.createElement ? document.createElement("canvas") : null;
    if (!c || !c.getContext) return color; // Node 下没有 document：降级成纯色
    c.width = S;
    c.height = S;
    var x = c.getContext("2d");
    x.globalAlpha = 1;
    x.fillStyle = color;
    x.globalAlpha = alpha;
    x.fillRect(0, 0, S, S);
    x.globalAlpha = 1;
    x.strokeStyle = "rgba(255,255,255,.55)";
    x.lineWidth = 1.6;
    x.beginPath();
    if (angleDeg === 45) {
      x.moveTo(-2, S + 2);
      x.lineTo(S + 2, -2);
      x.moveTo(-2, 2);
      x.lineTo(2, -2);
      x.moveTo(S - 2, S + 2);
      x.lineTo(S + 2, S - 2);
    } else {
      x.moveTo(-2, S / 2);
      x.lineTo(S + 2, S / 2);
    }
    x.stroke();
    var pat = ctx.createPattern(c, "repeat");
    return pat || color;
  }

  function roundRect(ctx, x, y, w, h, r) {
    r = Math.min(r, h / 2, Math.abs(w) / 2);
    if (w <= 0) return;
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  // ---------------------------------------------------------------- 派生数据
  //
  // 一切都是「从 model.rows 现算」，绝不读 actors[].anomaly_pct —— 那个字段
  // 和 rows 口径对不上（站点自己也不用它画 C 图）。

  function deriveByAgent(model) {
    var totals = model.totals || {};
    var agents = [];
    (model.agentOrder || []).forEach(function (name) {
      var t = totals[name] || {};
      agents.push({
        name: name, damage: num(t.damage), direct: 0, anomaly: 0,
        hits: num(t.hits), daze: num(t.daze),
        // pb 降级模型里 totals 自己就带了直伤/异常拆分（没有逐条 rows 可算）
        hasSplit: t.direct != null || t.anomaly != null,
      });
    });
    var byName = {};
    agents.forEach(function (a) { byName[a.name] = a; });

    (model.dealt || model.rows || []).forEach(function (r) {
      var a = byName[r.attacker];
      if (!a) {
        // 面板里没登记的来源（理论上不会，保险起见也收进来）
        a = byName[r.attacker] = { name: r.attacker, damage: 0, direct: 0, anomaly: 0, hits: 0, daze: 0 };
        agents.push(a);
      }
      var d = num(r.damage);
      if (r.isAnomaly) a.anomaly += d;
      else a.direct += d;
    });
    agents.forEach(function (a) {
      if (!a.direct && !a.anomaly && a.hasSplit) {
        // 没有逐条命中（只有 pb）时用 totals 的拆分，保证 C 图有段可画
        a.direct = num(totals[a.name] && totals[a.name].direct);
        a.anomaly = num(totals[a.name] && totals[a.name].anomaly);
      }
      // 用直伤+异常校准总量，保证 C 图分段之和 == 该角色总量
      var sum = a.direct + a.anomaly;
      if (sum > 0) a.damage = sum;
    });
    return agents;
  }

  /** 敌人是 model.rows 里作为 target 出现、基本不作为 attacker 的那些名字 */
  function enemyNames(model) {
    var asAtt = {}, asTgt = {};
    (model.rows || []).forEach(function (r) {
      var a = String(r.attacker || "");
      var t = String(r.target || "");
      if (a) asAtt[a] = (asAtt[a] || 0) + 1;
      if (t) asTgt[t] = (asTgt[t] || 0) + 1;
    });
    var out = {};
    Object.keys(asTgt).forEach(function (n) {
      if ((asTgt[n] || 0) > (asAtt[n] || 0) * 3 && asTgt[n] > 10) out[n] = true;
    });
    return out;
  }

  function deriveSources(model, topN) {
    var rows = (model.skillRows || []).slice().filter(function (r) {
      return num(r.damage) > 0;
    });
    rows.sort(function (a, b) { return num(b.damage) - num(a.damage); });
    return rows.slice(0, Math.max(1, topN || 10));
  }

  // ---------------------------------------------------------------- 布局
  //
  // measure() 只算高度，draw() 按同样的顺序往下排。
  // 命令行要先用 measure 决定 headless 窗口尺寸，所以两边必须共用同一套常量。

  var L = {
    pad: 48,
    w: 1600,
    headerH: 324,
    sectionGap: 30,
    rowH: 48,
    barH: 26,
    titleH: 46,
    eChartH: 320,
    footerH: 44,
  };

  function measure(model, opts) {
    opts = opts || {};
    var enemies = enemyNames(model);
    var agents = deriveByAgent(model).filter(function (a) { return !enemies[a.name]; });
    var sources = deriveSources(model, opts.topN);
    var h = L.pad;
    h += L.headerH;
    h += L.sectionGap + L.titleH + agents.length * L.rowH + 26; // C 图
    h += L.sectionGap + L.titleH + sources.length * L.rowH + 26; // D 图
    if (opts.showE !== false && (model.stunWindows || []).length) h += L.sectionGap + L.titleH + L.eChartH + 26;
    h += L.sectionGap + L.footerH;
    h += L.pad;
    return { width: L.w, height: Math.round(h), agents: agents, sources: sources, enemies: enemies };
  }

  // ---------------------------------------------------------------- 绘制

  function draw(ctx, model, opts) {
    opts = opts || {};
    var nameOf = opts.nameOf || function (s) { return s; };
    var lay = measure(model, opts);
    var W = lay.width;
    var agents = lay.agents;      // 已剔除敌人
    var sources = lay.sources;
    var totalDamage = num(model.totalDamage) || agents.reduce(function (s, a) { return s + a.damage; }, 0);

    // 背景
    ctx.save();
    ctx.fillStyle = THEME.bg;
    ctx.fillRect(0, 0, W, lay.height);
    ctx.textBaseline = "middle";

    var x0 = L.pad;
    var contentW = W - L.pad * 2;
    var y = L.pad;

    // ---------------- 表头 ----------------
    var enemyName = (model.enemy && model.enemy.fought) || "";
    var durSec = num(model.durationSec);
    var siteDps = totalDamage / 180;
    var realDps = durSec > 0 ? totalDamage / durSec : 0;

    // 标题行
    ctx.fillStyle = THEME.acc;
    ctx.font = "700 34px " + FONT;
    ctx.fillText("战斗战绩", x0, y + 22);
    var titleW = ctx.measureText("战斗战绩").width;

    ctx.fillStyle = THEME.muted;
    ctx.font = "500 20px " + FONT;
    var sub = [];
    if (enemyName) sub.push(enemyName);
    if (model.meta && model.meta.gameVersion) sub.push(model.meta.gameVersion);
    if (model.meta && model.meta.hitCount) sub.push(model.meta.hitCount + " hits");
    ctx.fillText(sub.join("  ·  "), x0 + titleW + 22, y + 26);

    // 右上角：站点口径 DPS
    ctx.textAlign = "right";
    ctx.fillStyle = THEME.dim;
    ctx.font = "500 17px " + FONT;
    ctx.fillText("站点口径 DPS  =  总伤害 / 180s", W - L.pad, y + 8);
    ctx.fillStyle = THEME.text;
    ctx.font = "700 40px " + MONO;
    ctx.fillText(fmtInt(siteDps), W - L.pad, y + 46);
    ctx.textAlign = "left";
    y += 84;

    // 队伍条：三名角色 + 邦布
    var team = agents.filter(function (a) { return !isBangboo(a.name, model, opts); });
    var bangboo = agents.filter(function (a) { return isBangboo(a.name, model, opts); });
    var cards = team.concat(bangboo);
    var gap = 14;
    var n = cards.length || 1;
    var cardW = (contentW - gap * (n - 1)) / n;
    var cardH = 172;
    cards.forEach(function (a, i) {
      var cx = x0 + i * (cardW + gap);
      ctx.fillStyle = THEME.panel;
      roundRect(ctx, cx, y, cardW, cardH, 10);
      ctx.fill();
      ctx.strokeStyle = THEME.line;
      ctx.lineWidth = 1;
      ctx.stroke();

      var color = agentColor(a.name, { agentOrder: model.agentOrder });
      var isBo = bangboo.indexOf(a) >= 0;

      // 左色条
      ctx.fillStyle = color;
      roundRect(ctx, cx, y, 6, cardH, 3);
      ctx.fill();

      // 头像位（中文字首；没有中文名就用英文首字母）
      var av = 56;
      var ax = cx + 22;
      var ay = y + 20;
      var zh = nameOf(a.name) || "?";
      var glyph = /[\u4e00-\u9fa5]/.test(zh) ? zh.slice(0, 1) : String(a.name || "?").slice(0, 1).toUpperCase();
      ctx.fillStyle = color;
      ctx.globalAlpha = 0.18;
      roundRect(ctx, ax, ay, av, av, 10);
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.fillStyle = color;
      ctx.font = "700 28px " + FONT;
      ctx.textAlign = "center";
      ctx.fillText(glyph, ax + av / 2, ay + av / 2 + 1);
      ctx.textAlign = "left";

      var tx = ax + av + 16;
      var textW = cx + cardW - tx - 14; // 卡内可用宽度，防止长名字压到隔壁卡
      ctx.save();
      ctx.beginPath();
      ctx.rect(tx, y, textW, cardH);
      ctx.clip();
      ctx.fillStyle = THEME.text;
      ctx.font = "700 19px " + FONT;
      ctx.fillText(fitText(ctx, zh, textW), tx, ay + 14);
      // 英文名（日志里的原名）—— 中文名优先，英文放小字便于核对
      if (zh !== a.name) {
        ctx.fillStyle = THEME.dim;
        ctx.font = "500 13px " + FONT;
        ctx.fillText(fitText(ctx, a.name, textW), tx, ay + 34);
      }

      var eq = (opts.equipment && opts.equipment[a.name]) || null;
      ctx.font = "500 15px " + FONT;
      ctx.fillStyle = THEME.muted;
      var line1 = isBo ? "邦布" + (eq && eq.phase ? " " + eq.phase : "") : eq ? (eq.mindscape || "M0") : "";
      if (line1) ctx.fillText(fitText(ctx, line1, textW), tx, ay + 53);
      if (eq && eq.weapon) {
        ctx.fillStyle = THEME.dim;
        ctx.font = "500 13px " + FONT;
        ctx.fillText(fitText(ctx, eq.weapon, textW), tx, ay + 73);
      }
      ctx.restore();

      // 卡内：伤害 / 占比
      ctx.fillStyle = color;
      ctx.font = "700 28px " + MONO;
      ctx.fillText(fmtDmg(a.damage), cx + 22, y + cardH - 40);
      ctx.fillStyle = THEME.muted;
      ctx.font = "600 17px " + MONO;
      var share = totalDamage > 0 ? (a.damage / totalDamage) * 100 : 0;
      ctx.fillText(fmtPct(share, 1), cx + 22, y + cardH - 14);
    });
    y += cardH + 20;

    // 指标行
    var metrics = [
      ["总伤害", fmtInt(totalDamage), THEME.text],
      ["站点 DPS (/180s)", fmtInt(siteDps), THEME.acc],
      ["实测时长", durSec ? durSec.toFixed(1) + "s" : "-", THEME.text],
      ["实测 DPS", realDps ? fmtInt(realDps) : "-", THEME.muted],
      ["命中次数", fmtInt((model.rows || []).length), THEME.muted],
    ];
    if (opts.score != null) metrics.push(["结算评分", fmtInt(opts.score), THEME.muted]);
    var mw = contentW / metrics.length;
    metrics.forEach(function (m, i) {
      var mx = x0 + i * mw;
      ctx.fillStyle = THEME.panel2;
      roundRect(ctx, mx, y, mw - 10, 62, 8);
      ctx.fill();
      ctx.fillStyle = THEME.dim;
      ctx.font = "500 14px " + FONT;
      ctx.fillText(m[0], mx + 16, y + 20);
      ctx.fillStyle = m[2];
      ctx.font = "700 25px " + MONO;
      ctx.fillText(m[1], mx + 16, y + 45);
    });
    y += 62;

    // ---------------- C 图：角色伤害占比 ----------------
    y += 20 + L.sectionGap;
    y = sectionTitle(ctx, x0, y, "C · 角色伤害占比", zhOn(opts, "实心 = 直伤　斜纹 = 异常　（全部从 rows 现算，不读 anomaly_pct）", "Solid = direct DMG   hatched = Anomaly   (computed from rows, never anomaly_pct)"), W);
    var maxAgent = agents.reduce(function (m, a) { return Math.max(m, a.damage); }, 1);
    var labelW = 210;
    var valW = 250;
    var barMaxW = contentW - labelW - valW - 24;

    agents.forEach(function (a) {
      var color = agentColor(a.name, { agentOrder: model.agentOrder });
      var cy = y + L.rowH / 2;
      // 名字
      ctx.fillStyle = THEME.text;
      ctx.font = "600 18px " + FONT;
      ctx.fillText(clip(nameOf(a.name), 14), x0, cy);

      var bx = x0 + labelW;
      var bw = maxAgent > 0 ? (a.damage / maxAgent) * barMaxW : 0;
      // 轨道
      ctx.fillStyle = THEME.panel2;
      roundRect(ctx, bx, cy - L.barH / 2, barMaxW, L.barH, 5);
      ctx.fill();

      // 直伤段
      var dw = a.damage > 0 ? (a.direct / a.damage) * bw : 0;
      var aw = a.damage > 0 ? (a.anomaly / a.damage) * bw : 0;
      if (dw > 0) {
        ctx.globalAlpha = THEME.direct;
        ctx.fillStyle = color;
        roundRect(ctx, bx, cy - L.barH / 2, dw, L.barH, aw > 0.5 ? 0 : 5);
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      if (aw > 0) {
        ctx.fillStyle = hatchPattern(ctx, color, THEME.anomalyAlpha, 45) || color;
        ctx.globalAlpha = 0.95;
        roundRect(ctx, bx + dw, cy - L.barH / 2, Math.max(aw, 1.5), L.barH, dw > 0.5 ? 0 : 5);
        ctx.fill();
        ctx.globalAlpha = 1;
      }

      // 右端：总量 + 占比
      var share = totalDamage > 0 ? (a.damage / totalDamage) * 100 : 0;
      ctx.textAlign = "right";
      ctx.fillStyle = color;
      ctx.font = "700 20px " + MONO;
      ctx.fillText(fmtDmg(a.damage), x0 + contentW - 96, cy);
      ctx.fillStyle = THEME.muted;
      ctx.font = "600 17px " + MONO;
      ctx.fillText(fmtPct(share, 1), x0 + contentW, cy);
      ctx.textAlign = "left";

      y += L.rowH;
    });

    // C 图对账行（可验证性：图上直接写出总和）
    ctx.fillStyle = THEME.dim;
    ctx.font = "500 14px " + FONT;
    var cSum = agents.reduce(function (s, a) { return s + a.damage; }, 0);
    ctx.fillText(
      "C 图合计 " + fmtInt(cSum) + "  ·  模型 totalDamage " + fmtInt(totalDamage) +
        "  ·  差额 " + fmtInt(cSum - totalDamage) + "（应为 0）",
      x0, y + 8
    );
    y += 18;

    // ---------------- D 图：伤害来源 Top N ----------------
    y += L.sectionGap;
    y = sectionTitle(
      ctx, x0, y,
      "D · 伤害来源 Top " + sources.length,
      zhOn(opts, "按 skillRows 的 damage 降序；category 已区分连携 / 大招 / EX / 普攻…", "Top skillRows by damage; category separates Chain / Ultimate / EX / Basic…"),
      W
    );
    var maxSrc = sources.reduce(function (m, r) { return Math.max(m, num(r.damage)); }, 1);
    var dLabelW = 430;
    var dCatW = 158;
    var dValW = 250;
    var dBarMax = contentW - dLabelW - dCatW - dValW - 16;

    sources.forEach(function (r) {
      var cy = y + L.rowH / 2;
      var color = agentColor(r.agent, { agentOrder: model.agentOrder });
      var anom = r.isAnomaly || isAnomalyCategory(r);

      // 角色小圆点
      ctx.fillStyle = color;
      ctx.beginPath();
      ctx.arc(x0 + 5, cy, 5, 0, Math.PI * 2);
      ctx.fill();

      // 技能名（超 30 字符截断加 …）—— opts.zh 开着时翻成中文（查不到就保留英文，不编造）
      ctx.fillStyle = anom ? THEME.muted : THEME.text;
      ctx.font = "600 16px " + FONT;
      var label = opts.zh === false
        ? (r.ability || r.category || "(unknown)")
        : ab2zh(r.ability || r.category || "(unknown)", r.skillId);
      ctx.fillText(clip(label, 30), x0 + 20, cy);

      // 分类（dim，单独一列，不压在条上）
      ctx.fillStyle = THEME.dim;
      ctx.font = "500 13px " + FONT;
      var catLabel = opts.zh === false ? (r.category || "") : cat2zh(r.category || "");
      ctx.fillText(clip(catLabel, 16), x0 + dLabelW - 10, cy);

      // 条
      var bx = x0 + dLabelW + dCatW;
      var bw = maxSrc > 0 ? (num(r.damage) / maxSrc) * dBarMax : 0;
      ctx.fillStyle = THEME.panel2;
      roundRect(ctx, bx, cy - L.barH / 2, dBarMax, L.barH, 5);
      ctx.fill();

      if (anom) {
        ctx.fillStyle = hatchPattern(ctx, color, 0.3, 45) || color;
        ctx.globalAlpha = 0.9;
      } else {
        ctx.fillStyle = color;
        ctx.globalAlpha = 0.88;
      }
      roundRect(ctx, bx, cy - L.barH / 2, Math.max(bw, 1.5), L.barH, 5);
      ctx.fill();
      ctx.globalAlpha = 1;

      // 右端：伤害 + 全场占比
      var pct = totalDamage > 0 ? (num(r.damage) / totalDamage) * 100 : 0;
      ctx.textAlign = "right";
      ctx.fillStyle = THEME.text;
      ctx.font = "700 18px " + MONO;
      ctx.fillText(fmtDmg(r.damage), x0 + contentW - 92, cy);
      ctx.fillStyle = THEME.muted;
      ctx.font = "600 16px " + MONO;
      ctx.fillText(fmtPct(pct, 1), x0 + contentW, cy);
      ctx.textAlign = "left";

      y += L.rowH;
    });

    // D 图对账行
    ctx.fillStyle = THEME.dim;
    ctx.font = "500 14px " + FONT;
    var allSrc = (model.skillRows || []).reduce(function (s, r) { return s + num(r.damage); }, 0);
    ctx.fillText(
      "skillRows 合计 " + fmtInt(allSrc) + "  ·  模型 totalDamage " + fmtInt(totalDamage) +
        "  ·  差额 " + fmtInt(allSrc - totalDamage) + "（应为 0）",
      x0, y + 8
    );
    y += 18;

    // ---------------- E 图：失衡窗口 ----------------
    var windows = (model.stunWindows || []).filter(function (w) {
      return isFinite(num(w.start)) && isFinite(num(w.end));
    });
    if (opts.showE !== false && windows.length) {
      y += L.sectionGap;
      var stunSec = windows.reduce(function (s, w) { return s + Math.max(0, num(w.end) - num(w.start)); }, 0);
      y = sectionTitle(
        ctx, x0, y,
        "E · 失衡窗口内的伤害集中度",
        "阴影 = 失衡区间（共 " + windows.length + " 段 / " + stunSec.toFixed(1) + "s）" +
          "　曲线 = 累计伤害",
        W
      );
      drawEChat(ctx, x0, y, contentW, L.eChartH, model, windows, totalDamage);
      y += L.eChartH;
    }

    // ---------------- 页脚 ----------------
    y += L.sectionGap;
    ctx.fillStyle = THEME.dim;
    ctx.font = "500 13px " + FONT;
    ctx.fillText(
      "解析：zzz.analytics.moe bundle 原样抽出的 buildCombatDetailModel（函数体未改动）  ·  " +
        "本地离线渲染，不上传任何数据  ·  " +
        (opts.stamp || new Date().toISOString().slice(0, 19).replace("T", " ")),
      x0, y + 12
    );

    ctx.restore();
    return lay;
  }

  // ---------------------------------------------------------------- .pb 元信息
  //
  // endbattle .pb 里能拿到：队伍顺序（角色 id）、邦布 id、结算评分。
  // combat-log.json 里没有「谁是玩家」的显式字段，所以队伍顺序优先进 .pb，
  // 没有 .pb 才用 inferTeam() 从日志反推。

  function pbInfo(buffer, core, names) {
    var out = { actors: [], bangbooId: null, score: null };
    if (!buffer || !core) return out;
    var fr = null;
    try {
      fr = core.getFightResult(core.decodeProtobuf(buffer));
    } catch (e) {
      return out;
    }
    if (!fr || !Object.keys(fr).length) return out;

    var score = core.unwrapPbValue(core.pbField(fr, 27));
    if (typeof score === "number" && score > 0) out.score = score;

    var det = core.unwrapPbValue(core.pbField(fr, 6)) || {};
    var avField = det[7] != null ? det[7] : det["7"];
    var arr = Array.isArray(avField) ? avField : avField != null ? [avField] : [];
    arr.forEach(function (v) {
      var o = core.unwrapPbValue(v) || {};
      var id = Number(o[1] != null ? o[1] : o["1"]);
      if (!id) return;
      var rec = names && names.lookupId(id);
      out.actors.push({ id: id, agent_name: rec ? rec.en : "Agent_" + id });
    });

    var bbField = det[14] != null ? det[14] : det["14"];
    var bb = Array.isArray(bbField) ? bbField[0] : bbField;
    if (bb) {
      var o2 = core.unwrapPbValue(bb) || {};
      var id2 = Number(o2[1] != null ? o2[1] : o2["1"]);
      if (id2) out.bangbooId = id2;
    }
    return out;
  }

  /**
   * 只给 combat-log.json 时反推我方：
   *   - 作为 target 远多于 attacker 的 → 敌人
   *   - 名字在 bangboo 表里的 → 邦布
   * 返回按伤害降序的 {team, bangboo}
   */
  function inferTeam(log, core, bangbooTable) {
    var rows = core.combatLogModelRows(log);
    var asAtt = {}, asTgt = {}, dmg = {};
    rows.forEach(function (r) {
      var a = r && r.attacker != null ? String(r.attacker) : "";
      var t = r && r.target != null ? String(r.target) : "";
      if (a) {
        asAtt[a] = (asAtt[a] || 0) + 1;
        dmg[a] = (dmg[a] || 0) + num(r.damage);
      }
      if (t) asTgt[t] = (asTgt[t] || 0) + 1;
    });
    var bbSet = {};
    Object.keys(bangbooTable || {}).forEach(function (k) {
      bbSet[String(bangbooTable[k]).toLowerCase()] = true;
    });

    var team = [], bangboo = [];
    Object.keys(asAtt)
      .sort(function (a, b) { return (dmg[b] || 0) - (dmg[a] || 0); })
      .forEach(function (name) {
        var att = asAtt[name] || 0;
        var tgt = asTgt[name] || 0;
        if (tgt > att * 3 && tgt > 10) return; // 敌人打自己
        var cn = core.canonicalizeAgentName ? core.canonicalizeAgentName(name) : name;
        if (bbSet[name.toLowerCase()] || bbSet[String(cn).toLowerCase()]) bangboo.push(name);
        else team.push(name);
      });
    return { team: team, bangboo: bangboo };
  }

  // ---------------------------------------------------------------- 角色配色 / 分类

  function isAnomalyCategory(r) {
    var c = String((r && r.category) || "");
    return ["Burn", "Shock", "Corruption", "Shatter", "Assault", "Windswept", "Vortex", "Disorder", "Abloom", "Anomaly"].indexOf(c) >= 0;
  }

  function isBangboo(name, model, opts) {
    if (opts && opts.bangbooName && name === opts.bangbooName) return true;
    var t = (model.totals || {})[name];
    if (t && t.isBangboo) return true;
    // 邦布没有技能分类里的「EX/连携」，且往往单独一组：靠 skillRows 判断
    var rows = (model.skillRows || []).filter(function (r) { return r.agent === name; });
    if (!rows.length) return false;
    return rows.every(function (r) { return r.category === "Bangboo"; });
  }

  function sectionTitle(ctx, x, y, title, sub, W) {
    ctx.fillStyle = THEME.acc;
    ctx.font = "700 20px " + FONT;
    ctx.fillText(title, x, y + 12);
    var w = ctx.measureText(title).width;
    ctx.fillStyle = THEME.dim;
    ctx.font = "500 14px " + FONT;
    ctx.fillText(sub, x + w + 16, y + 13);
    ctx.strokeStyle = THEME.line;
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(x, y + 30);
    ctx.lineTo(W - L.pad, y + 30);
    ctx.stroke();
    return y + 40;
  }

  /** E 图：累计伤害曲线 + 失衡窗口阴影 + 每段集中度标注 */
  function drawEChat(ctx, x, y, w, h, model, windows, totalDamage) {
    var padL = 78, padR = 20, padT = 14, padB = 30;
    var plotW = w - padL - padR;
    var plotH = h - padT - padB;

    var rows = (model.rows || []).filter(function (r) { return r.attacker && !r.enemy; });
    var pts = (model.totalDmgSeries || []).filter(function (p) { return isFinite(num(p.x)) && isFinite(num(p.y)); });
    if (!pts.length && rows.length) {
      var acc = 0;
      pts = rows.map(function (r) { acc += num(r.damage); return { x: num(r.timeSec), y: acc }; });
    }
    var tMax = Math.max(num(model.durationSec) || 0, pts.length ? num(pts[pts.length - 1].x) : 0, 1);
    var dMax = Math.max(totalDamage, pts.length ? num(pts[pts.length - 1].y) : 0, 1);

    // 底板
    ctx.fillStyle = THEME.panel;
    roundRect(ctx, x, y, w, h, 10);
    ctx.fill();
    ctx.strokeStyle = THEME.line;
    ctx.lineWidth = 1;
    ctx.stroke();

    var px = function (t) { return x + padL + (t / tMax) * plotW; };
    var py = function (d) { return y + padT + plotH - (d / dMax) * plotH; };

    // 网格 + 轴标签
    ctx.strokeStyle = THEME.line;
    ctx.lineWidth = 1;
    ctx.font = "500 12px " + MONO;
    ctx.fillStyle = THEME.dim;
    ctx.textAlign = "right";
    for (var i = 0; i <= 4; i++) {
      var d = (dMax / 4) * i;
      var gy = py(d);
      ctx.beginPath();
      ctx.moveTo(x + padL, gy);
      ctx.lineTo(x + padL + plotW, gy);
      ctx.stroke();
      ctx.fillText(fmtDmg(d), x + padL - 10, gy);
    }
    ctx.textAlign = "center";
    for (var j = 0; j <= 6; j++) {
      var t = (tMax / 6) * j;
      ctx.fillText(t.toFixed(0) + "s", px(t), y + h - padB + 16);
    }
    ctx.textAlign = "left";

    // 失衡窗口阴影
    var lastLabelEnd = -1;
    windows.forEach(function (wd) {
      var a = Math.max(0, num(wd.start));
      var b = Math.min(tMax, num(wd.end));
      if (b <= a) return;
      ctx.fillStyle = "rgba(241,217,0,0.14)";
      ctx.fillRect(px(a), y + padT, Math.max(1, px(b) - px(a)), plotH);

      // 每段失衡内的伤害集中度（窄窗口 / 会和上一个标注重叠的就不标，避免标签打架）
      var inside = 0, all = 0;
      (model.rows || []).forEach(function (r) {
        var dmg = num(r.damage);
        if (!dmg) return;
        all += dmg;
        var tt = num(r.timeSec);
        if (tt >= a && tt <= b) inside += dmg;
      });
      if (all <= 0) return;
      var pct = (inside / all) * 100;
      var label = pct.toFixed(1) + "%";
      var cx = (px(a) + px(b)) / 2;
      ctx.font = "600 12px " + MONO;
      var halfW = ctx.measureText(label).width / 2;
      var span = px(b) - px(a);
      if (span < halfW * 2 + 8 || cx - halfW < lastLabelEnd + 8) return;
      ctx.fillStyle = "rgba(241,217,0,0.85)";
      ctx.textAlign = "center";
      ctx.fillText(label, cx, y + padT + 14);
      ctx.textAlign = "left";
      lastLabelEnd = cx + halfW;
    });

    // 累计伤害曲线
    if (pts.length) {
      ctx.strokeStyle = "#4ecdc4";
      ctx.lineWidth = 2.2;
      ctx.beginPath();
      pts.forEach(function (p, k) {
        var X = px(num(p.x)), Y = py(num(p.y));
        if (k === 0) ctx.moveTo(X, Y);
        else ctx.lineTo(X, Y);
      });
      ctx.stroke();

      // 末端标注
      var last = pts[pts.length - 1];
      ctx.fillStyle = "#4ecdc4";
      ctx.beginPath();
      ctx.arc(px(num(last.x)), py(num(last.y)), 4, 0, Math.PI * 2);
      ctx.fill();
    }

    ctx.fillStyle = THEME.dim;
    ctx.font = "500 12px " + FONT;
    ctx.fillText("阴影内的百分比 = 该失衡窗口吃掉的伤害占全场比例", x + padL + 6, y + padT + 16);
  }

  // ---------------------------------------------------------------- 导出

  var API = {
    draw: draw,
    measure: measure,
    deriveByAgent: deriveByAgent,
    deriveSources: deriveSources,
    enemyNames: enemyNames,
    pbInfo: pbInfo,
    inferTeam: inferTeam,
    fmtDmg: fmtDmg,
    fmtInt: fmtInt,
    fmtPct: fmtPct,
    clip: clip,
    agentColor: agentColor,
    AGENT_COLORS: AGENT_COLORS,
    THEME: THEME,
    L: L,
    isAnomalyCategory: isAnomalyCategory,
  };

  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (g) g.ZZZBattleCard = API;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
