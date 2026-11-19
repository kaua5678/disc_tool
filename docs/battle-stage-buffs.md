# 期数 / 关卡 buff：能看什么、看不到什么

> 结论先说：**关卡 buff（BossFight 增益）能看，而且很细；「期数」看不了**，
> 因为私服里「期数」是服务端内存状态，游戏客户端不会把它写进战斗日志。

## 一、关卡 buff：能看 ✅

### 在哪

`combat-log.json` → **`buffSpans`** 表（每一次 buff 的起止），筛选名字里带
`BossFight<编号>` / `Abyss_BossFight<编号>` 的行。

### 结构

```json
"buffSpans": {
  "columns": ["buff", "holder", "stat", "start_s", "end_s", "refreshes", "stacks"],
  "rows": [["BossFight51_Buff_01_SharpCriticalBuff", 0, "SharpCritical", 0.83, null, 51, null], ...]
}
```

`buff` 列的名字格式是 `<关卡><来源>_<具体效果>`，例如：

```
BossFight51_Buff_01_SharpCriticalBuff    ← 51 号关卡的"关卡增益"，暴击相关
BossFight51_Buff_01_ArmorerBaseBuff      ← 同一关卡的第二种增益（护甲/防御型角色用）
BossFight51_Buff_01_Hard_BaseBuff        ← 困难难度版本
Abyss_BossFight51_EnvBuff_02             ← 环境/地形增益
BossFight53_Buff_02_EnemyDebuff          ← 挂在敌人身上的减益
```

### 实测：15 场里抓到的关卡编号

| 日期 | 场次 | 敌人 | 关卡编号 |
|---|---|---|---|
| 11-10 | B1 | Monster_Transgressor | **BossFight51** |
| 11-10 | B7 | Newborn Dead End Butcher | — |
| 11-10 | B9 | Typhon Destroyer | **BossFight02 / 49 / 53** |
| 11-11 | B1,B2 | Dead End Butcher | — |
| 11-12 | B1 | Kusarikku | **BossFight45 / 51** |
| 11-12 | B2 | Girtablullu | **BossFight44 / 48 / 52** |
| 11-12 | B3 | enemy (main) | — |
| 11-12 | B4,B5 | HollowVenger | **BossFight48 / 51 / 53** |
| 11-12 | B6 | Typhon Destroyer | **BossFight02 / 49 / 53** |
| 11-12 | B7 | Dead End Butcher | — |
| 11-13 | B1,B2,B3 | Dead End Butcher | — |

### ★ 重要发现：`—` 的那几场是「打桩场」

`Dead End Butcher`（死路屠夫，训练用的木桩）**一个 BossFight buff 都没有**。
结合 `zzz.analytics.moe/docs` 的定义：

> "Free Training Mode" is a specific Deadly Assault stage available in beta releases,
> used as a neutral testing ground. The enemy is a modified version of **Dead End Butcher**,
> having a notably increased HP pool, a linear Point Curve, **no Resistances or Weaknesses,
> no Stage Buffs, and no Boss Buffs.**

**完全对上**：11-13 那三场 7.6~7.8 亿的伤害，是在「无 buff、无抗性」的净环境里打的，
所以数字比带关卡 buff 的场次高很多（11-12 B1 只有 5.58 亿，但那场有 BossFight51 的增益
+ 敌人有抗性）。**这两个数字不能直接横向比。**

### 关卡 buff 的完整清单（全库 37 种）

```
Abyss_BossFight02_EnvBuff_02                          环境
Abyss_BossFight02_EnvBuff_02_IgnoreParryCost          环境：招架不耗资源
Abyss_BossFight02_EnvBuff_02_ParryDebuffStack...      环境：招架叠减益
Abyss_BossFight44_EnvScore_01                         计分规则
Abyss_BossFight45_EnvScore_01                         计分规则
Abyss_BossFight48_EnvBuff_01 / _Hard_01               环境
Abyss_BossFight48_EnvScore_01                         计分
Abyss_BossFight48_EnvScore_01_MultiParryScore...      计分：多段招架加分
Abyss_BossFight48_EnvScore_01_ReflectedBulletScore... 计分：反弹子弹加分
Abyss_BossFight49_EnvScore_01 / _ParryPartBreakScore  计分：招架破部位加分
Abyss_BossFight51_AnomalyOverride                     异常类型替换
Abyss_BossFight51_Buff_01                             关卡增益主条目
Abyss_BossFight51_EnvBuff_01_CreviceParryBuffStack    环境：缝隙招架
Abyss_BossFight51_EnvBuff_02 / _Hard_01               环境
Abyss_BossFight51_EnvScore_02                         计分
Abyss_BossFight52_AnomalyOverride                     异常替换
Abyss_BossFight52_Buff_01                             关卡增益
Abyss_BossFight53_Buff_02                             关卡增益
Abyss_BossFight_ResistBreakLevel_Modifier             抗性/韧性强弱
BossFight48_EnvBuff_01_Modifier                       环境生效体
BossFight51_02_AvatarRewardStack                      角色层数奖励
BossFight51_02_BossRewardStack                        敌人层数奖励
BossFight51_AbnormalCount_Modifier                    异常计数
BossFight51_AbnormalDamageTakenUp_Modifier            异常易伤
BossFight51_Buff_01_ArmorerBaseBuff                   关卡增益（护甲角色）
BossFight51_Buff_01_Hard_BaseBuff                     关卡增益（困难）
BossFight51_Buff_01_SharpCriticalBuff                 关卡增益（暴击）
BossFight51_NotStunned_Marker_Modifier                未失衡标记
BossFight52_Buff_01_ArmorerBaseBuff
BossFight52_Buff_01_RecoverRPModifier                 回复资源
BossFight52_Buff_01_StunDamageDebuff                  失衡易伤
BossFight52_Buff_01_TriggerCDModifier                 触发 CD
BossFight53_Buff_02_AnomalyBaseBuff                   异常基准
BossFight53_Buff_02_EnemyDebuff                       敌人减益
```

### 怎么读「这一场的关卡 buff 具体加了什么」

`buffSpans` 只给「什么时候挂着、挂多久、叠几层」，**不给数值**。
数值在 **`hits` 表的 `attacker_stat_sources` 列**里（字符串），例如：

```
CriticalDelta 0.72 (sum) = Suit_Ability_50434300 (default modifier) (Sunbringer) 0.119999997
                        + Weapon_Ability_14160 CriticalDeltaModifier (Sunbringer) 0.200000003
                        + BossFight51_Buff_01_SharpCriticalBuff (Sunbringer) 0.4
```

→ 这一场「关卡增益」给了 **+40% 暴击伤害**。这就是你要的「buff 选择」的实际效果。

## 二、期数：看不到 ❌

### 为什么

「期数」= 服务端 `CALENDAR.bin` 里 `entrance → zone_id` 的映射，是**服务端状态**。
`combat-log.json` 是客户端日志，字段里**没有任何 zone_id / season / period**：

```python
# 实测：combat-log.json 里搜 season/zone/stage/period 相关键，只有这些
zoneTagsAbout       ← 是"区域标签"（助战触发条件），不是期数
zoneTags / zoneTagsFields
```

`battle` 字段只有 `"2026-11-13 Battle 3"`（日期 + 局号）。

### 但能间接推：用敌人 + BossFight 编号

`hadal.zones_by_entrance()` 里有每个入口每期 zone 的**敌人名单**。例如：

| 你打的敌人 | 可能对应的 zone | 入口 |
|---|---|---|
| Monster_Transgressor | 690511 | boss_challenge_trial_1 |
| Typhon Destroyer | 69002 / 69004 / 69007 / 69008 / 69011 / 69018 / 69024 | trial_1 |
| Girtablullu | 69039 / 69040 / 690441 / 690521 / 6905211 | trial_1 / trial_2 |
| HollowVenger | 690481 / 690491 / 690511 / 690531 / 6905111 | trial_1 |

**只能缩到 2~7 个候选，不能唯一确定** —— 因为多个期的敌人组合会重叠。

### 现在磁盘里记录的值（`CALENDAR.bin`）

| 入口 | zone | 敌人 |
|---|---|---|
| free_training | 890011 | DurahanBoss |
| boss_challenge_trial_1 | 690511 | Transgressor, Mutant, HollowVenger |
| boss_challenge_trial_2 | 6905211 | Transgressor, Awakener, Girtablu |
| boss_challenge_trial_3 | 6905311 | Larval, TyphonDestroyer, HollowVenger |
| boss_challenge_adversity_1 | 690522 | GirReborn_HC |
| boss_challenge_adversity_2 | 6905121 | Larval_EX |
| boss_challenge_adversity_3 | 6905221 | GirReborn_HC |
| boss_challenge_adversity_4 | 6905321 | GirReborn_HC |

（`hadal.load_current()["disk"]`，注意键是 **int** 不是 str）

### 想要期数准确，只有两条路

1. **改期数时记录下来** —— 用工具的「危局期数」弹窗改，改完写个日志文件；
   或者每次开打前手动记一笔。
2. **改服务端** —— 让 `gamesv` 在 `StartHadalZoneBattleCsReq` 时把 `zone_id` 写进
   `logs/` 下一个 txt（和 `endbattle_<n>.pb` 同目录），logger 就能对上了。
   ⚠ 这需要改 `remielle_patch.py`，目前**没做**。

## 三、一句话回答

| 你想知道的 | 能不能 | 从哪看 |
|---|---|---|
| 这一场挂了哪些关卡 buff | ✅ | `buffSpans` 里筛 `BossFight*` |
| 关卡 buff 具体加了多少 | ✅ | `hits.attacker_stat_sources` 里的字符串 |
| buff 什么时候开/关、叠几层 | ✅ | `buffSpans` 的 `start_s` / `end_s` / `stacks` |
| 这一场是「第几期」 | ❌ | 日志里没有；只能按敌人缩小到候选 |
| 打桩场 vs 危局 | ✅ 间接 | 有 `BossFight*` = 危局；全是 Dead End Butcher 且无 buff = 打桩场 |

## 四、每场关卡增益明细（去重后）

| 日期 | 场 | BossFight | 关卡增益种类 |
|---|---|---|---|
| 11-10 | B1 | 51 | ArmorerBaseBuff, SharpCriticalBuff |
| 11-10 | B7 | — | （打桩场） |
| 11-10 | B9 | 02,49,53 | IgnoreParryCost, ParryDebuffStack, AnomalyBaseBuff, EnemyDebuff, ParryPartBreakScore |
| 11-11 | B1,B2 | — | （打桩场） |
| 11-12 | B1 | 45,51 | CreviceParryBuffStack, ArmorerBaseBuff, Hard_BaseBuff, SharpCriticalBuff |
| 11-12 | B2 | 44,48,52 | ArmorerBaseBuff, RecoverRPModifier, StunDamageDebuff, TriggerCDModifier |
| 11-12 | B3 | — | （打桩场） |
| 11-12 | B4,B5 | 48,51,53 | AnomalyBaseBuff, EnemyDebuff, MultiParryScore, ReflectedBulletScore |
| 11-12 | B6 | 02,49,53 | IgnoreParryCost, ParryDebuffStack, AnomalyBaseBuff, EnemyDebuff, ParryPartBreakScore |
| 11-12 | B7 | — | （打桩场） |
| 11-13 | B1,B2,B3 | — | （打桩场） |

### 具体的 stat 名（从 `buffSpans.stat` 拿）

`BossFight51_Buff_01_SharpCriticalBuff` → `stat = SharpCriticalDamage`
→ 再去 `hits.attacker_stat_sources` 里找同名条目，就能拿到具体加成数值。

实测 11-12 B1 那场：

```
CriticalDelta 0.72 (sum) = Suit_Ability_50434300 (Sunbringer) 0.119999997
                        + Weapon_Ability_14160 CriticalDeltaModifier 0.200000003
                        + BossFight51_Buff_01_SharpCriticalBuff 0.4     ← 关卡增益 +40%
```

且 `buffSpans` 里能看到它**反复开关**（0.5s / 17.2s / 17.2s…），说明它是有触发条件的，
不是全程常驻 —— 这个细节只有日志级数据才看得到。

## 五、现成代码

```python
import json, re
log = json.load(open(r"F:\3.2\Combat Logs\2026-11-12\Battle 1\combat-log.json", encoding="utf-8"))
t = log["buffSpans"]; cols, rows, vals = t["columns"], t["rows"], log["buffSpans"].get("values") or {}
i = {c: n for n, c in enumerate(cols)}

def cell(r, c):
    v = r[i[c]]
    if isinstance(v, int) and c in vals:
        s = vals[c]; return s[v] if 0 <= v < len(s) else v
    return v

for r in rows:
    name = cell(r, "buff")
    if isinstance(name, str) and re.search(r"BossFight\d+", name):
        print(f"{cell(r,'start_s')}~{cell(r,'end_s')}  {name}  stat={cell(r,'stat')}")
```

