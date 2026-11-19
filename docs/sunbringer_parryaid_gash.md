# 挽昼（Sunbringer, avatar_id 1601）招架支援 · 残痕（Gash）积累值

数据来源：`https://zzz.analytics.moe` 公开 `combat-log.json`（`format: combat-log/2`，
由 `zzzanalpromax.dll` 逐 hit 采集），本地解析 `gashEvents` 与 `hits` 两张表。

**结论：基础值 = 99.14 残痕（rate=1 时），换算成整数刻度量 = 9914。**

## 一、直接观测值（未加成的 M0 场次）

`Attack ParryAid H Wound #01` / `Attack ParryAid Auto Wound #01` 这两条（也就是
`Defensive Assist: Oath of Steadfastness Heavy Defensive` / `Chain Defensive`）在
**7 场 M0 记录里全部是同一个数**：

| 字段 | 值 |
|---|---|
| `gash`（本次加了多少） | **99.14**（7 场 94 次招架，无一次例外） |
| `rate`（1 + 残痕积蓄效率） | **1**（无任何 `AddedWoundRatio` 加成） |
| `per_stack` | **600**（一层残痕需要的点数） |
| 每次 `points` | 0 ~ 588.18 不等（当前未成层的余量，与伤害/顺序有关，不是基础值） |

`99.14 × 100 = 9914`，说明游戏内部是千分位整数（9914），站点除以 100 显示。

## 二、对照：有 +10% 残痕效率的场次

`run_1794201857276_xtaevf6`（挽昼 **M2**）的 `attacker_stat_sources` 里能抓到：

```
AddedWoundRatio 0.100000001 (sum) = Sunbringer_Talent_01 (default modifier) (Sunbringer) 0.100000001
```

该场 `rate = 1.1`，同招式 `gash = 109.05`：

- `99.14 × 1.1 = 109.054` → 显示 `109.05` ✅ 完全吻合
- 反推基础值：`109.05 / 1.1 = 99.136...`，与 99.14 一致

## 三、全招式比值验证（证明 1.1 是全局乘算，不是个别招式特例）

同一角色 M0（rate=1）vs M2（rate=1.1），各招式 gash 的比值全部落在 1.10 附近：

| 招式 | M0 gash | M2 gash | 比值 |
|---|---|---|---|
| Attack ParryAid H Wound #01 | 99.14 | 109.05 | **1.1000** |
| Attack ParryAid Auto Wound #01 | 99.14 | 109.05 | **1.1000** |
| Chain Attack: Building Dreams for All | 26.21 | 28.83 | 1.1000 |
| Chain Attack: In the Name of Sunbringer | 26.21 | 28.83 | 1.1000 |
| EX Special: Night Blaze - Dawnborn (Modified) | 10.30 / 18.55 | 11.33 / 20.40 | 1.1000 |
| EX Special: Kindled Lamp - Gloom's End - Revised | 17.85 | 19.63 | 1.0997 |
| Basic Attack: Thornbreaker 3rd-Hit | 15.43 / 30.87 | 16.98 / 33.96 | 1.1005 |
| Basic Attack: Bannerbearer 4th-Hit | 14.22 / 28.44 / 42.66 | 15.64 / 31.29 / 46.93 | 1.0999 |
| Quick Assist: Path of the Gleaming Edge | 3.19 / 6.37 | 3.51 / 7.01 | 1.1003 |
| Assist Follow-Up: Undying Passion | 2.31 / 34.67 | 2.51 / 37.69 | 1.0866 ⚠ |
| Assist Follow-Up: Faith Unwavering | 19.55 | 21.25 | 1.0870 ⚠ |

⚠ 两个 Assist Follow-Up 的比值是 1.086~1.087 而不是 1.10 —— 因为这两条招式**自带
+15% 残痕效率**（M0 场 `rate = 1.15`，M2 场 `rate = 1.25`）：
`1.25 / 1.15 = 1.0870`，与观测比值完全一致。这也反过来证明 `rate` 是**唯一**的乘算因子，
不存在别的基础值浮动。

## 四、和 M2 无关的旁证

`rate` 在 8 场里只出现三种值，且严格按来源分组：

| rate | 出现的招式 |
|---|---|
| 1.0 | 招架支援、普攻、连携、EX、冲刺、闪避反击、快速支援（M0 场） |
| 1.1 | 同上一整组（M2 场，+10% 来自 `Sunbringer_Talent_01`） |
| 1.15 | 仅 Assist Follow-Up（自带 +15%） |
| 1.25 | 仅 Assist Follow-Up（M2 场，1.15 × 1.1） |
| `null` | `Special Attack: Maim`（毁伤本身不加残痕，只消耗） |

## 五、原始数据

- `docs/sunbringer_parryaid_gash.csv` —— **108 行**招架支援 gash 事件，逐行含
  `gash / rate / total / stacks / points / per_stack / source`，可直接核对。
- 覆盖 8 场可用记录（3.4.3）：7 场 M0（99.14）+ 1 场 M2（109.05）。
- 3.4.1 / 3.4.2 的历史记录**没有 gash 列**（logger schema 较旧），不能用于核对。

## 六、待你核对的口径

如果按「基础值 = 9914（内部整数）」算，那 +10% 应为 `9914 × 1.1 = 10905.4`，
四舍五入 10905，显示 109.05 —— 与观测一致。
若游戏是「先算 99.14 再乘」，两种算法在两位小数下看不出差别，需要更精细的日志
（`total` 累计值）才能判定取整发生在哪一步。
