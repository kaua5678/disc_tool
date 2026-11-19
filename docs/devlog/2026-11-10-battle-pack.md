# 2026-11-10 夜 · 从朋友那里收战绩（导出 / 导入 zip）

## 为什么不走 GitHub

用户问「我用 GitHub 公网下发更新，能不能也从朋友那里收战绩」。
**方向不对，别这么做**：`updater.py` 是**只读下载**（`releases/latest/download/version.json`
→ 下那个 zip），没有任何上行通道。要把朋友的数据弄进你的仓库，必须：

1. 把**有 write 权限的 token 发给每个朋友** —— 等于把整个代码仓库交出去，泄了能改你所有发版；
2. 或者他们 fork + 开 PR —— 朋友圈子里没人会配这个。

而且 `cards/` 本来就在 `pack_update.py` 的**白名单之外**（`INCLUDE_DIRS = ["assets","docs","analytics"]`），
战绩永远不会被误发进更新包 —— 这是「数据放哪」的第一个结论：**战绩可以安全地留在本地目录**。

所以走**文件**：导出 zip → 微信/QQ 发 → 对方点导入。零服务器、零凭证。

## 做了什么

### 1. `battle_pack.py`（新）

| 函数 | 作用 |
|---|---|
| `export_zip(days, include_raw, include_png)` | 打包成 zip 字节，返回 `(bytes, "战绩_YYYYMMDD_HHMM.zip")` |
| `peek_zip(data)` | 只看不写：清单 / 每天场数 / 解压后体积 / 被跳过的条目 |
| `import_zip(data)` | 写进本地存档，**永不覆盖** |

包结构（manifest 在最外层，其余与本地存档目录同构）：

```
战绩_20261110_1944.zip
    manifest.json                       kind/version/exportedAt/includeRaw/includePng/runs/files
    2026-11-10/20261110_200000_run_a/meta.json
    2026-11-10/20261110_200000_run_a/combat-log.json
    2026-11-10/20261110_200000_run_a/card.png
```

★ **为什么不复用 `save_battle()`**：那个按「现在时间」建档。
导入 11-03 的包会被写成今天 —— 必须保留包里的原始日期/目录名。

### 2. 导入的安全校验（**这块别削弱**）

别人发来的 zip 会落进你的磁盘，所以**不信任包内任何路径**：

- 只认 **`YYYY-MM-DD/<单场目录>/<文件名>` 两层**，深度写死，不做递归解压
- 日期必须 `_valid_day()`：**格式对 + `datetime.strptime` 真能解析**
  ★ 踩过：只靠 `^\d{4}-\d{2}-\d{2}$` 时 `2026-13-99` 能过，会建出垃圾目录
- 单场目录名必须 `^\d{8}_\d{6}(?:_[\w.\-]{1,48})?$`
- 文件名白名单只有三个：`meta.json` / `combat-log.json` / `card.png`
- 单文件 ≤40MB，解压后总量 ≤512MB，场次 ≤2000
- **同名目录自动加 `_2` / `_3`，永不覆盖**（重复导入不会毁掉本地那份）
- `meta.json` 导入时补 `importedFrom: "zip"` + `importedAt`，以后能区分「自己的」和「朋友给的」

### 3. 端点

```
GET  /api/battle/pack/export?days=2026-11-10,2026-11-09&raw=1&png=1    → zip 字节流
POST /api/battle/pack/import  { zipBase64, peek?: true }                → JSON
```

★ export **必须放 `do_GET`**（只读 + 浏览器直接下载），放 `do_POST` 会掉进静态文件处理返回 404
（`hadal/info`、`cleanup/summary` 都踩过这个坑）。

### 4. 前端

战绩卡弹窗新增第四个标签 **「收发战绩包」**（`#bcTabPack`）：

- ① 按天勾选（默认全选）→ 「打包下载 zip」；可选是否带 `combat-log.json` / PNG
- ② 选文件 → 先 `peek` 列出「包含 N 场 / 哪天 / 解压后多大 / 几个条目不认识」
  → 点「确认导入」才写盘。**先看后写**，不会一选文件就往里塞

## 回归

- `python battle_pack_test.py` → **24/24**
  - 空库导出 / 中文文件名 / manifest 标记
  - 导出 → 清空 → 导入往返，**日期目录保持原样**、png 字节完好、meta 字段不丢
  - `include_raw=False` 确实不带日志；按天筛选只导那天
  - **恶意包**：`../../evil.txt`、`2026-11-10/../../evil2.txt`、`/etc/passwd`、
    `C:/Windows/evil3.txt` → 全部拒绝，且**没有文件被写到存档根之外**
  - 白名单外文件名 / 更深层目录 / 非法日期（`2026-13-99`）→ 拒绝
  - 非 zip → 明确报错不抛异常；没有 manifest 的包也能认
  - **同一场的三个文件写进同一个目录**（早期版本会给每个文件建一个目录，已修）
- `node smoke_test.mjs` → **295/295**（新增 1 条：`#bcTabPack` 存在）

## 实测（真 HTTP）

```
GET  /api/battle/pack/export         → 1839 B zip, Content-Disposition 中文名正确
POST /api/battle/pack/import (peek)  → {runCount:4, days:{2026-10-31:4}, totalBytes:1376}
POST /api/battle/pack/import         → {ok:true, runs:4}
再导一次                              → 生成 4 个 xxx_2 目录（确认永不覆盖），测试后已删
```

## 给用户的用法

1. **朋友**：画完卡 → 战绩卡 → 「收发战绩包」→ 勾日期 → 打包下载 → 发给你
2. **你**：同一个标签页 → 选他的 zip → 看清单 → 确认导入
3. 导入的场次出现在「历史（按天）」里，和本地打的混在一起，`meta.importedFrom` 标着来源

⚠ 提醒朋友：**带 `combat-log.json` 的包约 2.7MB/场**，发微信前看一眼大小；
只想要图可以取消勾选「带 combat-log.json」（约 600KB/场）。

## 轻量传递（2026-11-10 用户补充要求）

> 「其实也可以用轻量的信息传递，我受到后直接本地解析也行」

对 —— 而且**日志比图片更值得传**：

- `combat-log.json` 压缩后 **~223 KB/场**（实测 8 场 14.03 MB → 1.74 MB，**压缩比 12.4%**）
- `card.png` 是已经压过的 PNG，**压不动**（~600 KB）
- 也就是说：**只传日志的包比带图的包还小**，而且收端能自己出图、换口径、做统计

所以导出时取消勾选「带卡片 PNG」即可（`png=0`）。导入后服务端会返回
`needPng` / `needPngCount`，前端弹「本地补图」按钮，逐场调：

```
POST /api/battle/cards/run  → 取回该场 combat-log.json
浏览器 parseBattleFolder → measure → renderBattleCardCanvas
POST /api/battle/cards/png  { day, id, pngBase64, summary }
```

`/api/battle/cards/png` 是**专门为这条链路加的**：它把图写回**已存在的那一场**
（不像 `/cards/save` 会新建目录），并合并 summary 里的统计字段。
`day` / `id` 过 `_RE_DAY` / `_RE_RUN`，越界直接 400。

★ 历史 tab 里早就有「重新出图」按钮（`regenRun`），所以**单场补图原本就能做**；
这次补的是「导入后批量补」，不用一场一场点。

### 实测体积（真实日志）

| | 原始 | zip |
|---|---|---|
| 8 场 combat-log.json | 14.03 MB | **1.74 MB**（12.4%） |
| 单场平均 | 2.13 MB | **223 KB** |

### 回归补充

`battle_pack_test.py` 加 4 条（共 **28/28**）：

- 轻量包（无 png）能导入，且 `needPng` 正确报出那一场
- 带图包不报 `needPng`
- **不带 png 的包明显更小** —— ⚠ 这条一开始假失败两次：
  ① 用 `k0:0,k1:1...` 这种高重复文本，zip 压到 1%，差别被淹没；
  ② PNG 用 `bytes(600*1024)` 全零，压缩后几乎不占体积。
  改成「随机浮点/字符串日志 + `getrandbits` 随机 PNG 字节」才测得准
  （`light=116KB withPng=716KB`）。**测压缩率一定要用不可压缩的样本。**

## 全链路实测

```
GET  /api/battle/pack/export        → 1839 B zip（旧 4 场），中文文件名正确
POST /api/battle/pack/import peek   → {runCount:4, totalBytes:1376}
POST /api/battle/pack/import        → {ok:true, runs:4}
再导一次                             → 4 个 _2 目录（确认永不覆盖），测试后已删
POST /api/battle/cards/png          → {ok:true, bytes:70}，meta 字段合并成功
POST /api/battle/cards/png (day=../../x) → HTTP 400 拒绝
```

## 战绩库现状

已把今晚 8 场收进 `<Documents>\盘子工坊战绩\2026-11-10\`（**20.0 MB / 8 场**，含图和原始日志）。
⚠ 注意：8 场里**只有 battle 1 和 battle 9 真正结算过**（服务端日志只有 2 次 `EndBattleCsReq`），
其余是中途退出 —— 它们的 `combat-log.json` 仍然完整（hits 都在），所以能出图，但没有结算 pb。

