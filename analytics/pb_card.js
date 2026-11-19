/* =============================================================================
 * pb_card.js — 只有 endbattle.pb 时也能出卡（不依赖 combat-log.json）
 *
 * 为什么需要它：combat-log.json 是**第三方日志 mod** 的产物（站点自己也说
 * 「We upgraded our log tool」，它只是接收上传），私服这边没有那个 mod。
 * 但 `endbattle_*.pb` 是**游戏本体的结算请求**，remielle 每场都能拿到，
 * 里面已经有：角色列表 / 每个技能的伤害 / 每个异常的具体伤害 / 邦布伤害 / 评分。
 *
 * 能做到（= C 图 + D 图的降级版）：
 *   · 角色伤害占比（含直伤 vs 异常）
 *   · 每个技能的伤害排行（技能名用站点的 sub_skills / zh 词典翻）
 *   · 邦布 / 召唤物伤害
 *   · 结算评分、队伍顺序
 * 做不到（必须 combat-log.json）：
 *   · 时间轴（E 图：失衡窗口 / 累计伤害曲线）—— pb 里没有逐条命中时间
 *   · 单次命中的暴击/失衡归属、命中数
 * 所以：有 combat-log.json 就用完整版（combatlog_core），只有 .pb 就用这个降级版。
 * 两者口径对齐：pb 的 avatar[7] 总伤害 == Σ(技能) + Σ(异常)，本文件用后者重组。
 * ========================================================================== */
(function (g) {
  "use strict";

  function num(v) {
    var n = Number(v);
    return isFinite(n) ? n : 0;
  }

  /** 站点 EXACT_ANOMALY_MAP 的近似：999000+ 段是异常，按 action_id 取名 */
  function anomalyName(actionId, T) {
    var id = Number(actionId);
    // 999xxx = 异常（元素伤害），站点用 action_id - 999000 再查表
    var base = id >= 999000 && id < 1e6 ? String(id - 999000) : String(id);
    if (T && T.names && T.names[base]) return T.names[base];
    return "";
  }

  /**
   * 从 endbattle.pb 的 FightResult 抽出可画卡的数据。
   * @param {object} fightResult  core.getFightResult(pb) 的结果
   * @param {object} core         analytics/combatlog_core.js
   * @param {object} names        analytics/agent_names.js
   * @param {object} zh           analytics/zh_terms.js（可选）
   */
  /**
   * 把 FightResult 归一化成「旧的 detail 结构」（里面 field7 = 角色列表）。
   *
   * ★ 为什么（2026-11-01 踩到）：这个文件最早是按 3.4.0/3.4.1 的布局写的 ——
   *   那时逐角色明细在 `FightResult.field6`，角色列表在 `detail.field7`，
   *   每个角色的技能在 `.field14`、异常在 `.field29`。
   *   但 **3.4.2 换了布局**：逐角色明细挪到 `FightResult.field40`
   *   （`battle_data_record` → `field1` = avatar_member_list），
   *   而 `field6` 变成了另一个可选 message（客户端这次根本没填）。
   *
   *   症状：我们自己落盘的 pb 只有 66 字节，卡上「队伍空 / 总伤 0」，
   *   而服务端日志里明明有 98.88% 这种数据 —— 数据没丢，是**读错字段**了。
   *
   *   这里做兼容：优先旧布局（field6.field7），没有就退到新布局（field40.field1）。
   */
  function normalizeDetail(fr, core) {
    // 旧布局：field6 → field7（角色列表）
    var oldDet = core.unwrapPbValue(core.pbField(fr, 6)) || {};
    var oldAv = oldDet[7] != null ? oldDet[7] : oldDet["7"];
    if (oldAv) {
      return { det: oldDet, avatars: Array.isArray(oldAv) ? oldAv : [oldAv], layout: "3.4.1" };
    }

    // 新布局（3.4.2）：field40 = battle_data_record，field1 = avatar_member_list
    var bdr = core.unwrapPbValue(core.pbField(fr, 40)) || {};
    var newAv = bdr[1] != null ? bdr[1] : bdr["1"];
    var arr = newAv == null ? [] : (Array.isArray(newAv) ? newAv : [newAv]);
    return { det: bdr, avatars: arr, layout: "3.4.2" };
  }

  /** 新布局的成员字段号（BattleRecordMemberData，凭实测注释）：
   *   1 = avatar_id, 3 = damage(×100), 4 = stun(×100), 5 = anomaly(×100),
   *   6 = recover(×100), 7 = shield(×100) */
  var NEW_MEMBER = {
    id: 1, damage: 3, daze: 4, anomaly: 5, heal: 6, shield: 7,
  };

  function buildFromPb(fightResult, core, names, zh) {
    var fr = fightResult || {};
    var norm = normalizeDetail(fr, core);
    var det = norm.det;
    var avatars = norm.avatars;

    var score = core.unwrapPbValue(core.pbField(fr, 27));
    score = typeof score === "number" && score > 0 ? score : null;

    var agents = [];
    var skillRows = [];
    var agentOrder = [];
    var totals = {};
    var totalDamage = 0;
    var isNewLayout = norm.layout === "3.4.2";

    avatars.forEach(function (raw) {
      var o = core.unwrapPbValue(raw) || {};
      var id = Number(o[1] != null ? o[1] : o["1"]);
      if (!id) return;
      var rec = names && names.lookupId ? names.lookupId(id) : null;
      var en = rec ? rec.en : "Agent_" + id;
      agentOrder.push(en);

      var direct = 0, anomaly = 0;

      if (isNewLayout) {
        // 新布局：没有逐技能明细，只有百分比（×100）→ 反推一个「伤害占比」量
        var pctDmg = num(o[NEW_MEMBER.damage]) / 100;
        var pctDaze = num(o[NEW_MEMBER.daze]) / 100;
        var pctAnom = num(o[NEW_MEMBER.anomaly]) / 100;
        totalDamage += 1;              // 占位：下面统一按百分比换算
        totals[en] = {
          agent: en,
          damage: pctDmg,              // 这里先存百分比，最后统一归一化成"份额"
          direct: pctDmg, anomaly: 0,
          daze_pct: pctDaze, anomaly_pct: pctAnom,
          heal_pct: num(o[NEW_MEMBER.heal]) / 100,
          shield_pct: num(o[NEW_MEMBER.shield]) / 100,
          hits: 0, crit: 0, energy: 0, decibels: 0, stunDamage: 0,
          percentOnly: true,
        };
        agents.push(en);
        return;
      }

      // field 14：技能伤害 [{1: actionId, 2: damage}]
      var sk = o[14] != null ? o[14] : o["14"];
      var skArr = Array.isArray(sk) ? sk : sk != null ? [sk] : [];
      skArr.forEach(function (x) {
        var y = core.unwrapPbValue(x) || {};
        var aid = Number(y[1] != null ? y[1] : y["1"]);
        var dmg = num(y[2] != null ? y[2] : y["2"]);
        if (!(dmg > 0)) return;
        direct += dmg;
        // 名字/分类以 skillInfo 为准（sub_skills 的 action_id → 英文名 → 官方中文名 + 从名字前缀推分类）
        var info = zh && zh.skillInfo ? zh.skillInfo(aid) : { zh: "", en: "", cat: "" };
        var label = info.zh || info.en || "技能 " + aid;
        var cat = info.cat || "";
        skillRows.push({
          agent: en, ability: label, category: cat, catZh: info.catZh || "",
          hits: 0, damage: dmg, daze: 0, skillId: String(aid), isAnomaly: false,
        });
      });

      // field 29：异常伤害 [{1: 类型, 3: damage}]
      var an = o[29] != null ? o[29] : o["29"];
      var anArr = Array.isArray(an) ? an : an != null ? [an] : [];
      anArr.forEach(function (x) {
        var y = core.unwrapPbValue(x) || {};
        var tid = Number(y[1] != null ? y[1] : y["1"]);
        var dmg = num(y[3] != null ? y[3] : y["3"]);
        if (!(dmg > 0)) return;
        anomaly += dmg;
        var label = (zh && zh.term ? zh.term(anomalyName(tid, zh)) : "") || "异常 " + tid;
        if (!label || label === "异常 " + tid) {
          // 999000+ 段的低 3 位 = 异常类型 id，站点有表；查不到就用「异常」
          label = (zh && zh.names && zh.names[String(tid)]) || "异常";
        }
        skillRows.push({
          agent: en, ability: label, category: "Anomaly", hits: 0,
          damage: dmg, daze: 0, skillId: "anomaly", isAnomaly: true,
        });
      });

      var declared = num(o[7] != null ? o[7] : o["7"]);
      var sum = direct + anomaly;
      // 自检：pb 自己的总伤害必须等于「技能 + 异常」之和。
      // 不相等说明字段结构变了（游戏版本更新），此时以 declared 为准并记一笔。
      var mismatch = declared > 0 && Math.abs(sum - declared) > 1 ? declared - sum : 0;
      if (mismatch !== 0 && declared > 0) {
        // 兜底：差额单独列一条，保证 C 图总量 == 官方声明的总伤害
        if (mismatch > 0) {
          direct += mismatch;
          skillRows.push({
            agent: en, ability: (zh && zh.term ? zh.term("Other") : "其他") + "（未归类）",
            category: "Other", hits: 0, damage: mismatch, daze: 0, skillId: "", isAnomaly: false,
          });
        }
      }

      var total = declared > 0 ? declared : sum;
      totalDamage += total;
      totals[en] = {
        agent: en, damage: total, direct: direct, anomaly: anomaly,
        hits: 0, crit: 0, energy: 0, decibels: 0, stunDamage: 0,
        pbDeclared: declared, pbMismatch: mismatch,
      };
      agents.push(en);
    });

    // 邦布（旧布局 detail.field14；新布局没有邦布明细）
    var bbField = isNewLayout ? null : (det[14] != null ? det[14] : det["14"]);
    var bbs = Array.isArray(bbField) ? bbField : bbField != null ? [bbField] : [];
    bbs.forEach(function (raw) {
      var o = core.unwrapPbValue(raw) || {};
      var bid = Number(o[1] != null ? o[1] : o["1"]);
      if (!bid) return;
      var name = (names && names.bangboos && names.bangboos[String(bid)]) || "";
      if (!name) name = "Bangboo_" + bid;

      var dmg = 0;
      // 有子技能就用子技能求和，否则用 field 3 的总量
      var sub = o[7] != null ? o[7] : o["7"];
      var subArr = Array.isArray(sub) ? sub : sub != null ? [sub] : [];
      subArr.forEach(function (x) {
        var y = core.unwrapPbValue(x) || {};
        dmg += num(y[2] != null ? y[2] : y["2"]);
      });
      if (!dmg) dmg = num(o[3] != null ? o[3] : o["3"]);
      if (!(dmg > 0)) return;

      agentOrder.push(name);
      agents.push(name);
      totals[name] = {
        agent: name, damage: dmg, direct: dmg, anomaly: 0,
        hits: 0, crit: 0, energy: 0, decibels: 0, stunDamage: 0, isBangboo: true,
      };
      totalDamage += dmg;
      skillRows.push({
        agent: name, ability: name + " 邦布技能", category: "Bangboo",
        hits: 0, damage: dmg, daze: 0, skillId: "", isAnomaly: false,
      });
    });

    // ★ 新布局（3.4.2）只有百分比、没有绝对伤害。
    //   为了让 C 图（角色占比）能画，把「百分比」换算成"份额"：
    //   totalDamage 固定按 100 算，每个角色 damage = 其伤害百分比。
    //   这样占比是对的（图上的长度就是真实占比），但**绝对伤害数字不可信**，
    //   所以模型上打 `percentOnly` 标记，前端要显示成百分而不是"多少万"。
    if (isNewLayout) {
      var sumPct = 0;
      agents.forEach(function (a) {
        var t = totals[a];
        if (!t || t.isBangboo) return;
        sumPct += num(t.damage);
      });
      totalDamage = sumPct > 0 ? 100 : 0;
      agents.forEach(function (a) {
        var t = totals[a];
        if (!t || t.isBangboo) return;
        // 归一化到 100 份额，保证加总 = 100
        t.damage = sumPct > 0 ? (num(t.damage) / sumPct) * 100 : 0;
        t.direct = t.damage;
        t.anomaly = 0;
      });
    }

    skillRows.sort(function (a, b) { return b.damage - a.damage; });

    var model = {
      rows: [],                 // pb 没有逐条命中 → 空数组（E 图自然不画）
      dealt: [],
      agentOrder: agentOrder,
      totals: totals,
      categoryByAgent: {},
      skillRows: skillRows,
      stunWindows: [],
      anomalyDamage: agents.reduce(function (s, a) { return s + (totals[a].anomaly || 0); }, 0),
      durationSec: 0,           // pb 里没有可信时长 → 0，画卡时不计实测 DPS
      totalDamage: totalDamage,
      totalDmgSeries: [],
      dazeSeries: {},
      meta: {
        gameVersion: "", hitCount: 0,
        source: "endbattle.pb",
        layout: norm.layout,
      },
      enemy: null,
      pbOnly: true,
      // ★ 3.4.2 只给百分比、没有逐技能明细 → C 图能画（占比真实），
      //   D 图（伤害来源）没有数据，绝对伤害数字也不可信。前端据此提示。
      percentOnly: isNewLayout,
    };
    return { model: model, score: score };
  }

  var API = { buildFromPb: buildFromPb };
  if (typeof module !== "undefined" && module.exports) module.exports = API;
  if (g) g.ZZZPbCard = API;
})(typeof globalThis !== "undefined" ? globalThis : typeof self !== "undefined" ? self : this);
