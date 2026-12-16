# 盘子工坊（remielle 本地配装工具）

给 **remielle 绝区零私服** 用的本地网页工具：可视化配盘子、写入背包、查看/修改角色佩戴。

## 一键开局（推荐）

双击 **`start.bat`** 就行，它会按顺序自己搞定：

1. 探测 remielle / zig / 客户端在哪（扫盘，不写死路径）
2. `zig build` 编译服务端（没编译或源码改过时）
3. 起服务端 `serve-all`，等四个端口就绪
4. 打开配盘工具的网页
5. **要不要顺手把游戏也开起来，由工具里的开关决定**（见下）

### 默认**不**同时启动游戏（2026-11-19 改）

只改盘子的人不需要把游戏也拽起来（很多人用 XXMI 之类自己的启动器），所以：

- 工具栏右侧有两个控件：**`▶ 启动游戏`** 和 **`随启动：开 / 关`**。
- 开关写进 `config.json` 的 `launch_game`，**默认关**；点一下变「开」= 以后打开工具顺带启动游戏。
- **老用户不会被打断**：第一次跑新版本时，如果 `config.json` 里已经有游戏路径，会自动迁成「开」
  （等于保持你原来的体感）；你想关就点一下。
- 手动开游戏随时点 `▶ 启动游戏`：服务端在跑就只补客户端，没跑就连服务端一起起
  （会弹 UAC + 一个控制台窗口，进度看那里）。
- 命令行也能覆盖：`launch.py --client`（强制开）/ `--no-client`（强制关）、`app.py --no-game`。

### 第一次装完没有桌面图标？

双击 **`make_shortcut.bat`** —— 它会自动找到 Python（便携包里用自带的 `runtime\python.exe`），
在桌面和开始菜单各建一个「盘子工坊」图标（无地址栏、无黑框）。

`play.bat` 是同一套流程的直连入口，额外给了几个开关：

```bat
play.bat            :: 全套：编译 + 服务端 + 客户端
play.bat --check    :: 只探测并打印，什么都不动  ← 出问题时先跑这个
play.bat --no-client  :: 只编译 + 起服务端
play.bat --no-build   :: 跳过编译（已经编好，只想开）
```

`--check` 会打印六行排障信息：remielle 目录 / 游戏根 / zig 路径与版本 / 客户端 exe /
服务端是否在跑 / rmctl 有没有编译。

> 找不到 zig 时 `play.bat` 会问一句，答 y 就自动下载官方 0.16.0 到
> `<remielle>\.direnv\`（和官方 `envrc.cmd` 同一套做法）。
> 关服务端：`powershell -NoProfile -File zzz_server.ps1 stop`。

## 依赖

- Windows
- Python 3.10+（`python` 能在命令行跑；便携包已内置，不用装）
- remielle 源码（一键开局会自己 `zig build`；也可以提前编好）
- 服务端 `gamesv` 在跑时才能用「写入背包」；改存档佩戴则需要 **玩家离线**

## 改路径（通常不用改）

**同一份工具直接复制给别人就能用**：`config.json` 里配的路径只在磁盘上真实存在时才采信，
否则 `locate.py` 会自动扫盘定位 remielle——对方的 remielle 在 `D:\zzz\remielle`、
**`D:\zzz\3.2\remielle`**（游戏根里再套一层版本目录）、还是 `E:\games\3.4\src\remielle`
都能认出来。

### ★ 路径设置（图形界面，推荐）

打开工具后点顶部 **「📁 路径」**（或点右上角的状态徽章）：

- **当前生效**：游戏根 / remielle / rmctl / 存档目录 / 客户端 五行的真实值和 OK/缺失；
  还会列出存档目录里现有哪些 `USD_<uid>.bin`，一眼看出「找的是不是这台机器的档」。
- **手动指定**（这就是「固定路径设置」）：粘一个路径 → 「识别一下」先看认不认得（不写配置）
  → 「保存并立即生效」。**写进 `config.json`，不用重启工具**。
  能粘的：游戏根 `D:\zzz\3.2`、remielle 目录 `D:\zzz\3.2\remielle`、
  `rmctl.exe`、存档目录 `…\Persistent\LocalStorage`。
  给**游戏根的上一层**（比如 `D:\zzz`、而实际在 `D:\zzz\3.2`）也行，会自动往下找并列候选。
- **重新扫描本机**：扫所有盘找 remielle / 游戏根（最多 6 层、约 8 秒，
  跳过 Windows 和缓存目录），扫到多个列出候选，点「用这个」直接设置。
- **恢复自动探测**：清掉 `config.json` 里的路径，回到纯扫盘。

> 手动指定不会改游戏里的任何文件，只动 `config.json`。
> 命令行的等价做法：`python locate.py D:\zzz\3.2`（只识别，不写配置）。

### 自动探测认什么

| 判定 | 特征 |
|---|---|
| remielle 根 | `zig-out/bin/rmctl.exe`、`assets/filecfg/AvatarBaseTemplateTb.zon`、`gamesv/config.zon` |
| 游戏根 | `remielle.exe`（thaumloader）、`ZenlessZoneZeroBeta.exe`、`version_info`、`*_Data` 目录 |

有一条历史上容易踩的布局：**remielle 和客户端不在同一层**
（`D:\zzz\remielle` 是源码，客户端在 `D:\zzz\3.2`）。现在 `locate.game_root_of`
会先看父目录、再看父目录下面的版本目录、再往上找 3 层，所以这种布局也能认出客户端。

### 想直接改配置文件

```json
{
  "remielle": "D:\\zzz\\3.2\\remielle",
  "game_root": "D:\\zzz\\3.2",
  "rmctl": "D:\\zzz\\3.2\\remielle\\zig-out\\bin\\rmctl.exe",
  "save_dir": "D:\\zzz\\3.2\\remielle\\Persistent\\LocalStorage",
  "server_err": "D:\\zzz\\server.err",
  "port": 8765
}
```

- `remielle` 可以填游戏根（里面含 `remielle` 子目录时会自动往下走一层），
  也可以填 `rmctl.exe` 或存档目录，工具都能反推。
- `game_root` 可选：只在「remielle 推不出游戏根」时才需要写。
- `rmctl` / `save_dir` 可选：留空就由 `remielle` 推导（推荐留空，换机器就不会错）。
- 改完可以不用重启：工具里点「📁 路径 → 保存并立即生效」；直接改文件则需要重启工具。

`config.json` 里的路径**只用于读写本机存档和读取资源表**（角色/套装/武器/词条）。
工具随包已带 `data.json`（CNBetaWin3.4.1 的 64 角色、32 套装、105 武器、20 词条），
所以即使**完全找不到 remielle**，工具也能正常打开、导入、编辑、导出——
只是无法读写你本机的存档、无法「重生成资源表」。

**导入/导出都不会写任何游戏目录**：导入=选文件读进编辑器；导出=浏览器下载。
下载后自己复制到私服的 `Persistent/LocalStorage/` 即可。

> 如果用记事本保存 `config.json` 产生 BOM，工具会自动兼容（按 utf-8-sig 读取）。

## 备份与安全

- 每次写存档（导入写入 / 一键生成 / 应用改动）都会先备份：
  - `USD_<uid>.bin.bak2`（单层，上一次的状态）
  - `backups/USD_<uid>_<时间戳>.bin`（保留最近 20 份）
- 写操作全程加锁，连续点击不会写坏存档。
- 预览区会按游戏规则校验并标红：副词条重复、副词条与主词条同词条、主词条不匹配位置
  （只是提醒不拦截——超级盘就是要重复词条的场景请忽略）。
- 有未导出的改动时，关闭/刷新页面会弹确认。

## 配置进阶（可选）

config.json / 环境变量（环境变量优先）：`remielle`、`rmctl`、`save_dir`、`server_err`、`port`。
服务端日志支持自动跟随 `zzz_server.ps1` 的轮转文件，相关键：
`server_log_glob`（默认 `server_2*.err`）、`server_log_dir`、`server_log_stale_seconds`（默认 3600，
配置指定的 `server_err` 在这个秒数内有过更新就优先用它，否则自动挑最新的轮转日志）。

## 启动

双击 `start.bat`，或：

```bat
cd /d 本目录
python server.py
```

`start.bat` 会按顺序找解释器：**随包内置的 `runtime\python.exe`** → PATH 里的 `python` →
`python3` → `py -3` → 常见安装目录。所以**带内置 Python 的便携包，对方电脑不用装 Python**。

浏览器会**自动打开**。**端口被占用会自动顺延**（8765 → 8766 → …，最多试 40 个），
并把实际端口写回 `config.json`；前端同源打开时用相对路径，自动跟随，不用手动改端口。
启动日志里会打印实际地址和三个路径（remielle / rmctl / save_dir）+ 路径来源。

### 报「[WinError 5] 拒绝访问」怎么办

先跑一次：

```bat
play.bat --check
```

它会列出六行：remielle 目录、游戏根、zig 路径与版本、客户端 exe、服务端状态、rmctl 是否已编译。
对应关系：

| 现象 | 原因 | 解决 |
|---|---|---|
| `rmctl : ...(还没编译)` | remielle 没编过 | 双击 `start.bat`（会自动 `zig build`），或 `play.bat` |
| `remielle: (未找到)` | 路径没探到 | 编辑 `config.json` 的 `remielle`，或删掉该字段让工具扫盘 |
| `客户端: (未找到)` | 少了 loader | 把 `remielle.exe` 放到游戏根目录（和 `ZenlessZoneZeroBeta.exe` 同级） |
| `zig : 未找到` | 没装 zig | `play.bat` 会问要不要下载 0.16.0，答 y |

> 这个报错的**真实原因**不是「路径写死了」，而是旧版把空路径当成了当前目录去执行
> （Python 里 `Path("") == Path(".")`，而目录的 `.exists()` 是 True）。已修：
> 现在探测不到 rmctl 会明确告诉你「去 zig build」，不再抛 WinError 5。
> `/api/health` 也直接返回 `rmctlPath` / `pathSource` 供排障。

### 发给没装 Python 的朋友：打便携包

```bat
python pack_portable.py
:: 或者指定输出位置 / 用本地已下好的 embeddable 包
python pack_portable.py --out D:\disc_tool_portable.zip
python pack_portable.py --embedded-zip _cache\python-3.10.11-embed-amd64.zip
```

会把工具运行所需的文件 + 官方 **Python embeddable**（免安装、不写注册表、不改 PATH）打成
`disc_tool_portable_<资源版本>.zip`（约 **46 MB**，解压后约 **55 MB**，其中 Python 运行时 16 MB）。
对方解压 → 双击 `start.bat` 就能用，不需要装 Python、不需要 pip、不需要联网。

- 工具后端只用**标准库**（json/os/re/struct/http.server/pathlib/urllib…），所以 embeddable 包够用，
  不用装任何第三方库。
- `runtime\python310._pth` 里加了一行 `..`：embeddable 包默认只认自己目录，
  不加这行会 `ModuleNotFoundError: No module named 'gear_io'`。
- 打包脚本故意排除 `node_modules`（jsdom 只在跑冒烟测试时要）和 `__pycache__`。
- embeddable 包会缓存到 `_cache/`，第二次打包不用重新下载。

### 内存占用（实测，同一台机）

| 场景 | 工作集 | 峰值 | 私有 |
|---|---|---|---|
| 只启动解释器 | 2.5 MB | 2.5 MB | — |
| **起服务 + 打开页面（内置 Python）** | **28.7 MB** | **32.9 MB** | **15.3 MB** |
| 起服务 + 打开页面（系统装 Python 3.10） | 4.9~7.8 MB | 32.4 MB | 15.2 MB |
| 点一次「重生成资源表」（最重操作） | 30.3 MB | 33.8 MB | 16.9 MB |

结论：**跑这个工具 40 MB 内存就够**，512 MB 的机器都能跑；峰值出现在启动/重生成资源表那一瞬。
（工作集差异主要是 embeddable 包把 stdlib 装在 zip 里的加载方式不同，实际占用不是一个量级的事。）

## 功能（以离线 bin 为主）

| 区域 | 说明 |
|---|---|
| **一键生成满配** | 离线写出 `USD_<uid>.bin`：全角色满配 + 专武 + 4+2 盘子并穿上 |
| **导入 bin** | 选文件覆盖写入本地存档（自动备份 `.bak2`） |
| **导出 bin** | 下载当前 `USD_<uid>.bin` 发给别人 |
| **导出/导入 JSON** | 可读快照，便于分享/改完再写回 |
| **佩戴一览** | 看谁穿了什么；改命座/等级/武器/盘子后点保存 |
| **装备总览** | 套装列表（直接标 2/4 件是否激活）+ 总属性条形图，每条属性右侧给出该属性的**副词条累计词条数** |
| **撤销 / 重做** | 顶部 ↶ / ↷ 按钮或 `Ctrl+Z` / `Ctrl+Shift+Z`，最多 40 步 |
| **部署到本机存档** | 把当前编辑结果写回 `USD_<uid>.bin`（写前自动备份 `.bak2` + `backups/`）。角色在线时会先提示「要把你踢下线」——确认后自动踢、再写，不用自己进出 |
| **自动保存** | 默认**关**。打开后停手 1.2 秒自动写回 `USD_<uid>.bin` —— 只适合角色不在线时改；开着在线改会被下线时的内存档盖回去 |
| **拖拽卸下** | 盘位卡片拖到虚线区 = 卸下并退回仓库 |
| **一键操作** | 「一键生成 6 件盘」「改当前盘子（套装/词条）」「补齐空位（同套装）」「清空全部 6 位」 |
| 发送队列 | `rmctl create-equip` 只进背包，需角色在线（次要） |

### 改当前盘子（套装 / 词条）

想把一个角色的 **4 件套整套换成另一套**、或者**一次把这个角色 6 件盘的主词条/副词条改完**时用这个
（工具栏「改当前盘子（套装/词条）」）：

1. 点开，弹窗会**读这个角色当前戴的盘**当默认值——每行显示位号、现在的套装、主词条、副词条
2. **① 套装**：上面两个下拉框直接选「4 件套换成什么 / 2 件套换成什么」→ 点「套用到下面的表」整批换
   （也可以只改下面表格里某几行，单独换一件）。如果当前 6 件本来就是同一套，批量换装按盘位顺序把前 4 个位置当 4 件套、后 2 个位置当 2 件套——只改「4 件套」时，后 2 件会保持原来的套装，不会再 6 件全变成同一套。
3. **② 词条**（可选，**两个都不勾就只是换套装**，和以前完全一样）：
   - `重配主词条`：4/5/6 号位的下拉默认就是**现在这件盘的主词条**，改哪个选哪个；
     1/2/3 号位合理模式下固定（生命 / 攻击 / 防御），开了「无限制模式」才能自选
   - `重排副词条`：每条副词条填「一共几词」（默认按现在 6 件盘的合计填好），
     和「一键生成 6 件盘」一样均摊到戴着的这几个盘位；「每盘不足 4 条时用杂词条补齐」默认开
   - 同一个词条还留在同一件盘上时**保留你调过的每级值（base）**，只有新出现的词条用标准值
4. 预览会同时列出：套装怎么换、哪件盘的主词条改成了什么、每件盘重排后的副词条与总词数、
   放不下被截断的提示、换完之后的套装构成
5. 点「套用」，完成——**等级、星级、uid 全部原样保留**（空位不造盘，要先补位就用「补齐空位」）

和「一键生成 6 件盘」的区别：

| | 一键生成 6 件盘 | 改当前盘子（套装/词条） |
|---|---|---|
| 默认值 | 空模板（要自己填词条数） | **角色现在戴的那几件** |
| 主词条 / 副词条 | 从零按词条数重新分配 | 默认一件不动；勾了开关才按表重配 |
| uid | 新建（原盘退回仓库） | **继承原 uid → 背包数量不变** |
| 典型用途 | 从零配一套 / 全部重来 | 换套装、批量改词条（改的还是同一批盘） |

> 为什么背包数量不变：「应用到该位置」和这里是同一件盘换了内容（uid 继承），不是丢掉旧盘再造新的。
> 想保留原来那套 → 先「清空全部 6 位（退回仓库）」再配。
> 换套装 / 重配词条都是一次改动，`Ctrl+Z` 可以整体回滚。

## 危局期数（改入口指向的副本）

首页工具栏「**危局期数**」按钮，相当于手动敲：

```bat
cd F:\3.2\remielle
zig build ctl -- mod-hadal-entrance boss_challenge_adversity_1 690532
```

弹窗按「危局 / 试炼」和「深渊 / 周期」分组，每个入口一行，下拉列出该入口**所有合法期数**
（从 `ZoneInfoTemplateTb.zon` 现算，跟 remielle 的校验口径一致），选好点「改期数」一次提交。

- **改完要退出副本再进**（或重启客户端）才生效——客户端在进副本时读日历。
- **服务端必须在跑**（rmctl 打 15810/udp），没跑时按钮是灰的。
- 实测可选数量（3.4.1）：`boss_challenge_adversity_1` 有 **12** 个期数
  （690422 / 690432 / … / 690522 GirReborn_HC / 690532 GirReborn_HC），
  `boss_challenge_trial_1` 有 56 个（3 层）。

### ⚠ 看不到「现在生效的是哪一期」

remielle 的 ctl 协议**只有写命令，没有任何查询命令**（`rmctl` 只有 `create-*` / `mod-*` /
`kick-player` / `random-equip`），所以服务端内存里当前指向哪个 zone **从外部读不到**。

因此：

- 下拉**默认不预选**，第一项是「— 不改（现在是什么不知道）—」；
- 左边显示的「磁盘记录 690522 · GirReborn_HC（1 层）」只是 `CALENDAR.bin` 里存的值，
  **服务端在跑时它可能落后于内存，不代表你现在玩的那一期**；
- 想让某个入口变成哪一期，就直接选它；没选的行一律不动。

### 为什么它不会被「角色退出」覆盖（也不是管理员权限）

存档和日历是**两条独立的持久化路径**：

| | 写哪个文件 | 什么时候写 |
|---|---|---|
| 改盘子 | `USD_<uid>.bin` | 角色**下线那一刻** gamesv 用内存档覆盖 |
| 改期数 | `CALENDAR.bin` | 服务端**优雅关闭**时（`app.zig` 的 `saveCalendar`） |

改期数根本不碰 `USD_*.bin`，所以角色退出自然盖不掉它。

**但真正的坑在这里**：`zzz_server.ps1 stop` 是 `Stop-Process -Force` 强杀，**不走优雅关闭**，
所以只调 rmctl 的话值只活在内存里，**一重启就回到默认期数**。
因此本工具在调用 rmctl 改内存的同时，会把结果一并写进 `CALENDAR.bin`（先备份成 `.bak`），
重启后依然生效。写盘时只覆盖**你点名改的那几个槽位**，磁盘上别的入口保持原样，不会被冲掉。
文件格式对齐 `gamesv/src/logic/Calendar.zig`：`u32 save_version` + `u32 entrance_zones[20]`，
共 84 字节；`save_version` 和入口名/默认值都从源码解析，不硬编码（版本升级时上游会平移这些 id）。

## 战斗战绩（伤害占比）

工具栏「**战斗战绩**」按钮，看最近几场战斗每个角色的：

| 列 | 含义 |
|---|---|
| 伤害占比 | DMG，谁打的输出（按它降序排） |
| 失衡 | Daze，谁打出的失衡值 |
| 异常 | Anomaly，异常积累贡献 |
| 治疗 / 护盾 | Heal / Shield |

数据来自 remielle 的 gamesv：它每场战斗结束会往服务端 stderr 打一段

```
=== Battle Result ===
Agent  1601: [ DMG  97.26% | Daze  40.43% | Anomaly  52.68% | Heal  0.00% | Shield  0.00% ]
```

（源码 `gamesv/src/messaging/handlers/quest.zig` 的 `endBattle`）

**这条只在服务端窗口里看得到，客户端结算界面不显示。** 所以：

- `start.bat` / `play.bat` 起的服务端会**开一个可见窗口**（`server_console.py`），
  窗口里实时打印——这就是你以前看到的那个"对话框"。**别关它**。
- 同时日志会落盘（窗口 + 文件双写），所以关掉了也能在工具里翻历史战绩。
- 自己手动 `zig build serve-all` 起的：输出没落盘，工具里读不到，但那个窗口里仍有报告。

## 快捷键

| 键 | 作用 |
|---|---|
| `1`–`6` | 直接跳到第 N 个盘位 |
| `[` `]` / `↑` `↓` | 上 / 下一个角色 |
| `Ctrl+Z` / `Ctrl+Shift+Z`（或 `Ctrl+Y`） | 撤销 / 重做 |
| `Ctrl+S` | 导出 bin（浏览器下载） |
| `Ctrl+D` | 补齐空位（同套装） |
| `?` / `Esc` | 打开 / 关闭快捷键面板 |

输入框内有焦点时不触发单键快捷键（避免打字误触）。

默认存档 UID **666**（remielle `base_player_uid`）。

## 两个容易误解的点

**盘位不能互换。** ZZZ 的盘位是跟 itemId 绑死的（2 号盘只能在 2 号位），强行换位会导致
itemId 与位置对不上，写回存档出问题。所以编辑器里只能把盘子拖到虚线区**卸下**，
没有「盘位互换」。

**词条怎么数。** 总属性条形图右侧的「N词」= 该属性的副词条累计词条数：
一个副词条**出现**算 1 词，每次命中强化再 +1，所以 `add=1` 是 1 词、`add=6` 是 6 词，
主词条固定给的不计入。之前 UI 里还有个「有效词条」汇总，把攻击力%/穿透/精通都算进去，
结果对大多数角色几乎每条副词条都是"有效"，等于没指标，已经去掉——现在只保留**双暴**这一个明确口径。

## 角色 meta 字段（remielle / 协议）

| remielle 字段 | 协议字段 | 含义 | 范围 | 默认 |
|---|---|---|---|---|
| `level` | `level` | 角色等级 | 1–60 | 60 |
| `rank` | `rank` | 阶级（不是等级、不是命座） | 1–6 | 6 |
| `talents` | `unlocked_talent_num` | 影画/命座已解锁层数 | 0–6 | 0 |
| **`awaken`** | `awake_id`(14) / `awake_material_count`(15) | **潜能激发（觉醒）** | 0–6 | **6** |
| `mindscape_tab_state` | `mindscape_tab_state` | 影画页签开关（6 bit） | 0–63 | — |
| `skill_levels[]` | `skill_type_level[]` | 7 个技能等级 | core≤7，其余≤12 | — |

### 潜能激发（awakening）

资源表 `AvatarSpecialAwakenTemplateTb`，每个角色 6 层：

```
awake_id               = avatar_id * 100 + (层数 - 1)   例：1631 满层 → 163105
awake_material_count   = 已激发层数                     例：满层 → 6
```

导出 / 新增角色时**潜能激发默认给满 6 层**；在角色编辑区可用「潜能激发」下拉改成 0–6。

改存档：工具里改 → 点「部署到本机存档」。

如果角色**还在线**，工具会弹窗告诉你「要先把你踢下线」，确认后自动踢、再写入——
踢完你在客户端重新登录就是新数据，**不用自己先退出来**。

为什么必须踢：gamesv 在**登录时**先把同 UID 的旧会话踢掉，而踢的那一刻会**把内存里的旧档写回磁盘**。
所以角色挂着会话时写入 = 白改（写进去的新档会被旧档盖回去，进游戏看到的还是老的）。
真正会覆盖文件的时机是角色**下线 / 被踢 / 服务端退出**；角色不在线时**不用停服、也不用重启 gamesv**。

## 命令行生成满配存档

```bat
python gen_usd.py --fill-discs --reset-avatars
```

会备份成 `USD_666.bin.bak`，再写入：

- 全角色满级/满命/满技能
- 每人 6 件盘子（4 啄木鸟 + 2 激素朋克）并 **直接穿上**
- 全武器入包 + 自动穿专武

改完点「部署到本机存档」即可。角色还在线的话工具会先提醒「要踢你下线」，确认后自动踢完再写——
重新登录就能看到新数据，不用自己先退出、也不用重启 `gamesv`。
（工具里的「自动保存」默认关，写盘只走你亲手点的部署。）

## 添加新东西（手动输 id）

版本更新后有新角色/新武器/新套装、还没来得及重生成资源表时，可以直接输 id：

- **新角色**：角色卡顶部输入框填 id（1000–9999）→「按 ID 添加」（或回车）。名字暂用 id 占位，之后读档/重生成资源表会自动补正。
- **新武器**：武器区「或直接输入 item_id」填 id →「加入背包」→「佩戴」。
- **新套装配盘**：编辑位置里「或输入套装 id」填套装 id（如 34300），item = id + 40 + 位置；
  下拉里选了套装会自动清掉自定义 id（以最后操作为准）。

等资源表有了正式数据，点一次「重生成资源表」即可换成正式名字。

## 客户端升级后

`data.json` 是资源表快照（角色/套装/武器/**词条** id），**跟着客户端版本走**，升级后会过期：
界面左侧会显示当前版本号（`资源表（CNBetaWinX.Y.Z）：…`），对不上就点
**「重生成资源表」**（需要本机有 remielle 的 `assets/filecfg`），或命令行：

```bat
python build_data.py
```

> **新词条要手工补。** `build_data.py` 顶部的 `STATS` 是手工维护的（`assets/filecfg/*.zon`
> 只存数字 id，不带名字，remielle 也没有本地化表）。客户端加了新词条（如 3.3 的风属性伤害
> `32303`）时，要照 `gamesv/src/logic/battle.zig` 的属性枚举 + gachabase 的中文名补一行。
>
> ★ **元素伤的 id 按枚举顺序，不是按直觉**：`31503 物 / 31603 火 / 31703 冰 /
> 31803 电 / 31903 以太 / 32303 风`。2026-11 就因为想当然写成「315=以太、319=电」，
> 用户在编辑器里选「电伤」，游戏里显示成**以太伤**（物/冰也一起换错了）。
> 改完跑 `python stat_labels_test.py`（拿 `battle.zig` + 客户端 `EquipmentSuitTemplateTb.zon`
> 双向核对）和 `python element_disc_roundtrip_test.py`（写盘读回，钉住「选电伤就是电伤」）。
>
> **套装名不用手写**：`gear_io.py` 启动时会用 `data.json` 覆盖自己那份字面量，
> 所以跑一次 `sync_official_names.py --apply` 就能全局校正。

## 套装效果文案（新套装的识别依据）

编辑器里选中套装后，下拉下面会显示该套装 **2 件 / 4 件**的效果文案。数据在
`assets/suit_effects.json`，用脚本从 gachabase 的 beta 分支抓：

```bat
python fetch_suit_effects.py            :: 抓取并写入 assets/suit_effects.json
python fetch_suit_effects.py --dry-run  :: 只看不写
```

**为什么需要**：新版本刚上线时，新套装的官方中文名常常还没公布（gachabase 的 `name` 直接是
`null`，只有 `set_effects` 里的描述有文案），下拉里只能显示「套装 34300」。
效果文案就是唯一能认出它是哪套的线索——所以新套装即使没名字也不影响选、不影响写盘。
等官方名公布后跑一次 `python sync_official_names.py --apply`，名字会自动补上（效果文案不变）。

## wiki 头像 / 套装图标

界面上的角色头像和驱动盘套装图标来自 bilibili ZZZ wiki，用脚本离线抓到 `assets/`：

```bat
python fetch_wiki_assets.py            :: 全量（已存在的自动跳过，可反复续传）
python fetch_wiki_assets.py --only avatars
python fetch_wiki_assets.py --only discs
```

- 走 `Special:FilePath/<文件名>` 而不是 `api.php`（后者被限流），下载后校验 PNG 魔数，
  非 PNG 一律丢弃，所以**限流时不会把错误页存成 .png**。
- wiki CDN 有按 IP 的额度，返回 `567` 时会自动退避重试；**没抓完就再跑一次**，已下载的会跳过。
- 抓不到时前端用「彩色首字母」兜底，不会裂图。
- `assets/manifest.json` 记录实际落盘的文件（每次跑完按磁盘重建）。

## 文件

- `index.html` — 界面
- `server.py` — 本地 API（端口被占用自动顺延）
- `locate.py` — remielle / 游戏根自动探测 + 手动路径识别（换机器/换盘不用改配置）
  · `python locate.py` 看当前探测结果，`python locate.py D:\zzz\3.2` 只识别一个路径，
  `python locate.py --scan` 扫盘列候选
- `build_data.py` — 从 remielle 资源重生成 data.json（升级后用）
- `data.json` — CNBetaWin3.4.1 角色/套装/词条表（20 词条，含风伤）
- `fetch_wiki_assets.py` — 抓 wiki 头像 / 套装图标（可续传）
- `fetch_suit_effects.py` — 抓套装 2/4 件效果文案 → `assets/suit_effects.json`
- `assets/` — 头像 `avatars/<代号>.png`、套装 `discs/<套装id>.png`、`suit_effects.json`
- `gear_io.py` / `gen_usd.py` — 存档读写
- `config.json` — 路径配置（通常留空即可，靠自动探测；也可在界面「📁 路径」里指定）
- `start.bat` — 一键开局：zig build + 起服务端 + 开客户端 + 打开配盘工具（优先用随包的 `runtime\python.exe`）
- `play.bat` — 同一套流程的直连入口，带 `--check` / `--no-build` / `--no-server` / `--no-client` 开关
- `launch.py` — 探测 zig / remielle / 客户端 → 编译 → 起 serve-all → 提权拉起 `remielle.exe`
- `server_console.py` — 服务端控制台（窗口 + 日志双写；战斗伤害占比在这里实时打印）
- `pack_portable.py` — 打「内置 Python」便携包（发给没装环境的人）
- `hadal.py` — 危局/试炼/深渊的「入口 → 副本期数」（解析 Calendar.zig，读写 CALENDAR.bin）
- `smoke_test.mjs` — jsdom 冒烟测试（交互 + 可视化，需本地 `npm i jsdom`）
- `bin_roundtrip_test.py` — 写盘往返回归（改盘/新建 → bin → 读回 + 其余盘零漂移）
- `hadal_calendar_test.py` — 危局期数落盘回归（沙箱写盘、84 字节格式、rmctl 失败不写盘、报错不造目录）
- `locate_test.py` — 路径探测回归（`D:\zzz\3.2\remielle` 这种多层布局、版本目录、假阳性、预算）
- `paths_test.py` — 路径设置接口全链路（真 HTTP → 写 config.json → 立即生效 → 坏路径不写盘）
- `check_save.py` — 只读体检：撞号 / 盘位与 itemId 不符，并指出最近一份干净备份

 
test
test2
x
