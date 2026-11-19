# ReShade 滤镜 × 私服客户端 × RenoDX DLSS 整合说明（2026-11-14）

> 目标：在**不动私服启动器**、**不动 RenoDX DLSS / MFG 参数**的前提下，把朋友那份 ReShade 预设
> 里能用免费手段拿到的效果装进 `F:\3.2`，并让两套后处理不打架。

## 一、先说结论：三层各管一段，别让两层同时做 tonemap

```
游戏渲染 (D3D12)
   └─ 客户端自己的 tonemap → SDR/scRGB 后缓冲
        └─ ① ReShade 效果链（dxgi.dll 代理，本文件装的这些 .fx）
             └─ ② RenoDX DLSS addon（DNR 神经 tonemap + DLSS/Streamline 钩子）
                  └─ ③ RTX40MFG addon/asi（补帧）
                       └─ 显示器
```

- **① 只做「细节」**：AO、SSR、锐化、局部对比、景深。**不要**在这里再放 MagicHDR / SOLARIS 这类
  **tonemap + bloom** 效果 —— ②的 DNR 会在它后面再 tonemap 一次，结果就是「双重 tonemap」：
  高光死白、暗部发灰、肤色发蜡。
- 想用 MagicHDR/SOLARIS 那条路（朋友 preset 的原貌），就**把 ② 的 tonemap 关掉**
  （ReShade 覆盖层 → Add-ons → RenoDX DLSS → 把 `NRIntensity` / `DirectNeuralRenderingIntensity`
  调 0，或直接禁用该 addon 的 tone mapping），然后加载 `zzz_cine.ini`。

## 二、装了什么（全部来自官方免费渠道）

| 内容 | 来源 | 许可 |
|---|---|---|
| `MartysMods_MXAO / LAUNCHPAD / SHARPEN / SMAA / SOLARIS / FILMGRAIN` + `MartysMods\*.fxh` | `github.com/martymcmodding/iMMERSE`（main，Release 2607） | 免费公开仓库 |
| `iMMERSE_bluenoise_opt.png` / `iMMERSE_bluenoise_temporal.png` / `AreaLUT.png` | 同上 `Textures/` | 同上 |
| `qUINT\`（ssr / sharp / dof / mxao / bloom / lightroom / deband） | XXMI 中文版自带包 `…\ReShade\reshade-shaders` | qUINT 公开仓库 |
| `FXShaders\`（MagicHDR 及其 include） | 同上 | FXShaders 公开 |
| `AstrayFX\Clarity.fx` | 同上 | 免费 |
| `CobraFX\RealLongExposure.fx` + `CobraUtility.fxh` | 同上 | 免费 |

**没有**装 `MartysMods_CLARITY.fx` / `MartysMods_RTGI.fx`：这两个是 iMMERSE **Pro**（Patreon），
公共仓库里从来没有过（查过 `Shaders/MartysMods_CLARITY.fx` 的提交历史 = 0 条）。
朋友的 preset 里 `Clarity` 用 `AstrayFX\Clarity.fx` 顶替（同为局部对比增强，参数可调）。
`SOLARIS` 虽在官网导航里挂 Pro，但**公共仓库 2026-07-08 "Release 2607" 已放出完整文件**，可合法使用。

## 三、两个预设怎么选

| 预设 | 何时用 | 启用的技术 |
|---|---|---|
| `zzz_detail.ini`（默认，`PresetPath` 指向它） | **日常**，RenoDX DLSS 的 DNR 开着 | MXAO → Clarity(Astray) → iMMERSE Sharpen |
| `zzz_cine.ini` | 想复刻朋友那份原貌 / 拍照 | Clarity → MXAO → **MagicHDR** → DELC_Sharpen → ADOF |

两个预设的 `TechniqueSorting` 里都还挂着 `SSR` / `ADOF` / `DELC_Sharpen` / `SOLARIS` /
`RealLongExposure`，**默认不勾**（贵或主观），需要时在覆盖层里勾一下即可。
参数尽量沿用朋友 preset 里的数值（MXAO 质量 6 / 半径 10、ADOF 那套、MagicHDR 的
`Tonemap=3 Exposure=0.4`、SOLARIS 的 `PERF_MODE=1` 等）。

**切预设**：游戏里按 `Home` 开 ReShade 覆盖层 → 顶部 preset 下拉框选 `zzz_detail` / `zzz_cine`。

## 四、三个必须知道的坑

1. **深度缓冲区（Generic Depth）之前是关着的**
   `reshade.ini` 里原本 `DisabledAddons=Effect Runtime Sync,Generic Depth` —— 这两个是 ReShade 自带
   addon，关掉等于 MXAO/SSR/ADOF 全部拿不到 `DEPTH`（效果会直接不显示或报错）。
   **已改成 `DisabledAddons=`**。ZZZ 是 D3D12，深度靠 Generic Depth 抓。
   万一 AO 的明暗是反的 / 上下颠倒，在 `reshade.ini` 的 `PreprocessorDefinitions=` 里加：
   ```
   PreprocessorDefinitions=RESHADE_DEPTH_INPUT_IS_UPSIDE_DOWN=1
   ```
   （`…_IS_REVERSED` 默认已经是 1，一般不用动。）
2. **DLSS 会让深度和颜色不同分辨率**
   开 DLSS 超分时，游戏内部按低分辨率渲染 → 深度是低分辨率、后缓冲是输出分辨率。
   AO/DOF 依然能用，但边缘会比原生略软。想要最干净的 AO：DLSS 用「质量」档或关掉超分再对比。
3. **补帧（MFG）与依赖时间的效果**
   ADOF 自动对焦、RealLongExposure 这类按帧累积的效果，在补帧倍数高时会有拖影/闪烁。
   拍照时把 MFG 关掉（或 `Multiplier=1`）再按快门。

## 五、开 / 关 / 回滚

- **`fx_off.bat`**（游戏根）：把 `dxgi.dll` 改名成 `dxgi.dll.off` → 下次启动**完全不加载 ReShade**
  （RenoDX DLSS、MFG 也一起停）。客户端起不来 / 崩 / 掉帧离谱时先点它。
- **`fx_on.bat`**：把代理改回来（找不到 `.off` 时从 `dxgi.dll.3354606298` 复制）。
- 原始 ReShade 二进制一直留着：`F:\3.2\dxgi.dll.3354606298`（= ReShade 6.8.0.2155，5.3 MB）。
  ★ **本工具只认这一个备份名**，`fx_on.bat` 也只从它复制。
  `dxgi.dll.547731410` **不是本工具建的备份**：它是 11:52:07 那份 `dxgi.dll`（复制品）
  在 21:18:55–21:38:52 之间被**别的程序改名**后的残骸（Windows 改名会保留 CreationTime，
  所以它顶着 11:52:07 的时间戳）。别把数字后缀误当成"我们的备份命名"——
  2026-11-14 就因为这条推断错怪过自己，详见 `docs/devlog/2026-11-14.md`。
- `reshade.ini` 改动前的原件：`F:\3.2\reshade.ini.bak_20261114`。
- 旧预设 `ReShadePreset.ini`（Lilium 那套）原样保留，没删。

## 六、为什么和私服启动器不冲突（已查证）

- `remielle.exe` 的 `launcher.zig` 只做三件事：`CreateProcessW(ZenlessZoneZeroBeta.exe, suspended)`
  → 远程线程 `LoadLibraryA("thaumiel.dll")` → `ResumeThread`。**不碰 dxgi.dll**。
- `thaumiel.dll` 里 `dxgi` / `d3d12` / `Present` 字符串 **0 命中** → 它不 hook 图形栈，
  和 ReShade 的 dxgi 代理不抢同一个位置。
- ReShade 由游戏进程从自己的目录加载 `dxgi.dll`（Windows 先搜应用目录），日志里
  `loaded from 'F:\3.2\dxgi.dll' into 'F:\3.2\ZenlessZoneZeroBeta.exe'` 已验证过。
- 所以 `play.bat` / `launch.py` **不需要任何改动**。

## 七、排障：先看 `F:\3.2\ReShade.log`

- 有没有 `Initializing crosire's ReShade version '6.8.0.2155'` → ReShade 有没有被加载。
- 有没有 `Registered add-on "RenoDX DLSS"` / `"Universal RTX 40 MFG Unlock"` → 两个 addon 在不在。
- 有没有 `Successfully compiled '…MartysMods_MXAO.fx'` → 着色器编译结果；
  `Failed to compile` 会带行号，多半是 include 缺文件（本机已做 include 全量解析，176 条全通）。
- 有没有 `Searching for add-ons` 之后紧跟一堆 `Failed` → 缺 VC 运行库或 dll 被拦。

---

## 附：`dxgi.dll` 消失的排查记录（2026-11-14，给下一个 agent 看）

### 现象
21:38 启动的游戏里 ReShade 覆盖层按 Home 无反应；`F:\3.2` 里 `dxgi.dll` 不见了，
只剩 `dxgi.dll.3354606298`（9-3 建）和 `dxgi.dll.547731410`。

### 已确认的事实
| 时刻 | 事件 | 依据 |
|---|---|---|
| 21:18:14 | **ReShade 从 `F:\3.2\dxgi.dll` 加载成功** | `ReShade.log` 第 1 行 |
| 21:18:16 | 两个 addon 注册成功 | `Registered add-on "RenoDX DLSS"` / `"Universal RTX 40 MFG Unlock V1.2"` |
| 21:18:22–33 | **103 个 fx 全部编译成功** | `Successfully compiled '…MartysMods_MXAO.fx'` 等 |
| 21:18:55 | 本会话日志结束 | `ReShade.log` 最后一行 |
| 21:38:52 | 游戏重启，**无 ReShade** | `ReShade.log` 之后零写入 |
| 22:40:58 | 恢复 `dxgi.dll` | 从 `.547731410` 复制，SHA256 三份一致 |

→ 改名只可能发生在 **21:18:55 ~ 21:38:52** 这 13 分钟里。19:54 那次客户端更新被排除（21:18 仍成功）。

### ★ 关键教训：`CreationTime` 不能用来判断"什么时候被改名"
`dxgi.dll.547731410` 的 `CreationTime = 11:52:07`，很容易被读成"11:52 就被改名了"。
**Windows 的 `rename` / `MoveFile` 保留 CreationTime**，只有 `copy` 才产生新值：

```
rename test: before=22:42:53.278  after=22:42:53.278  preserved=True
copy   test: new file CreationTime=22:42:56.335  (now=22:42:57.345)
```

所以那个 11:52 只说明「这个文件对象生于 11:52」（当时是 `dxgi.dll` 本体），
完全可以在 21:19 被改名，时间戳照样停在 11:52。

**唯一可靠判据是 `ReShade.log`**（它按时间追加 `loaded from 'F:\3.2\dxgi.dll'`）。

### 归因（未最终定性）
- **不是本工具**：`fx_on.bat` 只认 `dxgi.dll.3354606298`，本工具从没有过数字后缀的备份机制。
- **数字后缀格式早于本工具**：我们 11/14 00:09 第一次扫盘时 `dxgi.dll` 就已经不在、只剩
  `dxgi.dll.3354606298`（9-3 建）。所以这是启动链上某个组件的既有行为。
- **`thaumiel.exe` / `thaumiel.dll` 已排除**：`launcher.zig` 只 `CreateProcessW` +
  `LoadLibraryA("thaumiel.dll")`，dll 里 `dxgi`/`d3d12`/`Present` 零命中。
- **`zzzanalpromax.dll` 的 `moveRetrying` 已排除**：它在
  `patch/src/tools/summarize.mjs`，搬的是 `Battle <n>` 日志目录，不碰 dll。
- 仍未定性：21:19–21:38 之间还有什么在跑（杀软隔离 / mod 管理器 / 其他工具）。

### 处置（已做）
1. `Copy-Item F:\3.2\dxgi.dll.547731410 F:\3.2\dxgi.dll`（游戏未运行时执行）。
2. 三份 SHA256 均为 `0CEE63F9C9F13F3AC909C5B4903F4DBB4B719A7AB3B4F13B0DEAF83C814B94F7`。
3. **原始二进制永远留一份**，绝不删 `dxgi.dll.3354606298`。

### 下次再遇到，按这个顺序查
1. `Test-Path F:\3.2\dxgi.dll` —— 不在就直接复制回来（**不用重装 ReShade**）。
2. `Get-Item F:\3.2\ReShade.log | Select LastWriteTime` —— 判断"这次的启动有没有加载过"。
3. 想抓现行：Procmon / Sysmon 过滤 `FileRename` + 路径含 `dxgi`，再走一次 `play.bat`。
4. 想彻底避开：把 ReShade 代理改名成 `winmm.dll` / `version.dll`（ReShade 支持任意代理名），
   但**先确认改名者不是按"非官方 dll 一律隔离"**在动手，否则换名字也白搭。

### 备份命名规矩（硬性）
ReShade 的备份**只能**用 `.off` 后缀或独立目录。**禁止** `名字.<10位数字>` ——
这个格式和"被某个工具改坏了"肉眼无法区分，2026-11-14 就因为这条把排查带进沟里绕了一圈。