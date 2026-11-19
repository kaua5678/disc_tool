# 交接提示词：把「战绩分析」拆成独立项目

> 复制本文件全文给接手的 agent 作为首条消息。里面已经包含所有必须知道的背景、路径、
> 数据格式坑和已验证的代码。**不要凭印象重写解析器** —— 有现成的、对齐过官方口径的实现。

---

## 你的任务

把「绝区零（ZZZ）私服战斗日志分析」做成一个**独立项目**：吃 `combat-log.json`（每场一份），
输出可读的分析结果（图 / 表 / 报告）。原来的宿主是配装工具 `F:\zzz_upgrade\disc_tool`，
分析逻辑散在里面（`analytics/`），现在要拆出来单独演进。

**新项目位置自定**（建议 `F:\zzz_upgrade\zzz-combat-analysis` 或 GitHub 新仓库）。
**不要动** `F:\zzz_upgrade\disc_tool`（那是用户的配装工具，正在用）。

---

## 1. 数据在哪

```
F:\3.2\Combat Logs\<YYYY-MM-DD>\Battle <n>\combat-log.json    ← 主数据（每场 1.5~3 MB）
                                        \combat-log.xlsx      ← 同一数据的表格版
                                        \card.png             ← 已出好的战绩卡（参考成品）
                                        \endbattle_<n>.pb     ← 游戏结算包（部分场次有）
F:\3.2\Combat Logs\.diagnostics\<会话>\battle <n>\hits.tsv    ← 原料（一般不用碰）
```

**当前数据量**：22 份 `combat-log.json`，合计 **41.7 MB**，覆盖 2026-11-10 ~ 11-13。
**只读，不要写这些目录。**

另外有一份已经写好的数据说明：`F:\3.2\Combat Logs\COMBAT-LOG-README.md`（面向 agent 的）。
本提示词是它的超集，冲突时以本提示词为准。

---

## 2. ★ 最重要的坑：表是「列式 + 字典化」的

```json
"hits": {
  "columns": ["time_s", "attacker", "target", "skill_id", "ability", ...],   // 153 列
  "values":  { "attacker": ["Sunbringer","Roxy",...], "skill_id": [...] },   // 字符串列字典化
  "rows":    [ [1.312, 0, 0, 0, 0, ..., 12520], ... ]                        // 每行一次命中
}
```

**`rows` 里的字符串列存的是 `values[列名]` 数组的下标，不是字符串。**
直接 `row[1]` 会拿到 `0`，不是 `"Sunbringer"`。

唯一正确的读法（**所有表都适用**：`hits` / `buffSpans` / `hitsTaken` / `switchIns` / …）：

```python
def cell(row, cols_idx, col, vals):
    v = row[cols_idx[col]]
    if isinstance(v, int) and col in vals:      # ← 这个判断不能省
        s = vals[col]
        return s[v] if 0 <= v < len(s) else v
    return v
```

⚠ 另一个坑：`isinstance(True, int)` 在 Python 里是 `True`。布尔列（`crit` / `during_stun`）
不受影响（它们不在 `values` 里），但写通用函数时注意别把 bool 当成「字符串下标」。

---

## 3. ★ 不要自己写解析器：有现成的、对齐过官方的实现

`F:\zzz_upgrade\disc_tool\analytics\combatlog_core.js`（20 KB）是从
**`zzz.analytics.moe` 的线上 bundle 里原样抽出来的**（函数体一个字符没改，有 SHA1 校验脚本）。
口径和排行榜完全一致，**别重写**。

```js
const core = require("F:/zzz_upgrade/disc_tool/analytics/combatlog_core.js");

const model = core.buildCombatDetailModel(combatLog, {
  actors: [{ agent_name: "Sunbringer" }, { agent_name: "Roxy" }, { agent_name: "Robin" }],
  bangboo: { name: "Bangboo_CharleySolider" },
});
```

### ★★ `actors` 必传，否则**全空**（实测踩到）

```js
// 不传 actors：
buildCombatDetailModel(j, { actors: [], bangboo: { name: "x" } })
//   → agentOrder: []   totals: {}   totalDamage: 0     ← 静默返回空，不报错！
```

**这个坑极其危险**：不报错、不抛异常，只是所有数字变成 0，很容易误以为「解析器坏了」。
`actors` 要传**完整的我方名单**（含所有角色，不能漏人，邦布可以只给 name）。

如何自动拿到 actors？先手工从 `hits` 表推（见 §5.2 队伍识别），再喂进去。
或者抄 `analytics/make_card.mjs` 里现成的 `inferTeam()` 实现。

// model 的键：
//   enemy           { fought, dealt, documented:{totalHp,daze,def,...}, state }
//   rows            逐条命中（已解码成普通对象，153 个字段全展开成具名属性）
//   dealt           我方造成的命中
//   agentOrder      ["Sunbringer", ...]
//   totals          { Sunbringer: {damage,daze,hits,crit,energy,decibels,stunDamage}, ... }
//   categoryByAgent { Sunbringer: { "Basic Attack": {hits,damage,daze}, ... } }
//   categoryDaze    ...
//   skillRows       [{agent,ability,skillId,skillIdNum,category,hits,damage,daze}]  ← 「哪个招式打了多少」
//   stunWindows     [{start,end}]  ← 失衡窗口（E 图的数据）
//   stunSeconds     71.293
//   anomalyRows / anomalyDamage
//   durationSec     180
//   totalDamage     718729610
//   cut / dmgSeries / dazeSeries / totalDmgSeries / totalDazeSeries   ← 时间轴曲线
```

其它导出：`canonicalizeAgentName` / `getFightResult` / `decodeProtobuf` / `findDocumentedEnemy`
/ `COMBAT_LOG_ANOMALY_NAMES` / `AGENT_NAME_ALIASES`。

### 对账（必须守住）

- **C 图**：`model.rows` 按角色分段求和 == `model.totals[agent].damage`，误差 < 0.01%
- **D 图**：`skillRows` 求和 == `model.totalDamage`，**误差应为 0**

实测 15 场全部 0 误差。如果新数据对不上，说明解析路径错了，别硬编码修正。

---

## 4. 现成的产物（可以直接复用 / 抄）

| 文件 | 作用 |
|---|---|
| `analytics/battlecard.js`（29KB） | 纯 canvas 画 C/D/E 三图，无依赖 |
| `analytics/make_card.mjs`（20KB） | 命令行出 PNG：`node make_card.mjs --dir "<战斗目录>" --out x.png` |
| `analytics/pb_card.js`（12KB） | 只有 `.pb` 时的降级版（C+D 图，无 E 图） |
| `analytics/zh_terms.js`（214KB） | 技能中英对照表（自动生成） |
| `analytics/agent_names.js`（25KB） | 角色英文名 ↔ id ↔ 中文名 |
| `analytics/bangboos.json` | 邦布名表 |

**画图逻辑别重写**（`battlecard.js` 是调过版的，measure/draw 分离、无 NaN）。
如果要换图表库（ECharts / D3 / matplotlib），至少先保证同样的三张图能出来再替换。

---

## 5. 关键领域知识（血泪教训）

### 5.1 「哪个招式打了多少」= 按 `ability` 分组求和 `damage`

```python
import collections
by_skill = collections.Counter()
for r in rows:
    d = cell(r, "damage")
    if isinstance(d, (int, float)) and d > 0:
        by_skill[cell(r, "ability")] += d
```

`ability` 是**游戏内英文招式名**（`"EX Special Attack: Night Blaze - Dawnborn (Modified)"`），
可以直接展示。中文名查 `zh_terms.js`。

### 5.2 队伍识别（**踩过，别搞错**）

`combat-log.json` **没有「谁是玩家」字段**。可靠顺序：

1. `target` 出现次数最多的那个 = **敌人**
2. `attacker` 里排除敌人 = 我方（角色 + 邦布）
3. 邦布靠名字认（`Bangboo_*` 前缀，或查 `bangboos.json`）

⚠ **错误做法**：直接拿 `attacker` 的 Counter 当队伍 —— 敌人也会作为 attacker 出现
（它打自己的时候、或者被反弹），会把 `Monster_Transgressor` 当成队员。
**必须先算 `target` 找出敌人再排除。**

### 5.3 三种场次，数字不可横向比

| 类型 | 识别方法 | 特点 |
|---|---|---|
| **打桩场**（Free Training） | 敌人是 `Newborn Dead End Butcher` 且**没有任何 `BossFight*` buff** | 无抗性无 buff，伤害虚高（实测 7.8 亿） |
| **危局强袭战** | `buffSpans` 里有 `BossFight<编号>_*` | 有抗性 + 关卡增益（实测 5.6 亿） |
| **中途退出** | `hits` 很少、无结算 pb | 数据仍完整，但没结算 |

**报告里必须标出场次类型**，否则用户会误以为「打桩 7.8 亿 > 危局 5.6 亿 = 变强了」。

### 5.4 关卡 buff 能看，期数看不到

- **关卡 buff** ✅：`buffSpans` 里筛 `BossFight\d+` / `Abyss_BossFight\d+`
  - `columns: [buff, holder, stat, start_s, end_s, refreshes, stacks]`
  - 名字格式 `<关卡><来源>_<效果>`，如 `BossFight51_Buff_01_SharpCriticalBuff`
  - **具体数值**在 `hits.attacker_stat_sources`（字符串里带 `+ BossFight51_Buff_01_SharpCriticalBuff 0.4`）
- **期数（zone_id）** ❌：日志里**完全没有**。`battle` 只有 `"2026-11-13 Battle 3"`。
  只能按敌人名去 `F:\zzz_upgrade\disc_tool\hadal.py` 的 `zones_by_entrance()` 反查，
  但会得到 2~7 个候选，**无法唯一确定**。
  → 想准确必须改服务端落盘 `zone_id`（尚未做）。

细节见 `F:\zzz_upgrade\disc_tool\docs\battle-stage-buffs.md`。

### 5.5 时间基准

`durationSec` **不是固定 180**，是日志里的实际值（打桩场常是 180，计时用尽的危局场是 177~178，
中途退出可能只有 88）。**直接用它，别假设。**

```js
json.durationSeconds   // 177.9
model.durationSec      // 177.9（原样带过来）
```

「站点口径 DPS」= `totalDamage / 180`（固定 180，和 `durationSec` 无关）——
这是排行榜的算法，不是实测 DPS。自己算 DPS 时想清楚用哪个：

| 口径 | 公式 |
|---|---|
| 站点口径（可比排行榜） | `totalDamage / 180` |
| 实测口径 | `totalDamage / durationSec` |

`clock: "countdown-inferred"` 表示 `time_s` 是**推断的倒计时**（从 timescale + 资源回复反推），
不是游戏计时器读出来的。所以 `time_s` 的绝对值有 ~1.5s 误差，但相对关系准确。

### 5.6 中文名两层映射

- `analytics/agent_names.js`：`Sunbringer → 1601 → 挽昼`（角色）
- `analytics/zh_terms.js`：技能英文 → 中文（778 条 + 整串 2287 条）

⚠ **技能中文名以 `sub_skills` 为准，不要用 `terms.skills`** —— 后者和游戏 action_id 错位
（实测 sub 对 36/46，skills 只对 3/24）。`zh_terms.js` 生成时已经处理过。

---

## 6. 建议的项目结构

```
zzz-combat-analysis/
  core/
    combatlog_core.js        # 从 disc_tool/analytics 复制（保持原样，别改）
    agent_names.js  bangboos.json  zh_terms.js
  cli/
    analyze.mjs              # node analyze.mjs "<日志目录>" --out report/
  report/
    card.mjs                 # 三图渲染（可参考 battlecard.js）
  tests/
    reconcile.test.mjs       # 对账：C 图 / D 图误差为 0（15 场全过才算绿）
    parse.test.mjs           # 列式解码、队伍识别、场次类型判定
```

**最小可用（MVP）建议先做**：

1. `analyze.mjs` 读一个目录 → 输出 JSON 摘要（每场：队伍/敌人/总伤/时长/招式 Top10/失衡占比/场次类型）
2. 对账测试（拿现成 22 份日志跑，必须全绿）
3. 再考虑画图 / Web UI / 多人对比

---

## 7. 必须先建立的回归基线

接手第一件事：**跑通对账**。

```bash
# 用现成的 22 份日志建基线：每场的 totalDamage / skillRows 求和 / C 图分段和
# 三者关系固定为「误差 0」。任何改动后重跑，数字漂了就是回归。
```

参考实现：`F:\zzz_upgrade\disc_tool\analytics\test_card_logic.mjs`（27 条纯 Node 测试）
和 `test_battlecard.mjs`（42 条真浏览器）。可以抄它的断言思路。

**已知的 15 场基线数字**（2026-11-10 ~ 11-13）：

```
11-10 B1  242,102,762   挽昼/洛克茜      危局(BossFight51)
11-10 B7   54,515,531   挽昼/洛克茜      打桩
11-10 B9  230,464,122   卡芙卡/南宫羽    危局(02/49/53)
11-11 B1  175,092,186   卡芙卡/南宫羽/柚叶  打桩
11-11 B2  184,742,489   卡芙卡/南宫羽    打桩
11-12 B1  558,272,607   挽昼队           危局(45/51)
11-12 B2  606,563,211   挽昼队           危局(44/48/52)
11-12 B3  186,686,446   卡芙卡/南宫羽/柚叶  打桩
11-12 B4  255,512,730   卡芙卡/南宫羽    危局(48/51/53)
11-12 B5  218,028,718   卡芙卡/薇薇安    危局(48/51/53)
11-12 B6  183,766,827   卡芙卡           危局(02/49/53)
11-12 B7  132,899,065   挽昼/洛克茜      打桩
11-13 B1  627,356,997   挽昼队           打桩
11-13 B2  781,764,696   挽昼队           打桩  ← 最高
11-13 B3  762,775,204   挽昼队           打桩
```

---

## 8. 用户在意什么（从历史对话提炼）

1. **招式级明细** —— 「哪些招式打了多少」是核心需求，不是总分
2. **对账可信** —— 数字必须能和游戏结算对上（这就是为什么用官方同款解析器）
3. **可交接** —— 希望「告诉另一个 agent 数据在哪 + 读取规则，他就能懂」
   → 所以文档要写到「可执行」的程度，不能只有概念
4. **轻量传输** —— 原始 `combat-log.json` 压缩后只有 **12.4%**（2.13MB → 223KB），
   比传 PNG（600KB，压不动）更划算。分享用日志，不要用图
5. **别乱编数据** —— 拿不到就明说（比如期数），不要猜

---

## 9. 可以问原项目作者（用户）什么

- 新项目放哪 / 要不要发 GitHub
- 想要 CLI、Web UI、还是桌面应用
- 要不要做「多人战绩对比 / 战队汇总」
- 是否要接 `zzz.analytics.moe` 的上传（需要视频链接 + 人工审核，且私服 pb 通常不完整）

---

## 10. 绝对不要做的事

- ❌ 不要改 `F:\zzz_upgrade\disc_tool`（用户正在用的配装工具）
- ❌ 不要改 `F:\3.2\Combat Logs` 下任何文件（只读）
- ❌ 不要重写 `combatlog_core.js`（口径会漂，对账立刻不过）
- ❌ 不要把 `attacker` Counter 直接当队伍（敌人会混进来）
- ❌ 不要横向比较打桩场和危局场的伤害
- ❌ 不要编造期数 / 不要根据 buff 名字猜数值（数值在 `attacker_stat_sources` 里）
- ❌ 不要在没跑对账的情况下宣称「分析正确」
