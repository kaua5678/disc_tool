# 2026-11-10 下午 · 「进战斗卡死」诊断

## 结论

**不是 logger 的问题，也不是 kaysan.exe / zzzanalpromax.dll 的问题。**
是**这张 RTX 4060 恢复可用后，游戏改用它跑 D3D12，PSO（着色器管线）缓存从零重建，卡在
`开启ecsBuildTask` 那一行出不来。**

## 判定信号（唯一可靠的，别再看 AppHang）

Windows 的 `Application Hang (1002)` 要等 5 分钟才写，`client-test.log` 里全是
`PostLateUpdate` 噪音。真正能秒判的是游戏自己的日志
`ZenlessZoneZeroBeta_Data\Persistent\LogDir\NAP_<时间戳>.log`：

```
[LOADING][I]:  开启ecsBuildTask.     ← 进战斗开始
[LOADING][I]:  结束ecsBuildTask.     ← 完成
```

**开了没关 = 卡死。** 工具：`python check_battle_hang.py`（新增）。
跑全量 11 份日志的结果：

| 日志 | 进战斗 | 完成 | 判定 |
|---|---|---|---|
| 11 份里的 10 份（10-31 ~ 11-10 11:24） | 2~17 | 全部配上 | GREEN |
| `NAP_20261110_154622.log` | 1 | **0** | **RED 卡死在 15:51:32.304** |

## 排除 logger 的关键证据

对比 `Combat Logs\.diagnostics\` 两次会话的 `hitlog-startup.log`，把地址/pid/路径归一化后
**diff 只有 11 行，且全部是 battle 相关**：

```
@@ -77,7 +77 @@
-info(capture): battle 1 awake ... 146110 ms ...
-info(robinfix): Robin W-Engine fix ARMED ...
-info(capture): battle 1 destroyed ... 144 hits
-info(capture): summarizer started
-info(capture): battle 2 awake ... 157578 ms ...
+info(capture): battle 1 awake ... 310110 ms ...
```

也就是说：`all four hit hooks installed`、`battle hooks installed`、几十个 statelog hook、
`timescale hook` —— **两次一模一样，全部装上**。`damage-probe-status.txt` 也逐项相同
（`string=1 numeric=-3 event=-3 enqueue=-3 result=1 snapshot=1 daze=1 anomaly=1`）。

卡死那次 `battle 1\hits.tsv` 只有 **1 行（表头）**，`events.tsv`/`state.tsv` 同样只有表头，
`timescale.tsv` 只有 1 条 `awake` —— 说明**游戏根本没跑起来**，不是 capture 写挂了。

## 根因链

1. **上午 11:24 那次是绿的**，用的是 **AMD Radeon 780M 核显**
   （`Player.log` / `D3DSCache` 只有 AMD 条目）。
2. 期间 NVIDIA 4060 从 `ProblemCode=43`（设备被 Windows 停用）恢复成 `OK`，
   `nvidia-smi` 现在能读到：`621.14` 驱动 / `56.51°C` / `8188 MiB` / `P0`。
3. **15:46 那次游戏改用 4060 跑 D3D12**：
   ```
   Renderer: NVIDIA GeForce RTX 4060 Laptop GPU (ID=0x28e0)
   Driver:   32.0.16.2114
   VRAM:     7956 MB
   [streamline] DLSS version: 310.8.0        ← DLSS 也回来了
   psowarmup: pipelineCachingSupported=1, D3D12_SHADER_CACHE_SUPPORT_AUTOMATIC_DISK_CACHE=8
   ```
4. 进战斗时 PSO 要重建。`D3DSCache` 里 **15:51:07 一次性写了 281,852 KB** 的 NVIDIA PSO
   缓存（`..._VEN_10DE&DEV_28E0_...`），**25 秒后 15:51:32 卡在 `开启ecsBuildTask`**。
5. 对比同一目录里 AMD 的缓存：98 个文件、3.1 MB（早就建好了）；NVIDIA 只有 4 个文件、
   **279.3 MB**、全是今天 15:44 之后写的 —— 典型的「新卡第一次跑这个游戏，管线缓存从零建」。

## 顺带解释了 DLSS

上一轮说「DLSS 失效、怀疑包体」，根因是**卡被 Windows 停用了（43）**，游戏回落核显。
现在卡回来了，`[streamline] DLSS version: 310.8.0` / `NvApi SER supported` 都出现了，
`Renderer` 也是 4060 —— **DLSS 本身没坏，是显卡在不在的问题**。

## 处理办法（按顺序）

1. **再进一次战斗**。281 MB 缓存已经落盘了，第二次大概率不再重建（这是最省事的）。
   观察点：`python check_battle_hang.py` 要变 GREEN。
2. 还卡就**删掉 NVIDIA 的 PSO 缓存重来**：
   ```
   %LOCALAPPDATA%\D3DSCache\<hash>\*_VEN_10DE&DEV_28E0_*
   ```
   只删这一批（AMD 那些别动）。
3. **实在不行就强制回核显**（等于回到上午那份能跑的状态）：
   ```
   HKCU\Software\Microsoft\DirectX\UserGpuPreferences
     F:\3.2\ZenlessZoneZeroBeta.exe = "GpuPreference=1;"     ← 1=省电/核显, 2=高性能
   ```
   注意：注册表里现在只有**老路径** `F:\zzz2.5\ZenlessZoneZeroBeta.exe = GpuPreference=2`，
   `F:\3.2` 从来没设过 —— 所以它自己挑了 4060。
4. 也可以先确认是不是 D3D12 才有的事：把 `config.json` 的 `client_args` 里
   `-use-d3d12` 去掉跑一次（会回落 D3D11）。D3D11 下 DLSS 走另一条路、日志不打印
   streamline，但至少能验证「是不是 D3D12 PSO 的锅」。

## 工具

新增 `check_battle_hang.py`（仓库根）：扫 `NAP_*.log`，按顺序配对
`开启/结束ecsBuildTask`，配不上的报 RED 并给出卡死时间戳。退出码 1 = 有卡死。
**以后遇到「进战斗卡死」先跑这个，别去看 AppHang（要等 5 分钟）或 client-test.log（全是噪音）。**
