# AGENTS.md — 盘子工坊（remielle 本地配装工具）

给后续接手的 agent / harness 看的约定。**改代码前先读这个。**

## ★★ 2026-12-07：式舆不做编辑 + 显式客户端路径白名单（v2026.11.52）

- 式舆/周期由用户拍板不做：客户端资源只保留当前期，历史不累积。`openHadalModal()` 过滤
  `hadal_zone_*` 编辑行，接口数据仅用于诊断；不再提供式舆短号/手填入口（朋友报「输入 63 没用」）。
- `client_exe` 显式值也只允许 `cecilia-bootstrap.exe` / `go2k.bat` / `kaysan.exe`（战斗日志）。
  写 `ZenlessZoneZeroBeta.exe` 会忽略并回退 bootstrap，不能再绕过新端专用启动链。
- 回归：`game_launch_test.py` 48/48，`smoke_test.mjs` 479/479。

## ★★ 2026-12-07：客户端启动选择必须同时认 `remielle` / `cecilia`（v2026.11.51）

- 朋友配置只有 `remielle=D:\zzz\zinni` 时，路径界面能找到 `cecilia-bootstrap.exe`，
  但 `launch.find_client()` 以前误按 legacy 回落到 kaysan / 原版游戏 exe。
- 用户拍板：**自动启动只认 `cecilia-bootstrap.exe`**。旧 `remielle.exe`、`kaysan.exe`、原版游戏
  一律不做兜底；找不到 bootstrap 就报错并停止。显式 `client_exe` 覆盖保留给明确的战斗日志用途。
  `game_launch_test.py` 钉住朋友布局与「没有 bootstrap 不启动」，47/47 通过。

## ★★★ 2026-12-07：安装版本与存档格式分开判定（v2026.11.50）

- `server.apply_paths()` 的 `PATH_EDITION` 只描述服务端安装版本；实际读写格式必须再看显式 `SAVE_DIR`：
  `edition_of_save_dir(SAVE_DIR)` 有结果时覆盖 `SAVE_FORMAT`。装着 cecilia 时打开旧档沙箱/备份，
  仍应按 `USD_<uid>.bin` 读取；以前被覆盖成 cecilia，首个 `/api/gear` 会错找 `<uid>.bin` 并 404。
- 备份目录只读 guard 必须先于 bin 重建：无效工作集不能盖住「备份目录禁止写入」的确定 400。
- `online_kick_test` 用临时 legacy 根隔离本机 cecilia 环境；`app_profile_test` 只复制 Preferences/Sessions，
  不复制运行中 Edge 锁住的缓存。这两项是测试环境修复，不改变产品行为。
- 全量验收：24 个 Python 入口 + `smoke_test.mjs` 全绿（前端 481/481）；详见当日 devlog。

## ★★★ 2026-12-09：盘子工坊同时支持旧端与新端

旧端（xeon `remielle-legacy` 分支）和新端（cecilia / remielle2）是两套并行服务端，朋友的新版分支可能仍基于旧端。盘子工坊的端点必须双向支持，按当前实际存档/服务端格式分流。

- 旧端危局：要求旧端服务端在线且 `rmctl.exe` 可用；调用 `mod-hadal-entrance` 修改内存，并写 `CALENDAR.bin` 保留重启后的值。
- 新端危局：改服务端工作目录中的运行时 `cecilia.zon`，不依赖 rmctl；写完后重启服务端生效。
- 双端并存时，不能因为 `rmctl` 缺失或旁边存在 `cecilia.zon` 就跨端回退；用 `SAVE_FORMAT` 判当前目标端，资源与日历读取也传入对应源码根。
- 两端能力差异在 UI 明示；旧端的 CALENDAR/rmctl 回归不能静默跳过。式舆编辑仍按用户已确认的产品决定处理。

---

## ★★★ 2026-12-06：新端（已改名 cecilia）跟到 3.5.1 —— 存档 **v10 → v15**（改这里之前先读这条）

- 上游 **改名**：`CovenantOfDayat/remielle` → `CovenantOfDayat/cecilia`（2026-11-29）。
  仓库/可执行文件/配置全是 cecilia：`cecilia.exe`、`defaults/cecilia.zon`、
  **`cecilia-storage/players/<uid>.bin`**、客户端补丁 `thaumiel` → `harp`。**不是换端，是改名 + 升版。**
  旧名 `remielle-storage` / `defaults/remielle.zon` 仍要认（`locate.NEW_STORAGE_DIR_NAMES`）。
- **存档 `file_version` 10 → 15**：v11 bits u32→u64(+skin)、v12 +form+big_scene、v13 +cur_floor_id、
  v14 +keymap、v15 +global_flags。`player_storage.LAYOUTS` 里 **10..15 全认**，
  写盘**沿用原档版本**（服务端只认自己那个 `current_version`）。
  ★ 这和「旧端 protobuf 不能转新端」是两回事：**同代增量可以互转**，「3.5.0 存档只能留旧端」说的是旧端。
- ★★ **`ShowWeapon.Status` 只有 0 / 1 / 3**（`packed struct(u2){unlock,enable}` 的位模式，2 是空洞）。
  2026-11-14 那版写的 2 是**错的**，写出来的档让上游 `print-player` panic: switch on corrupt value。
  现在 `SHOW_UNLOCKED_ENABLED = 3`，`pack_bits` 把历史值 2 按原意收敛到 3。
- ★★ **新端 v11 起有装扮**（`bits.dressed_skin_id`）、v12 起有形态（`form_index`）。
  「新端没有 skin 字段」是 v10 的结论，**已过期**；UI 装扮面板对新端开放。
- ★★ **验证写盘必须用真 `cecilia.exe print-player`**（`F:\3.2\cecilia\zig-out\bin\cecilia.exe`），
  自己对读是发现不了位域错的（`ShowWeapon=2` 就是这么抓到的）。
  `player_storage_test.py` 第 14 节已内置这条交叉验证。
- ★ 上游已知 bug（**别去适配**）：`loadFromFile` 读 **17** 段 vector，但
  `std.Io.File.Reader` 的 iovec buffer 只有 **16** 个 → **键盘键位和鼠标键位都非空**时
  `print-player` 自己 panic（`index out of bounds: index 16, len 16`），它自己 `pack-player`
  打出来的档也读不回来。我们原样透传；测试里钉成断言，上游修了会变红。
- `hadal.py` 数据源已走 `_zone_source()/_zone_rows()`：`filecfg/*.zon` 与 `TemplateTb/*.bin` 都读。
  **别在调用点再各写一遍 .zon 的正则**（以前只认 .zon，新端会静默读到空表）。
- 新端**仍然没有**：ctl/rmctl、战斗结算 pb。
  ★★ 2026-12-06 补：新端**也没有 `gamesv/` 和 `Calendar.zig`** → `hadal.entrance_names()` 以前直接读空，
  危局面板整块点不了（用户报的）。现在 `hadal._legacy_root()` 先找**有 gamesv 的那份源码**，
  找不到才用新端自己的 `src/Configuration.zig`（**两端入口下标是同一套**）。
  `save_calendar()` 在新端**直接 raise**（新端源码 0 处引用 `CALENDAR.bin`，写它不认的文件=骗人）。

  ★★★ 2026-12-06 **重大订正**：**新端能改危局，而且不用重编译**（以前那条「只能改
  `defaults/cecilia.zon` 重启」是**错的**，害得新端用户完全没法用这个功能）。
  根因在 `cecilia/src/main.zig:184-190`：

      var conf: Configuration = .defaults;        // ← 编译期内嵌的默认值
      try conf.updateFromFileOrExit(io, .{          // ← 运行时再读一次文件
          .path_cwd_relative = config_path_maybe orelse "cecilia.zon",
          .exit_if_not_found = config_path_maybe != null,
      });

  也就是说**每次启动服务端都重读「工作目录根下」的 `cecilia.zon`**，它覆盖编译期默认值。
  ★ 实测确证（本机 2026-12-06，别再推翻）：
    ① 把 cwd 那份写成语法错误 → 服务端立刻 `error: cecilia.zon:1:8 ...` 退出（每次启动都重读）；
    ② 把 cwd 那份 `.tag` 改成 `CNBetaWin9.9.9` → **运行中**的服务端
       `/query_dispatch?version=BOGUS` 立刻回 `Supported version: CNBetaWin9.9.9`（真驱动行为）。
  ★ `defaults/cecilia.zon` 才是**编译期内嵌**的那份（`@import` 进去的，改了**要**重编译）；
    运行时该改的是**根目录**那份（改了**不用**重编译）。两者别搞混。
  ★ standalone 整合包 README 里「cecilia.zon 是编译期内嵌，改了必须重编译」**也是错的** ——
    包里 `server\cecilia.zon` 就是运行时配置。
  ★ 现在的实现：`hadal.save_new_edition_zones()` **就地定点替换**目标入口那一行的 `.id`，
    **其余字节一个不动**（.zon 里还有 .version.hotfix = 客户端热更清单，冲掉会重下几个 GB）；
    原子写 + 先备份 `.bak`；`defaults/cecilia.zon` **不写**（写了等于骗人说"生效了"）。
    写完**必须重启服务端**才生效（配置是启动时读的，没有热重载）。
  ★★★ 2026-12-06 **端到端已实机验证**（用户原话：「改了，有效」）——
    这是本项目第一次拿到「工具改→写盘→重启→**游戏里真的换期**」的完整链路证据：
    · 普通危局第 1 期改 `690511`（短号 **51**）→ 游戏里 51 期；
    · 绝境第 1 期改 `6905621`（短号 **56**）→ 游戏里 56 期。
    · 真机 `.bak` → 现状 **逐行 diff：改动 1 行 / 总 51 行，行数不变，
      `.version.hotfix` 12 行逐字一致**（不会触发客户端重下几 GB）。
      ⇒ 「就地定点替换」的设计是对的：不是重生成整份配置，是在原文件上换一个数字。
    ★ `.bak` 是**每次写盘前**覆盖生成的，只保留**上一次**状态（滚动备份，符合设计）。
  ★ `/api/hadal/info` 新增 `zonSupported/canSet`；前端按 `zonSupported` 分流提示文案，
    「改期数」按钮**不再**因为「没有 rmctl」被禁用（新端改的是文件，服务端没跑也能改）。
  ★ 回归：`hadal_new_edition_test.py`（18 条，含**真 cecilia.exe 读得进去**那条验证）。

  ★★★ 2026-12-06（同日追加）：**「必须重启」不是可选项，是必然结果**
  用户原话：「作为工具，我们不该觉得踢在线角色是代价，应该认为这是上游决定的，
  修改必要之路。我们能改就是对的，这不是代价，这是必然，因为你做不到避开代价。」
  → 工具**直接提供重启**，不弹「要不要踢人」的二选一（那是没有意义的权衡）。
    `POST /api/hadal/restart` → `remielle_patch.restart_server_new_edition()`：
    停 → 起 → 等就绪。新端**不需要重编译**（服务端就是那个 exe 本身，改配置不用编）。
    ★ 关键：起服务端的 **cwd 必须是 cecilia 根** —— 它是按**工作目录**找 cecilia.zon 的，
      cwd 不对 → 读到别的目录的配置 → 改了不生效而且**不报错**。
    ★ 日志写到工具自己的 `logs/` 目录，不往 cecilia 源码树里丢文件。

  ★★★ 短号口径：**一条规则 —— 第 4、5 位**（2026-12-06 用户拍板
  「这个搜索只从 4 号位开始搜索不就行了」）
  · `短号 = zone_id[3:5]`，**不分长度**：`69001`→`01`、`690041`→`04`、`6905411`→`54`、
    `6905421`→`54`、`690031`→`03`。实现只有一份：`hadal.zone_short()`，
    `zone_short_for_entry()` 只是**别名**（委托，不是第二份实现）。
  · ★★ **撤回我 2026-12-06 早先那条错结论**：「普通危局一律取第 4、5 位会让
    `69001`~`69009` 全撞成 `00`」。**那是错的** —— 它们的第 4、5 位是 `01`~`09`，根本不撞
    （错因：把「去掉 690 取后两位」和「取第 4、5 位」数错了位）。
    实测全部 **200 个 zone**：旧的按长度三分支 vs 新的单规则，**0 处差别**。
  · 唯一的真冲突是 **5 位 vs 6 位**（`69003`/`690031` 都是 `03`、`69027`/`690270` 都是 `27`）
    —— 但那是 6 位格式 `690+短号2+种类位1` **本来就设计成同短号**（同 `690521`/`690522`），
    不是取位取错。用 `ambiguous` 表达「多候选」，**不算错误、不禁用按钮**。
  · ★ 短号**只在本入口内唯一**，解析必须限定在本入口候选里找。
  · 后端在 `options[].short` 里给好，前端**别自己切字符串**（`server._with_shorts`）。

  ★★★ 2026-12-06（第三段）：**普通危局也能改** + 三个真 bug
  用户连报三件：「普通的我改了没用」「改一次后 zon 变灰」「回车后手填框没同步」。

  ★★ **Bug 1：普通行不能发 {short}** —— 前端以前是
    `c.short ? {short} : {index, zoneId}`，普通行用了短号 → `c.short` 有值 → 发 {short}
    → **后端把 short 当绝境解析**（`resolve_zone_short` 只查绝境候选）→ 改的是绝境那行。
    而且普通/绝境短号**会撞**（都是 "54"）。
    现在：`readChanged` 每项带 `adv: true/false`；提交 `c.adv ? {short} : {index, zoneId}`，
    **只有绝境行才发 short**。

  ★★ **Bug 2：短号「不唯一」≠「没这个短号」** —— 普通危局 trial_1 的 56 个候选里
    有 2 组冲突：`69003`/`690031` 都是 "03"，`69027`/`690270` 都是 "27"。
    （5 位老格式取「去掉 690」，6 位新格式取「第 4、5 位」，这个号上正好相同。）
    以前 `badShort: !hit`（`find` 只取第一个）→ 命中不到 → **按钮禁用 = 变灰**，
    而且提示写「绝境里没有这些短号」——对普通危局是错话。
    现在：统一 `resolveShort()` 返回 `{hit, bad, ambiguous}`；
    `ambiguous` **不算错误**（提示列出候选 + 说明可在手填框里改），**不禁用按钮**，
    并且回落到手填框/下拉的值。

  ★ **Bug 3：回车后手填框要同步** —— `applyShort()` 现在**下拉和手填框都填**同一个 id
    （短号 ↔ 下拉 ↔ 手填三者同步，用户可以在两个框里改）。
    连带修：短号框里留着的字不再盖掉用户后来在下拉里的选择
    （判据：短号解析出的 id == 下拉当前值 → 视为同一件事）。

  ★★★★ 2026-12-06 **最终定论**（探针 + 客户端实测三轮，别再推翻）：
  **客户端的危局入口清单是它自己资源表写死的，只有 5 个位置**：
  「危局强袭战·试炼·第1/2/3期」+「木桩本」+「危局强袭战·绝境·第1期」+「关闭」
  （用户截图）。服务端 `.zon` 里配的另外 9 个入口（adversity_2/3/4 + 5 个式舆/节点）
  **客户端根本不读** —— 改了不显示、也不报错。

  · 资源表实测（3.5.1，599 行）：
    普通 group_id=1001 → entrance 9/10/11/12/21
      （ent 9 有 56 个 zone：5 位老格式 69001~69041 + 42~54 期；10/11 各 2 个；12/21 各 1 个）
    绝境 group_id=1002 → entrance 16/17/18/19
      （**ent 16 有 12 个：42~53 期**；17/18/19 各 1 个：54/55/56「困难」期）
  · ★ **客户端读的是 trial_1/2/3（试炼1/2/3）和 adversity_1（绝境1）** ——
    实测：把 adversity_1 配成 690512 → 游戏里立刻显示「异构·库萨里库」（= 51 期）。
  · ★★★★ 2026-12-06 **绝境最终定论**（用户实测「只渲染1个啊」+ 客户端实测，
    **取代上面那条「归属匹配」**，别再推翻）：
    **① 客户端绝境只渲染 1 个位置**，读的就是 `entrance_id=16`（adversity_1）那一格。
       ent17/18/19 那三项**客户端压根不发请求** —— 配什么都看不见。
       上游默认配了 4 个绝境入口也只显示 1 个，就是这个原因。
    **② 那一格不校验 zone 自己的 entrance 归属**（决定性证据 = 用户那次实测：
       给 7 个入口配**名字互不相同**的 zone，绝境那格显示的是「异构·库萨里库」
       = 配给 **ent16** 的 690512 —— 客户端只按「这一格的 entrance_id」取 zone_id）。
    **③ ⇒ 54/55/56「困难」期（6905421/6905521/6905621，归属 ent17/18/19）
       直接写进 ent16 就能显示。写 ent17/18/19 纯属白费。**
    ⇒ 实现：`hadal.adversity_options()` 把**全部 15 个候选（42~56）的 index
       一律设成 16**（`primary`），`indexes` 也只返回 `[16]`；
       `server._entry_indexes()` 对绝境只返回 `[16]`；
       写盘只动 `boss_challenge_adversity_1` 那一行。
       **跨入口配置不再给 warning**（旧文案说「客户端不认这个 zone」是错的）。
    ★ **撤回 2026-12-06 早先那条错结论**：「客户端要求 zone 的 entrance 归属匹配，
       归属对不上就丢掉」。**那是错的** —— 客户端只有一格，ent17/18/19 **根本没人去取**，
       「看不见」和「归属校验」在现象上完全一样，当时的探针区分不了。
       服务端侧也没有这个校验：`src/commands/quest.zig:127` 的 BeginHadalBattleCsReq
       只用 zone_id 查表；`src/templates.zig:399` 的 isFreeTraining 只看 entrance_id==901。
    ★ 回归：`hadal_calendar_test.py`(70，钉「候选 15 个 / index 全是 16 / 短号 54 和 56
       都认得出」) + `hadal_new_edition_test.py`(33，钉「写 56 只动 ent16 一行」)
       + `smoke_test.mjs`(509)。
  · ★ **每个入口各写各的，绝不能「写全部」** —— 写成同一个 zone 客户端会**合并成一处**
    （用户实测：「游戏里本来显示3个普通…改了这次后变成1个普通了」）。
  · ★ 用户造「新的 trial 入口让绝境显示 3 处」的创意：**服务端可行、客户端不可行** ——
    协议层 `entrance_id` 是 u32 能传任意值，但客户端只渲染它表里写死的那 5 个位置。
    要显示更多绝境必须改客户端资源包（.blk 解包→改→重打包+过校验），
    超出工具范畴，且每次游戏更新都要重来。

  资源表实测：短号 42~54 全挂 entrance 9（trial_1），55→10、56→11、57→21；
  上游 3.4.x 也只配了 trial_1 一个（`git show 5af610b:defaults/cecilia.zon`）。
  → 游戏里普通危局也只显示一处、客户端认哪个 entrance 读不出来 →
  **改普通危局时 trial_1/2/3 全写成同一个 zone**（`hadal.trial_indexes()` +
  `server._entry_indexes()`）。
  ★ 绝境**不同**：客户端只读 ent16 那一格，绝境**只写 ent16**（不写全部 4 个）——
    见上面「绝境最终定论」。

  ★★★ 2026-12-06 **重复行必须去重**（真 bug，用户报「改了没用」的第三种成因）
  · 症状：配置里同一个 entrance 写了多行（同事做实验时给 `adversity_1` 写了 4 行）后，
    在工具里改期数 → 写进去了 → 但**界面读回来还是旧值** → 用户看到「改了没用」。
  · 根因：**读写口径相反**。写侧 `pat.search` 改的是**第一行**，
    读侧 `out[idx] = ...` 是 **last-wins**（取最后一行）→ 写完一读就自我推翻。
  · 另一层害处：`HadalEntranceList` 是**定长** `Configuration.Hadal.EntranceId.count = 14`
    的 `multi_array.Bounded`（`src/protobuf/pack.zig:264`），
    `src/commands/hadal_zone.zig:13` 用 `addOneAssumeCapacity()` 逐条塞 →
    **超过 14 条 = 越界内存损坏**，服务端一开危局就炸（同事第一版写了 16 行）。
    所以重复行不只是白占额度，还是**崩溃隐患**。
  · 现在：`hadal.new_edition_zones()` **first-wins**（和写侧同口径）；
    `hadal._dedupe_zone_lines()` 在写盘前把重复 entrance 收敛成**一行**（保留第一行 = 刚改的那行），
    返回里的 `deduped` 字段报去重计数；**只有重复行、值没变时也要落盘**（否则脏配置永远清不掉）。
  · 回归：`hadal_new_edition_test.py`（47 条，第 14 组 7 条钉去重、7.5 组 10 条钉短号单规则）。

  ★★★ 短号输入框：**回车即生效 + 自动选中下拉**（2026-12-06 用户报
  「我输入56，回车后并没有自动填充和自动选择」）
  以前只挂 `oninput`/`onchange`，**没挂 keydown** → 回车什么都不发生。
  现在：回车 → 解析短号 → **自动把下拉选到对应项**（界面上立刻看得见选了哪一期）→ 刷新预览；
  失焦也补一次（有人不按回车直接点别处）。绝境行用 `.hd-adv-short` 专属 class
  （加了普通行的短号框后 `.hd-short` 不再唯一）。

  ★★ `stop_server()` 判「停了没」要**看进程**，不能看端口（2026-12-06 抓到）：
  进程刚 kill 掉，端口还挂在 TIME_WAIT（netstat 里还看得到）→ 用 `server_running()`
  （查端口）判 → 误报「没停下来」→ `restart_server` 直接放弃 → **改了期数却没重启**。
  现在用 `_running_server_pids()`（查进程名）。

  ★ `remielle_patch_test.py` 是**旧端专属**测试：用 `rp.remielle_root()` 会拿到
  **cecilia**（locate 按 save_dir 定版），而新端没有 gamesv/ → 整个测试跑不了。
  现在测试内用 `legacy_root()` 显式找旧端（认 `gamesv/src/logic/Calendar.zig`）。
  ★★★ 新端种子档（2026-12-07 **最终口径**）：仓库里的 `default_save.bin` **就是新端 v15**，
  源自 **`C:\Users\kaua\Downloads\USD_666 (39).bin`（含 1691 休琪那份）**：
  **43 角色 / 70 音擎 / 367 盘（236 穿着 + 131 背包）/ 含休琪，17330 字节**。
  `loadDefaultSeed()` 载入即用、**不做任何转换**。（详见本文件下面那条 + devlog 2026-12-07（四）（五）。）
  （历史：曾经「旧端档直接 POST → 被拒 → 红字」→「新端不发、提示没配套种子档」→
   「一律发后端现场转换」；用户第四次纠正：「把默认直接转化为新端，然后把新端存为默认不就行了，
    为什么要找兜底还要转化呢」。**别再改回运行时转换。**）
  旧端档的自动转换能力仍在 `/api/bin/upload`（用户自己「导入 bin」时用），不是种子档的逻辑。
- ★★ **服务端产物也叫 `cecilia.exe`，不是 `remielle.exe`**（2026-12-06 用户报「启动不了」）。
  `F:\3.2\cecilia\zig-out\bin\` 里只有 `cecilia.exe`。`server_console.build_server_cmd()`
  以前写死 `zig-out/bin/remielle.exe` → 永远找不到 → **退化成 `zig build`（只编译不启动）** →
  日志只剩 `start` / `exit 0` 两行、客户端连不上 20501/12401。现在按 `cecilia.exe` → `remielle.exe`
  逐个找，都没有才回退编译并**明确喊出来**。新端起服务端就是 `cecilia.exe serve`。
- ★★ **测试不许弹窗**（2026-12-06 用户报「每次测试都打开 4 个窗口还把我拉到前台」）：
  任何 `Popen(server.py)` 的测试都必须同时带 `DISC_TOOL_NO_BROWSER=1`（否则 `server.py`
  会 `webbrowser.open()` 开标签页）和 `creationflags=CREATE_NO_WINDOW`（否则闪控制台）。
  `update_chain_test` 里有条**静态扫描**守着这条，新测试忘了会自动红。
  ⚠ 别用 `Get-Process msedge` 的计数当判据（Edge 自己会起后台进程）。
  `kick_player` 在新端返回 `noCtl`（诚实说踢不了），前端据此弹「先退角色」的确认框。
- 3.5.1 新端模板**已经有** `BuddyBaseTemplateTb` / `AvatarSkinBaseTemplateTb`（3.4.x 没有），
  `build_data._build_from_tb` 是「有则读」。
- 细节、逐版本字节表、两个 bug 的来龙去脉见 **`docs/devlog/2026-12-06.md`**。

- ★★★ **服务端「在不在跑」只有一份实现：`launch.server_running()`**（2026-12-07 真 bug，用户报
  「zig build 这个为何每次进去都要编译 / 编完了又进不去游戏」）。
  `app.server_running()` / `remielle_patch.server_running()` / `hadal.is_server_running()`
  以前**各写了一份**「只看 ctl UDP 15810」的判据 —— 新端（cecilia）**没有 ctl**，15810 永远不通 →
  永远判「没在跑」→ `app` 每次走 `start_game_stack()` → `launch.py` 无条件 `zig build` →
  install 要覆盖**正在运行**的 `zig-out/bin/cecilia.exe` → Windows 拒绝
  （实测 `failed updating file ... AccessDenied`，Build Summary 4/6，退出码 1）→ `launch.py` return 1
  → 服务端没起、客户端也没开 = 「编完了又进不去游戏」。**这三个函数现在都只是委托**，别再把探测写回去。
  判端统一走 `launch.detect_edition()`（传目录按目录判；不传就按 `locate` 解析的当前 remielle）。
  端口口径：**新端 TCP 12401+20501**（`NEW_TCP_PORTS`，`NEW_UDP_PORTS` 是空的）/ 旧端 UDP 20501+15810。
- ★★ **服务端在跑时绝不 `zig build`**（新端服务端就是那个 exe 本身）。`launch.py` 现在：
  ① 服务端在跑 → 跳过编译并说明原因（`--force-build` 才强试）；② 没在跑也比 mtime
  —— `needs_rebuild()` 只在 exe 缺失或**比源码旧**时才编（`newest_source_mtime()` 扫
  build.zig/build.zig.zon/src/*.zig/defaults/*.zon/assets/*）。用户原话「这个为何每次进去都要编译」。
- ★★★ **启动时不能拿输入框里的 666 去读档**（2026-12-07 用户报「我已经转化过了，为什么不直接加载默认新端」）。
  新端存档是 `cecilia-storage/players/**1.bin**`（服务端分配 uid=1），而 `loadData()` 以前写死
  `+saveUid.value || 666` → `/api/gear?uid=666` **404** → 回退草稿 → 回退**旧端种子档** →
  屏幕上打出「默认档是旧端存档，已自动转成新端格式」。用户的真档（67 角色/109 音擎/500 盘）一次没读过。
  现在：`GET /api/saves` 列出目录里真实的 `<uid>.bin`，前端 `resolveBootUid()` 按
  **「用户手填过（`G.uidTouched`）> /api/saves 的最新那份 > 666 兜底」**挑 uid，
  读到后把输入框同步成那个 uid。显示文件名一律走 `saveFileNameLabel(uid)`
  （新端 `1.bin` / 旧端 `USD_666.bin`）；导入识别 `/(?:USD_)?(\d+)\.bin$/`。
  ★ 遇到「明明有档却不加载」，先看启动日志有没有那行「已自动读取本机存档（…）」——
  没有就是 uid 没对上，别去怀疑转换器。
- ★★★ **`default_save.bin` 现在就是新端 v15**，来源是**含 1691 休琪的那份**（17330 字节）：
  `C:\Users\kaua\Downloads\USD_666 (39).bin`（28665B，sha `b3d90304…`，= 仓库里的
  `default_save_legacy.bin` 旧端样本）转出来的：
  **43 角色 / 70 音擎 / 367 盘（236 穿着 + 131 背包）/ 含休琪（60 级 · 0 命 · 音擎 14169 精1 · 6 件盘）**。
  ★★ **三份档别再搞混**（2026-12-07 用户明确「我要休琪的，这个才是新的」）：
  | 文件 | 角色 | 1691 休琪 | |
  |---|---|---|---|
  | `Downloads\USD_666 (39).bin`（28665B） | 43 | **有** | **要的就是这份** |
  | `F:\3.2\remielle\Persistent\LocalStorage\USD_666.bin`（28190B） | 44 | 没有（多 1441/1471） | 历史上传，不是最新 |
  两份共有 42 个角色里 **24 个内容不同** —— 不是版本号差别，是两个不同的档。
  换种子档的规矩：① 先问清楚是哪一份（用户会直接说特征，如「有休琪的」）；
  ② 转完**逐角色逐字段核对**（等级/命座/收藏/音擎 id+精炼/6 盘位的 itemId+主副词条 key+base）；
  ③ 必须过真 `cecilia.exe print-player` + `pack-player`。
  ★ `print-player` 里休琪的音擎显示 `...` 是**正常的**（新端 `weaponName` 是内部代号
     `Weapon_S_1691`，cecilia 没有中文名表），工具里读到的是正确的 `uid 70 → 14169`。
  ★★ `cecilia` 的 `initDefaults()`（`Storage.zig:632`）会造出「**全角色满命 + 500 盘全在背包 + 0 穿着 + 0 戴音擎**」
  的档 —— 看到这个组合就是**服务端初始档**，不是任何人的进度（`players/1.bin` 2026-12-06 那份就是）。
  `loadDefaultSeed()` **不再走转换**，
  日志是「已载入默认档（新端 v15）」，**不该再出现**「旧端存档 / 已自动转成新端」。
  转换能力保留在 `/api/bin/upload`（用户自己拿旧档「导入 bin」用）。
  ★ 旧端测试/沙箱用**另一个文件** `default_save_legacy.bin`（旧端 protobuf 样本）；
     别再拿 `default_save.bin` 当旧端夹具 —— 一换就红 8 个测试。
- ★★ **转换器的潜能激发有两条会写出「服务端读不进去」的档**（2026-12-07 用真 `cecilia.exe`
  `pack-player` 抓到的，报 `avatar "Koleda" awake cannot be enabled`）：
  ① 开关 true 但层数 0 → `avatar_awake_enable_invalid`；② 层数 ≠0 但新端
  `AvatarSpecialAwakenTemplateTb` 里没有这个角色 → `avatar_awake_level_invalid`。
  现在 `migrate_legacy.convert()`：层数从 `awake_material_count(15)`/`awake_id(14)` 读（和 `gear_io` 同口径）、
  层数 0 就关开关、过一遍新端模板（没模板归 0），两类都进 `report.dropped`
  （`awake_switch` / `awake_no_template`）。`migrate_legacy_test` 有 3 条钉着。
- ★★★ **打包白名单漏文件 = 装完 ModuleNotFoundError**（2026-12-07 发版前抓到：`migrate_legacy.py`
  没进 `pack_update.INCLUDE_FILES`，而 `server.py` 的 `/api/bin/upload` 会 import 它 →
  用户装完点「导入 bin」直接崩）。同类坑 2026-11-19 也踩过（player_storage / gear2_io / template_tb）。
  现在 `update_chain_test.py` 有**静态扫描**：解析 server/app/launch/updater/pack_*/server_console 的
  `import`，凡是本机存在同名 `.py` 的必须出现在白名单里，漏了自动红。**新增被 server import 的模块记得加**。
- ★★★ **三种安装形态的标志文件完全不同**（2026-12-07（下）朋友报「扫描不到新端」的真因）：
  | 形态 | 目录里有什么 |
  |---|---|
  | 源码树 | `assets/TemplateTb/*.bin`、`defaults/cecilia.zon`、`src/` |
  | **standalone 整合包**（`cecilia-351-standalone.zip`，群友发的） | 只有 `cecilia.exe` + **根目录 `cecilia.zon`** + `cecilia-storage/players`，**没有任何源码标志** |
  | 散装 | 只有 exe 和/或 storage |
  `edition_of()` 以前只认源码标志 → **整合包被判成旧端** → `save_dir_in` 推成
  `Persistent/LocalStorage`（不存在）→ 用户看到「扫到了但用不了」。
  现在：**根目录的 `cecilia.zon`/`remielle.zon` 也算新端标志**，并且 `cecilia-storage/players`
  本身就是旁证。**以后任何「按目录判端」的地方都要把 standalone 算进去。**
  `locate_new_test` 有 4 条钉着（根目录 zon、save_dir_in、扫盘给可用目录、edition 报 remielle2）。
- ★★ **`launch.py` 的行 `[*] 服务端 : 没在跑` 有过两个误报**（都已修，`game_launch_test` 45 条守着）：
  ① `config.remielle` 还指旧端源码（两代同装常态）→ 只按目录判端会同 UDP 15810 → 永远不停 →
     现在再看 `config.cecilia` / `save_dir` 旁证；
  ② 新端以前要求 http 12401 与 gateway 20501 **都**监听才算跑 → 少一个就判死 → 现在 gateway 在一个就算在跑。
  这行现在会印判据：`（按新端判：TCP 20501=y 12401=y）`，排障先看它。
- 发布流程：`python pack_update.py --notes "…"` → 产出 `_release/update_<ver>.zip` + 根目录 `version.json`
  → `GH_TOKEN=… python gh_upload.py --repo kaua5678/disc_tool --tag v<ver> --assets version.json _release/update_<ver>.zip`
  （本机没 gh CLI，`pack_update --publish` 走不通）。发完用 `updater.check_update()` 模拟旧版本验一遍。
  ★ 本机 `github.com/.../releases/latest/download/version.json` 直连**会超时**，靠 `api.github.com` 那条兜底，约 47 秒。
- ★★ `launch.py main()` 里以前写 `if not (args.no_build and rmctl.is_file())`，而 `rmctl` 只在**旧端**
  分支赋过值 → 新端带 `--no-build` 一点就 `UnboundLocalError`（`app.start_client_only()` 正好走这条，
  即「服务端在跑，只开客户端」100% 崩）。现在按端取 `built_exe`，不再引用可能不存在的 `rmctl`。
- `remielle_patch.stop_server()` / `_server_process_names()` 也按端取进程名：新端 `cecilia`/`remielle`，
  旧端 `remielle-gamesv`（以前写死旧名字 → 新端「重启服务端」等于没重启）。

### 2026-12-06（下）· 现场三件事：两条启动链 / 旧档只读 / 改名后的路径（必读）

- ★★ **两条客户端链互斥**：`kaysan.exe` → 注入 `zzzanalpromax.dll`（战斗日志）；
  `go2k.bat` / `cecilia-bootstrap.exe` → 注入 `harp.dll`（连 cecilia）。**只能开一个**。
  `launch.find_client()` 已按端版本自动挑（新端优先 `cecilia-bootstrap.exe`）；
  想临时开战斗日志链录数据就在 config 写 `"client_exe": "kaysan.exe"`（显式值优先）。
  战斗日志 DLL 要针对 3.5.1 重新逆向 —— **不归工坊**，别在这儿改。
- ★★ **旧启动器已改名**：`remielle.exe` → `remielle.exe.legacy-350`、`thaumiel.dll` → `.legacy-350`。
  所以 `GAME_MARKERS` 必须有 `cecilia-bootstrap.exe` / `harp.dll`，只靠 `remielle.exe` 认不出游戏根。
- ★★ **两代会同时装着**（旧端源码留着查旧档）。这时 `config.remielle` 可能还指旧端，
  而 `save_dir` 已指 `cecilia-storage/players` —— **只看 remielle 定版本会按 protobuf 去读 v15，必炸**。
  `locate.edition_of_save_dir()` 已改成「先按 save_dir 定版」，并把 remielle 自动切到 `config.cecilia`。
  `config.json` 里 `remielle` 和 `cecilia` 两个键**都留着是对的**。
- ★★ **备份目录只读**：`_pre_351_legacy_*` 等（匹配 `_pre_`/`backup`/`backups`）下
  `/api/bin/build` 的写盘直接 400 拒绝，**force 也不放行** —— 那是唯一的回滚点。
  旧档（`USD_666.bin`，protobuf）能**只读**解析查看（44 角色/70 音擎），但**不能迁到新端 v15**。
- ★ `find_zig()` 改成按 `build.zig.zon` 的 `minimum_zig_version` 挑：cecilia 要 **0.17.1**
  （3.4.x 时代是 0.17.0，**别写死**）。本机 PATH 上是 0.16.0，以前 PATH 优先会编不过。
- `cecilia-storage/players` 空目录 = 还没登录过，**不是路径错**。
- 回归：`player_storage_test`(104) · `locate_new`(43) · `build_data`(58) · `server_new`(29) ·
  `smoke_test.mjs`(447) · `hadal_calendar`(59) · `game_launch`(22) + 旧端全套（locate 28、
  paths 41、bin_roundtrip 16、…）。

## ★★★ 2026-12-07：朋友那台「原生解压就用不了」—— cecilia 起不来的四种成因 + 只读诊断脚本

用户原话：「他没改动，原生解压进去打开脚本就用不了」「他目前使用了别人的服务器和启动器，
我们要写诊断脚本就不能占他的端口，也不能抢已有服务端的网络循环」「他估计没有外面这层解压的包了，
他直接把里面的两个文件夹和脚本放进游戏根目录了」。

截图症状：启动器打印 `cecilia started, pid 26104`，然后 `12401/tcp listen: NO` /
`20501/tcp listen: NO` 刷满屏，服务端始终不监听。

- ★★ **`cecilia started, pid XXX` 证明不了 cecilia 起来了**：`Invoke-Detached` 走的
  WMI `Win32_Process::Create` 返回的是**外层 `cmd.exe` 的 pid**（本机实测）。判「起没起来」
  只能看端口 + `.err` 日志。
- ★★★ **「pid 打出来了但端口永不监听」只有四种成因**（都在本机复现过）：
  1. `cecilia.zon` 解析失败 → `error: cecilia.zon:1:4: … invalid token`；
  2. 存档根打不开（`cecilia-storage` 是个同名**文件** / 不可写）→ `failed to open storage root … NotDir`；
  3. 端口被别的进程**独占** → `NTSTATUS=0xc0000022 (ACCESS_DENIED)` + `failed to initialize http server`；
  4. **隐藏子进程看不见那个目录**（映射盘 / 别人的用户会话 / 权限）→ 连 `cd /d` 都失败，cecilia 从没被调用，
     所以 `.err` 是**空的**。
  ★ 前三种 cecilia.exe **都不退出**，而是卡在 `Press any key to exit...`；启动器是隐藏窗口，
  那个「按任意键」永远没人按 → 进程一直挂着。
- ★★ **zon 编码的实测口径（别再传错）**：单个 UTF-8 BOM **能正常跑**（cecilia 会跳过）；
  **两个 BOM** → `invalid token`；**UTF-16** → `invalid token`；GBK/ANSI（中文注释乱码）**能跑**。
  踩双 BOM 的典型姿势：`Set-Content -Encoding UTF8` 写一个**已经带 BOM** 的文件。
- ★★ **这个 exe 的 CLI 只认 `--flag=value`**；`--storage-path X`（空格分隔）会**静默**打印 help 并 exit 0，
  很容易被当成「跑起来了」。诊断/自检要挪端口就用
  `--http-listen-address=127.0.0.1:PORT` `--gate-listen-address=127.0.0.1:PORT2` `--storage-path=DIR`。
- ★★ **只读诊断脚本：`diag_cecilia.ps1` + `diag_cecilia.bat`（仓库根）**。三条硬规矩钉在文件头：
  ① 绝不 bind / connect 12401、20501（只用 `Get-NetTCPConnection -State Listen` 读，老系统退 `netstat -ano`）；
  ② 绝不动正在跑的 cecilia 进程；③ 要「真跑一次」只跑 `%TEMP%\disc_diag_*` 里的**副本**
  （改名 `cc_selftest.exe`、从 32401 起挑空闲端口、`--storage-path=storage` 指临时目录、跑完杀掉）。
  **谁要是把它改成「在原目录直接 `& cecilia.exe serve`」就违反用户红线**（会占朋友端口、
  会抢别人服务端的网络循环）—— 原来根目录那个 `诊断服务端.ps1` 就是这么写的，已删除。
- 报告分节：1 文件/哈希 · 2 盘符（映射盘警告）· 3 端口归属（判「是不是你这个 exe」）· 4 进程（只读）·
  5 `.err` 日志尾 30 行（**真因常只在这里**）· 5.5 谁在当启动器（只列文件不执行）· 6 zon 编码 ·
  7 storage 是目录还是文件 · 8 客户端补丁是否还在 `storyteller\` 里 · 8.5 隐藏子进程能否看见目录 ·
  9 隔离自检（9.1 `version` / 9.2 直起 / **9.3 1:1 复刻启动器的 WMI+cmd+重定向链**）· 10 结论。
- ★ 写 `.ps1` 时**必须存成 UTF-8 with BOM + CRLF**，否则 PowerShell 5.1 把中文读成 ANSI 直接语法报错。
  `tools.edit` 会掉 BOM，改完记得补（本仓库踩过）。
- 细节与实测矩阵见 `docs/devlog/2026-12-07.md`。
## 历史记录：2026-12-09（三）的「统一服务端路径」中间决策（双端支持规则优先）

以下记录描述当日的 cecilia 收敛方案；它对旧端分支的删除决定已被上方「盘子工坊同时支持旧端与新端」取代。旧端使用 `serve-all` 和 rmctl；新端使用单 exe 与 zon。

用户原话：
> 咋还有旧端分支啊，你告诉我分支的意义是什么，你没有兜底也没有适配，
> 为什么要走进死胡同美其名曰备选方案？

他说得对。之前那些「旧端分支」不是备选方案，是**死胡同**：走进去既不能干活、也报不出人话。

- ★★★ **删掉的判端开关（每一处都是同一个毛病）**：
  | 位置 | 以前 | 现在 |
  |---|---|---|
  | `remielle_patch.restart_server()` | `if not _is_new: return restart_server_legacy(root)` → `zig build serve-all`（**cecilia 的 build.zig 没这个 step**，必然失败） | 一条路：按进程名停、`_ensure_server_exe()` 找/编、起、等端口 |
  | `restart_server_new_edition()` | 和上面平行的第二个实现（Bug 就在两份口径之间） | **删除**，合并进 `restart_server()` |
  | `_server_process_names()` | 判端 → 新端只找 cecilia/remielle，旧端只找 remielle-gamesv | **不分端**：`("cecilia","remielle","remielle-gamesv")` 全列，谁在跑杀谁 |
  | `server_console.build_server_cmd()` | 判端 → 新端 `<exe> serve` / 旧端 `zig build serve-all` | **看事实**：有 exe 就 `<exe> serve`，没有且 `build.zig` 在才 `zig build` |
  | `launch.server_running()` / `launch.start_server()` | 判端 → 新端问 TCP 20501+12401，旧端问 UDP 20501+15810 | **只看 `launch.server_ready()`**：20501 或 12401 有在听就算活（两代都守 12401） |
  | `launch.ports_for(edition)` / `TCP_PORTS` / `UDP_PORTS` / `NEW_UDP_PORTS` | 「先判端再挑端口」 | **全删**，只留一套 `READY_TCP_PORTS = (20501, 12401)` |
  | `launch.zig_version_for()` | 判成 legacy 就硬返回 `0.16.0` | **读 `build.zig.zon` 的 `minimum_zig_version`**，读不到才回落常量 |
  | `launch.main` 的 `built_exe` | 新端取 cecilia.exe / 旧端取 `rmctl.exe`（cecilia 里永远没有） | `locate.server_exe_in()` 三种布局统一判 |
  | `server.py` 的 `/api/server/restart` | `if detect_edition(...) not in (...): restart_server(...) else: restart_server_new_edition(...)` | 只调 `restart_server()` |
  | `server.py` 的 `/api/remielle/server/restart` | 纯旧端入口（前端 0 处调用） | **删除** |
  | `server.py` 的 `/api/hadal/{info,set}` | 判成旧端就走 rmctl 那条路（rmctl 在 cecilia 里不存在 = 改不了） | 判成旧端后**再验一句**：rmctl 不可用而运行时 zon 在/能补 → 按新端走 |
  | `pathsOk` / `apply_paths` 的告警 | `rmctl_ready() and save_dir_ready()` → 新端永远 false，还报「危局期数不可用」 | 新端不看 rmctl |

- ★★★ **新增真兜底**（这才是「备选方案」该有的样子）：`_ensure_server_exe()`
  ① 刚被杀掉的那个 exe（用户自己启动的那一份，最该原样起回来）→
  ② `locate.server_exe_in()`（源码树 / 整合包根 / 包根/cecilia）→
  ③ **都没有就 `zig build` 编一次再找**；连 `build.zig` 都没有 → 明确说「用「📁 路径」指到 cecilia.exe 那一层」。
  ⇒ 任何一条分支走到底都能给出**结果或人话**，不会「返回一句 detail 让用户自己猜」。

- ★★ **停不掉时的判据也改成事实**：查不到进程但 20501/12401 有人在听 = 权限不够（看不见别人的进程），
  这时**停下来说清楚**，绝不硬起第二个服务端抢端口。

- ★★ **重启要起本目录那一份**：`Get-CimInstance` 返回顺序随机（实测两只 cecilia 时先回的是临时副本），
  所以 `stop_server()` 记 `exe` 时优先挑路径在本目录下的那份。

- ★ **端的概念现在只出现在「真的不一样」的地方**：存档格式（`SAVE_FORMAT`）、存档目录布局、
  资源表来源（TemplateTb vs filecfg）、进程名候选。**不再用来决定「做不做 / 用哪个命令 / 等哪个端口」**。

- ★ 回归：**新增 `no_dead_end_test.py`（19 条）**，逐条钉住：重启/起服务端/判活着/挑 zig 都不许判端；
  不许再有 `restart_server_legacy` / `*_new_edition` 平行实现；**全仓库静态扫描没有一个地方真的会跑 `zig build serve-all`**。
  `game_launch_test` 65 / `server_new` 39 / `hadal_new_edition` 62 / `hadal_calendar` 45 / `update_chain` 51 /
  `paths` 41 / `locate_new` 63 / `player_storage` 104 —— 24 个 Python 入口全绿 · `smoke_test.mjs` 486/486。

- ★ 真进程验证（本机）：两只 `cecilia.exe`（一只主服、一只临时副本在别的端口）→ `stop_server` **两个都杀掉**，
  列表清空、端口归零；再 `restart_server()` → 2.1s 内起来，返回真实 `pid` / `runDir` / `exe`，
  且**起的是本目录那份**（不是随机第一个）。
## ★★★ 2026-12-09（二）：「自动关不掉」—— 停止服务端的三个真 bug（逐个修掉）

用户在 11.58 上仍然点不动重启，日志原话：
「重启服务端中（在线角色会被踢下线，重连即可）… → 重启失败：停不掉旧服务端，已放弃」。

- ★★★ **Bug A：`taskkill /PID a,b` 一次只能杀一个 PID**。以前
  `["taskkill","/F","/PID",",".join(pids)]` —— 逗号列表 taskkill 不认，
  **返回码仍可能是 0、进程一个都没死** → `stop_server` 判「没停掉」→ 重启放弃。
  实测复现：两个 cecilia 进程，杀完 `list_server_processes` 还是两个。
  ⇒ 现在**逐个 `taskkill /F /PID <pid>`**，失败再退 `Stop-Process -Force -Id <pid>`（纯数字，无引号）。
- ★★★ **Bug B：`detect_edition()` 返回 `"cecilia"`，而 `restart_server_new_edition` 只比 `"remielle2"`**
  → **新端永远走旧端分支**（`zig build serve-all`）→ 返回 `pid=None / runDir=None`，
  等于什么都没做（和 ProcessName 那个 bug 是同一个根因的两个落点）。
  ⇒ 现在 `ed in ("cecilia","remielle2")`；`server.py` 的 `/api/server/restart` 也同步改。
- ★★ **Bug C：`Get-Process -Name a,b | Stop-Process -Force` 塞进 `-Command` 会被引号转义搞坏**
  （stderr 报错、stdout 空）—— 和 `list_server_processes` 踩的是同一个坑。
- ★★ 判「停掉了没」现在**轮询 6 次 × 0.8s**（杀进程有延迟，尤其正在写盘时），太急会误报。
- ★★ 失败时把 `stillRunning` 里的 pid 和「可能权限不够，用管理员身份重开」一并返回，
  别再让用户只看到「停不掉」四个字。
- ★★ 验证方式（真进程）：`list_server_processes` → `stop_server` → 再列一次必须为空；
  然后 `restart_server_new_edition` 要返回非 None 的 `pid` 和 `runDir`。
  **注意：这会在本机真的杀掉正在跑的服务端**（我跑的时候把自己的干掉了，随后已重新拉起）。
- 回归：`game_launch_test.py` 53/53（新增 2 条：按单个 PID 杀 / 新端判定两值都认）·
  其余关键 9 个入口全绿。

## ★★★ 2026-12-09：重启服务端「看不见进程」的真 bug + 两个 zon 一起改

用户三连：「存档又在偷偷改路径」「你把 2 个地方的 zon 和 bin 一起改，我老是错位看不懂」
「你编译的服务器用的是外面的，我点的 exe 用的是 exe 的，因为我要重启，他不让我重启」
「你不让我改绝境」「把改危局修好或者加一个稳定的重启服务端」。

- ★★★ **重启完全失效的真因**（`remielle_patch._server_process_names`）：
  `detect_edition()` 现在返回**规范化值 `"cecilia"`**（`locate.EDITION_NEW`），而这里只比
  `== "remielle2"` → 永远落进旧端分支 → 只找 `remielle-gamesv` →
  **明明有 cecilia.exe 在跑却「没检测到」→ stop_server 空转 → 重启等于没重启**。
  实测：本机两个 `cecilia` 进程，改前 `list_server_processes` 返回 0 个；改后 2 个都列出。
  ⇒ 现在同时用 `locate.edition_of()` 和 `ed in ("cecilia","remielle2")` 双判。
  `game_launch_test` 加了 3 条钉住（进程名 / 口径一致 / 只读列举）。
- ★★ `list_server_processes()`（只读）：`Get-CimInstance` 列 pid/Name/ExecutablePath。
  **必须写成临时 .ps1 再 `-File` 执行** —— 直接把带引号的语句塞 `-Command` 会转义出错、
  stderr 报错而 stdout 为空（踩过，表现为「0 个进程」）。
- ★★ **重启沿用用户原来那个 exe**：`stop_server()` 现在返回被杀进程的 `exe` 路径，
  `restart_server_new_edition()` 优先原样起它，其次 `locate.server_exe_in()`，最后才 zig-out/bin。
  ★ cwd 用 `hadal.new_edition_run_dir()`（见上一条）。
- ★★ **新增独立入口**：工具栏「⟳ 重启服务端」→ `POST /api/server/restart`；
  另有 `GET /api/server/processes` 只读列出在跑的服务端（重启前先显示）。
  **别再只把重启藏在危局弹窗里**（用户找不到、也说过「他不让我重启」）。
- ★★ **绝境不再禁用**：以前绝境框只认候选短号，填别的完整 zone_id → `badShort` →
  按钮变灰 = 用户理解成「你不让我改绝境」。现在：完整 id（≥5 位）一律放行（后端
  `hadal.zone_known()` 把关）；填成**普通**那个（种类位=1）时**自动纠正**成同期绝境并提示。
  `smoke_test` 对应两条断言已按新口径改写（480/480）。
- ★★ **两个 zon 一起改**：`save_new_edition_zones()` 以工作目录那份为准，同时把
  `configInfo.candidates` 里**其它副本**也同步（各自写 `.bak`），结果放 `synced`，
  前端日志逐条列出。**`defaults/cecilia.zon` 仍然绝不写**。
- ★★ **存档目录不再「偷偷改路径」**：`locate.find_all_new_storage()` 列全部候选，
  `pick_new_storage()` 按「**有真 `<数字>.bin` 且最新**」挑（空目录排最后）。
  以前 `find_new_storage` 多候选取**固定顺序第一个** → 哪个目录空/新建了就可能换一个，
  用户看到的就是「路径自己变了」。多候选时 `resolve_paths` 会把它们写进 `problems` 提示。
- ★★ **`/api/hadal/set` 和 `info` 都传 `save_dir`** 给 `hadal`，否则工作目录反推会退回根目录。
- ★★★ **又踩了一次「测试改真机」**（第一次见 2026-12-08（三））：本轮的
  `new_edition_run_dir` 一开始在显式传 `remielle` 时也读了全局 `server.SAVE_DIR`，
  测试把真机 `F:\\3.2\\cecilia\\cecilia.zon` 的 `adversity_1` 改了。
  **已用 `.bak` 恢复、与 git HEAD 逐字节一致**。防线：显式 `remielle` 时绝不读全局 +
  测试里塞假全局断言不被采用。
- 回归：24 个 Python 入口全绿（`hadal_new_edition` 62、`game_launch` 51、`update_chain` 51、
  `server_new` 39、`hadal_calendar` 45、`locate_new` 63、`paths` 41、`player_storage` 104）·
  `smoke_test.mjs` 480/480。

## ★★★ 2026-12-08/09 更新链路三个真 bug（用户报「朋友还是 11.52，说我没推送」）

- ★★★ **raw 源抢占**：`_fetch_meta` 以前 `return results[0]`（谁先回用谁）。raw 只要 1.5s、
  release 要 13~18s → **raw 永远抢先**；而 raw 上的 `version.json` 长期没提交（停在旧版）
  → 工具永远「已是最新」。现在：多源版本冲突时 **取更新的那个**，且非 raw 源优先。
- ★★★ **`version.json` 必须随发版提交进仓库**（raw 才不落后）。本机 `git push` 被
  `Connection was reset` → 改用 **GitHub contents API** 提交（`gh_upload.py` 只传 Release 资产，
  不碰仓库文件）。
- ★★★ **`_zip_url` 404**：以前「version.json 在哪，包就在同目录」—— 对 raw 不成立，
  raw 上没有 zip → **检查到新版、点更新、下载 404**（朋友的 11.52 就是卡在这）。
  现在只要认出 repo 就一律拼 `<repo>/releases/download/v<版本>/<file>`；
  repo 同时认 `github.com/<o>/<r>` 和 `api.github.com/repos/<o>/<r>` 两种形状。
- 演练（`update_chain_test` 51 条 + 真下载）：11.52/11.53/11.56 → 11.58 全链路通过。

## ★★★ 2026-12-08（三）：**服务端读哪份 zon 由「工作目录」决定 —— 用存档根反推**

用户朋友那台第二轮：「他说有两个 zon，我们改了其中一个，似乎没生效」——**确实是识别错了**。
第一版（下面那条）把工作目录一律当成 `<remielle>`（服务端根），但服务端完全可能是
**从 `zig-out\bin` 启动**的（双击 exe → cwd = exe 目录），那时它读的是
`zig-out\bin\cecilia.zon`，改根目录那份**毫无作用且不报错**。

- ★★★ **唯一硬判据**：cecilia 把存档根 `cecilia-storage` 建在 **cwd** 下
  ⇒ `save_dir = <cwd>/cecilia-storage/players` ⇒ **`cwd = save_dir.parent.parent`**。
  实测（真 exe）：cwd=`zig-out\bin` → 服务端回 `Supported version: BIN-MARK`（读的是那份），
  且 `zig-out\bin\cecilia-storage` 被创建。
- 实现：`hadal.new_edition_run_dir(remielle=None, save_dir=None)`（无 save_dir 才看全局
  `server.SAVE_DIR`；**显式传 remielle 时绝不读全局**）；`new_edition_config_info()` 返回
  `runDir / path / source(rundir|created) / needsCreate / seed / candidates[{path,effective,mtime}]`。
  `new_edition_config_path()` / `new_edition_zones()` / `save_new_edition_zones()` 全部走它。
- ★★ `remielle_patch.restart_server_new_edition()` 的 **cwd 也改成 runDir**
  （以前写死 `root` → 工坊重启出来的服务端读根目录那份，和用户平时启动的不一致 → 改了不生效）。
- `/api/hadal/info` 的 `zonInfo` 现在报 `runDir` + `candidates`；前端弹窗显示
  「服务端工作目录 / 生效的运行时配置 / 不生效的其它 cecilia.zon」。
- ★★★ **踩过的坑（必须先看）**：第一版让 `new_edition_run_dir` 无条件读全局
  `server.SAVE_DIR` → `hadal_new_edition_test.py` 传沙箱根时被带偏到**真机** `F:\3.2\cecilia`，
  测试**真的写坏了真机的 `cecilia.zon`**（`adversity_1` 从 6905621 变成 690502）。
  已用 `.bak` 恢复并与 git HEAD 逐字节核对一致。⇒ 现有两条防线：
  ① 显式 `remielle` 时不读全局；② 测试里塞假全局断言它**没被采用**。
  **改这块之前先跑 `hadal_new_edition_test.py`，并比对真机 `cecilia.zon` 与 `.bak`。**
- 回归：`hadal_new_edition_test.py` 60/60（新增 4 条：工作目录判定 / 生效文件 / 根目录那份不生效 /
  写盘只写工作目录那份 / 显式根不被全局污染）· 其余全绿（server_new 39、hadal_calendar 45、
  locate_new 63、update_chain 45、game_launch 48、paths 41、player_storage 104、smoke 479）。

## ★★★ 2026-12-08（二）：根目录没有 `cecilia.zon` 时**服务端不报错、静默用内嵌默认值**

用户朋友那台的真实报告（`cecilia_zon_report.txt`）：`D:\zzz\zinni` 根目录**没有** `cecilia.zon`，
只有 `defaults\cecilia.zon`（3432B）和 `zig-out\bin\cecilia.zon`（3430B），exe 在 `zig-out\bin`。
用户报「危局改了没反应」，工具报「没找到运行时的 cecilia.zon」，两边说的都不是真因。

- ★★★ **真因（`src/main.zig:184-190`）**：`path_cwd_relative = config_path_maybe orelse "cecilia.zon"`、
  `exit_if_not_found = config_path_maybe != null` ⇒ **没显式 --config-path 时找不到文件就直接 return**，
  不 fatal、不提示，`conf` 保持 `.defaults`（= 编译期内嵌的 `defaults/cecilia.zon`）。
  ⇒ 根目录没那份时，**改 defaults 不会生效、改 zig-out\bin 那份通常也不生效**（除非服务端从那个目录启动）。
- ★★ **实测（本机，真 cecilia.exe，临时目录逐条验，别再推翻）**：
  ① 空文件 → `error: cecilia.zon:1:4: expected expression, found 'EOF'`（**会读文件**）；
  ② 只写 `.hadal` 一个段的最小配置 → 正常起（`gateway is listening`）—— 缺的字段沿用 `.defaults`；
  ③ cwd=根、根下无 zon → **正常起**，且 `cecilia-storage` 建在 **cwd**（存档根跟 cwd 走）；
  ④ 同目录放 `zig-out\bin\cecilia.zon` 改 tag → cwd=根 时读的**不是**它；cwd=`zig-out\bin` 时才是。
  ⇒ 「和 cecilia.exe 同一层」只对「从 exe 目录启动」成立；**判定依据永远是工作目录**。
- ★★ **现在的口径（`hadal.new_edition_config_info()`）**：探测 `{path, source, needsCreate, seed, otherRunDirZon, note}`。
  根目录没有、但 `defaults/` 有时 → **写盘前把 defaults 那份复制到根目录**（内容 = 服务端本来就在用的那套，
  只多我们改的那一行），并且**绝不写 defaults 本身**、这种补出来的文件**不写 `.bak`**。
  连 defaults 都没有（安装不完整）才报错，且报错要说清「放到服务端的工作目录根下」。
- `/api/hadal/info` 新增 `zonInfo`；前端危局弹窗据此显示：正常 → 贴路径；缺 → 黄字说明「服务端不会报错、
  静默用 defaults，点改期数会先补一份」；另外提醒 `zig-out\bin` 里那份只在该目录启动时才读。
- ★ 旧断言「只有 defaults 时**拒绝**写」已按事实改掉（现在是复制一份再写）。**别再改回去**：
  拒绝写 = 用户永远改不了；而服务端本来就在用 equals defaults 的那套值。
- 回归：`hadal_new_edition_test.py` 55/55（第 7 组重写 + 新增 7.6 探测组 4 条）· `server_new_test` 39/39 ·
  `hadal_calendar_test` 45/45 · `locate_new_test` 63/63 · `update_chain_test` 45/45 · `smoke_test.mjs` 479/479。
- 诊断脚本：`diag_zon_path.ps1` / `.bat`（只读；列根目录、defaults、zig-out\bin、out\bin 的候选与哈希，
  并从**运行中进程**提取 `--config-path=`；不 bind 端口、不动进程、不导出配置内容）。

## ★★★ 2026-12-08：朋友那台机器的四个现象（启动卡死 / uid 非法 / exe 认错 / 旧端档）—— 全部已修

来源：`docs/HANDOFF-2026-12-08.md`（那一轮**只诊断、没改代码**）。这一轮把四条都修了。

- ★★★ **现象 A：启动遮罩卡在「正在探测路径 / 启动本地服务端…」不动** —— **真 bug**，已修。
  根因链（三个叠加）：
    ① `app.py` 起 `server.py` 时设了 `DISC_TOOL_PORT`，而 `server.py` 见这个环境变量就
       **故意不写回**实际端口（2026-12-06 为了不让测试污染用户 config 加的，**那条别删**）；
    ② `config.json` 的 port 被别的进程占着时，`server.py` 自己顺延到 +1…+40；
    ③ 于是 `app.py`「读回 config.json 的 port」拿到**还是原端口**，25 秒轮询全失败 → 放弃。
  现在的做法（**app.py 侧自己发现实际端口**，不是让 server 去改 config）：
    - 起进程**之前**先 `find_free_port(port, skip={LOCK_PORT})` 挑一个真能 bind 的端口，
      直接传给 server → server 根本不用顺延；
    - `LOCK_PORT`(8766) 必须跳过：单实例锁占着它，服务端顺延到那儿会**抢走锁**，
      app 第二次启动 bind 不到锁 → 误判「已有实例在跑」而直接退出；
    - `start_backend()` 现在**返回 (进程, 实际端口)**，调用方用这个端口拼 URL；
    - 万一还是没在 chosen 上（被别人抢了），`probe_health_port()` 扫一段找真正在跑的那个；
    - 单实例分支（已有一个实例）也改成扫端口，别再读 config 的 port。
  ★ **遮罩文案现在带秒数和端口**（`progress` 回调）—— 以前那行 25 秒一动不动，用户以为卡死。
  ★★ **`/api/ping`**（新加，极轻量）= app.py 判「服务端起来了没」用。
    **不要用 `/api/health` 做这件事** —— 它含「服务端在不在跑」这个探测，
    要连 20501/12401 两个 TCP 端口 → **0.75 秒**（见下面那条）。
- ★★ **`launch.port_open_tcp` 的 timeout 1.5 秒 → 0.35 秒**（2026-12-08 实测）。
  Windows 防火墙把 SYN 丢掉 → 连**没在听**的端口不是立刻 RST，而是**死等超时**。
  以前 `server_running()`（新端探两个端口）= **3 秒**，`/api/health` = **2.2 秒**。
  连锁后果：① `server_new_test.py` 的 3 秒超时卡在边界上 → **整个测试起不来**（修之前是红的）；
  ② 前端每次轮询 health 都等 2 秒多，页面发木；③ app.py 的存活探测根本来不及。
  **在监听的端口 connect 是瞬间完成的**（内核直接三次握手，不等 accept；实测 8765 = 0.001 秒），
  所以短超时不会误判「没在跑」。
  ★ `/api/health` 的 `serverRunning` 现在走 `_server_running_cached()`（1.5 秒 TTL 缓存）。
- ★★ **现象 D：「音擎 uid 非法（0，服务端要求 >=1）」** —— **真 bug**，已修。
  根因：前端空背包时 `reduce((m, x) => Math.max(m, x.uid), -1)` → uid = **0**，
  而**新端 uid 从 1 起，0 非法**。`gear2_io` 只兜 `None`/空串，0 被原样透传 → `build_storage` 硬报错。
  现在三处都堵上了：
    ① `index.html` 的 `nextBagUid(list)`：按端分下限（新端 1 / 旧端 0）；
    ② `index.html` 的 `repairBadUids()`：载入时把 uid<=0 的**就地**修好（只在新端做）；
    ③ `gear2_io.py`：`uid <= 0` 一律当「没有 uid」→ 走 `alloc_*`（后端兜底，前端漏了也不炸）。
  ★ **`player_storage.build_storage` 的硬闸保留**（uid<=0 必须 raise）—— 别把那条防线拆了，
  `gear2_io` 是在**它前面**重新发号，不是在替它放行。
  ★ **旧端 uid 从 0 起是合法的**（0x010000 才是「没戴」），所以 `repairBadUids` 只在新端做。
  ★ 音擎和盘是**两套独立的 uid 空间**（存档里 counters 也是 weapon / equipment 分开），修号时别混。
- ★★ **现象 B：「给我识别对啊」（exe 认错）** —— 配置问题 + 界面撒谎，已修。
  `/api/health` 的 `clientPath` 走 `locate.client_in()`（纯探测），
  而**真启动**走 `launch.find_client()` —— **两者不同源**！
  `config.json` 的 `client_exe` 显式值优先级最高，所以会出现
  「界面显示 `cecilia-bootstrap.exe`，真启动用的却是 `kaysan.exe`」这种假象。
  现在 `/api/health` 和 `/api/game/status` **并列报两个**：
    `clientPath`（探测）/ `clientRunPath` + `clientRunWhy`（真启动会用）。
  前端顶部徽章和「▶ 启动游戏」的 tooltip 都改成报**真启动那个**，两者不一样时给 ⚠ 提醒。
  ★ **本机 `config.json` 的 `client_exe` 已从 `kaysan.exe` 改回 `cecilia-bootstrap.exe`**
  （备份 `config.json.bak-pre-20261208`）：`kaysan.exe` 是**战斗日志链**，**不连私服**。
  想临时录战斗日志再改回 `kaysan.exe`（两条链互斥，只能开一个）。
- ★ **现象 C：把旧端 protobuf 档改名成 `cecilia-storage/players/<uid>.bin`** —— 已加可操作提示。
  症状：服务端报 `save file version mismatch, expected: 15, got: 1007160330`，客户端反复重试登录。
  `1007160330` = **0x3C080C0A**，是 protobuf 的开头字节，不是版本号。
  现在 `player_storage.layout_of()` 认得这几个 magic，报错直接说
  「这不是新端存档：文件开头是旧端 protobuf 的字节…用「导入 bin」自动转换，或者删掉让服务端造新档」；
  前端 `loadData()` 也不再把读档失败**静默吞掉**（以前 catch 掉一切，用户只看到「没装上东西」）。
  ★ 新端存档目录里出现 protobuf 开头 = 有人手工复制过档，**没有「转换」以外的修法**。
- ★★ **草稿必须带端版本**（`serializeWork()` 存 `format`）。
  以前没存 → `restoreWork()` 载入时 `applyGear` 看不到 `format` → `G.saveFormat` 退回默认 `"legacy"`
  → **新端档在草稿里被当成旧端**（音擎/盘的 uid 偏移算错，穿戴关系全乱）。
  老草稿没这个键时用 `guessFormatFromOrigRaw()` 按 origRaw 头 4 字节猜（10..15 = 新端）。
- 回归：`handoff_2026_12_08_test.py`(17，本轮新增) · `player_storage_test`(104) ·
  `server_new_test`(39，**修之前是红的**) · `game_launch`(45) · `paths`(41) · `online_kick`(34) ·
  `locate_new`(55) · `hadal_new_edition`(23) · `hadal_calendar`(65) · `migrate_legacy`(28) ·
  `weapon_id`(17) · `bin_roundtrip`(16) · `update_chain`(45) · `favorite`(13) ·
  `element_disc`(21) · `stat_labels`(43) · `build_data`(58) · `smoke_test.mjs`(495)。

## ★★ 2026-11-14：工具已**同时支持两代 remielle**，靠 `SAVE_FORMAT` 分流（改这里之前先读这条）

- **旧端（legacy）** = `https://git.xeondev.com/remielle/remielle-legacy`（`0.1.x`，dpsv/sdksv/gamesv/rmctl 那套）。
- **新端（remielle2）** = `https://git.xeondev.com/CovenantOfDayat/remielle`
  （**就是原来那个叫 kafka 的仓库改名的**；`kafka/kafka`、`kafka/kafka-patch`、`remielle/remielle`
  现在都 301 跳过去 → 按老名字搜不到）。配套客户端补丁 `CovenantOfDayat/thaumiel`（`CNBetaWin3.4.3-r2`）。
- 两代**格式毫无关系**，别想着一套代码糊过去：

  | | legacy | remielle2 |
  |---|---|---|
  | 存档 | `Persistent/LocalStorage/USD_<uid>.bin`（protobuf） | `cecilia-storage/players/<uid>.bin`（自定义小端、SoA；**3.5.1 起 `file_version=15`**，见本文件最上面那条） |
  | 资源表 | `assets/filecfg/*.zon` | `assets/TemplateTb/*.bin`（客户端原始 FlatBuffers） |
  | zig / 端口 | 0.16.0 / UDP 20501+15810、TCP 20100+12401 | **0.17.0** / **TCP** 20501+12401，**无 ctl** |
  | 改动写盘 | 未改动段落原样返回原字节 | 无此机制，**整档重建**（parse→merge→build） |
  | 没有的东西 | — | 驱动盘/音擎的 level/star、角色 skills、邦布养成、rmctl、战斗结算 pb（**装扮/形态 v11+ 有**） |

- **分流点只有两处**，别到处散着写字符串比较：
  - `locate.edition_of(dir)` → `EDITION_LEGACY` / `EDITION_NEW`（按 `assets/TemplateTb/AvatarBaseTemplateTb.bin`
    或 `defaults/remielle.zon` 判新端）。
  - `gear_io.SAVE_FORMAT`（`"legacy"` / `"remielle2"`，由 `server.apply_paths()` 注入）→
    所有读写走 `gear_io.unified_*` 门面（`unified_load_gear` / `unified_write_bin` /
    `unified_build_bin_from_gear` / `unified_verify_bin` / …）。旧端的 `load_gear` 等**原样保留**。
- 新端实现分三层：`player_storage.py`（二进制）→ `gear2_io.py`（gear JSON 门面）→ `gear_io.unified_*`。
  新端**没有「原档原字节」这回事**，所以写盘一律整档重建；`gear2_io` 会把 payload 没提到的
  角色/盘/音擎从原档补回（防丢档），且 `load → build` 必须**字节级一致**（`player_storage_test.py` 守着）。
- **新端 uid 从 1 起、0 非法**；武器/盘计数器分开；**盘位与 itemId 绑死**（`itemId % 10 == 槽位`）——
  `build_storage` 会对这三条硬报错，别改成"修正成能写"。
- **`avatars.bits` 的 rank/level 换算**：`level = minLevelForRank(rank) + up_times`，
  `minLevelForRank(1)=1`、其余 `(r-1)*10` → **rank6 = 51..60，60 级 = up_times 10**（写成 9 会差一级）。
- **前端协议 uid 偏移已参数化**：`weaponUidOf` / `bagUidOf` / `equipUidOf` / `bagEquipUidOf`。
  旧端 `背包uid + 0x010000`，新端就是背包 uid。**新增任何 uid 加减都必须走这四个 helper**
  （2026-11-14 之前有 7 处硬编码，直接搬到新端会让「谁戴着这把」全错）。
- **新端 UI 要隐藏而不是假装**：邦布面板整块换成说明；驱动盘/音擎的等级星级换成 disabled 的
  「（新端固定）」；`/api/buddy/info` 返回 `unsupported:true` + `reason`。
  ★ 2026-12-06 更正：**装扮面板不要再隐藏**（v11+ 存档有 dressed_skin_id，见本文件最上面那条）。
- 完整格式（字节偏移表、bits 位域、equipment 36 字节布局）、`print-player` / `pack-player` 的 zon 通道、
  以及「新端没有战斗结算 pb / 危局是编译期常量 / 旧档不能转新端」这几条结论，
  全在 **`docs/devlog/2026-11-14.md`**，动手前先读那篇。
- 回归：`player_storage_test.py`(42) · `locate_new_test.py`(29) · `build_data_test.py`(35) ·
  `server_new_test.py`(25，真 HTTP 全链路) + 旧端全套（smoke 414 / locate 28 / paths 41 /
  bin_roundtrip 16 / stat_labels 43 / element 21 / weapon_id 17 / hadal 20 / patch 61 / …）。

## ★ 版本号用 2026.x，别再改（2026-12-01 折腾过一次，撤回了）

用户原话：「实在不行撤回版本号，继续用我们的2026版本算了」。

- **现行口径**：`<年>.<月>.<序号>` → `2026.11.38`。`pack_update.py` 的 `bump()` 只动最后一段。
- **试过并撤回的方案**：「按游戏版本号」`3.5.0.0 / 3.5.0.1`。撤回原因（**别再试**）：
  老 updater 的 `_newer()` 逐段比数字，`[3,5,0,1] < [2026,11,36,0]` —— 已经装着 2026.11.x
  的机器会认为新方案「更旧」，**永远收不到更新**。要迁移必须「先发过渡版 → 等所有用户
  确认装上 → 再切」，三步缺一不可。我第一次就是两个 release 连着发，过渡版当 latest 的
  时间窗口只有 4 分钟，谁都没看到 → 用户报「这个踢人更新说不能更」。
- 那个 `v3.5.0.0` release 已经删掉了。`updater._newer()` 里还留了一条**最小兼容**：
  第一段 < 1000（= 误发的游戏版本号）永远算旧，好让误装过的机器自动回到 2026.x 主线。
- `_release/state.json` 的 `version` 是打包的基准，**不要手改成别的方案**
  （改错了 `bump()` 会推出奇怪的值；它的分支会参考 state 里的上一个版本来续号）。

## ★ 危局期数可以手填 zone_id（2026-11-29，改 hadal 前先读这条）

用户原话：「危局更新了，但是我们没对应选项。朋友说他要自己填写代码，便于最新的时候总能使用」

- **服务端 `modHadalZoneSchedule` 只校验两件事**：entrance 合法 + zone 在
  `ZoneInfoTemplateTb` 里 `layer_count > 0`。**它不校验 zone 属于哪个 entrance。**
  所以「表里有、但不属于本入口」是**服务端会接受的**，工具不该拦。
- 现在的判据（**别改回按入口硬拦**）：
  - 表里有层 → 放行；不属于本入口只给 `warnings` 软提醒（前端黄字日志）
  - 表里没有层 → **仍然硬拦**（400）。这条不是「我们可能旧了」，是能当场确定服务端会 Nak。
- 前端每行有 `input.hd-manual`（手填 zone_id），**手填优先于下拉**。
- ★ 反查「这个 zone 挂在哪个入口」**必须用 `hadal.entrance_names_for_zone()`**，
  不能用 `entrance_ids()` —— 那个只返回**特例**（`free_training -> 901`），
  恒等入口不在里面，会全报「未知入口」（2026-11-29 踩到）。
- ★★ **「服务端收下」≠「客户端能渲染」**：客户端有自己的一份 zone 表，查不到就空白。
  这条 2026-11-13 用两轮实测钉死，改服务端源码永远解决不了。弹窗里的这段说明**别删**。
- 上游目前就 3.5.0（`2c45ce6`），没有更新的分支；`origin/prod` 官服表也只有 690501/690502。
  **下一期出来时先手填，别等我们发版**。

细节见 `docs/devlog/2026-11-29.md`。


## ★ 跟到 3.5.0（2026-11-28，下次升版本先读这条）

客户端 `CNBetaWin3.5.0`，`data.json` 已重生成。**结论先给：pb 结构没变，`gear_io`/`gen_usd`/`pb.py` 一行没改**。

- 新增：角色 **1651→1661 之后又一个 `1671 secilia`（塞西莉亚）**、音擎 `13024`（满分观众，A 级无归属）/
  `14167`（沧心遗珠，1671 专武）、皮肤 `3116710`（只有 1 套）。套装/词条/盘位**零变化**。
- 邦布模板新出 `55010~55015` 六个 id，**gachabase 和 nanoka 都没有名字** → 留空、UI 回退 `#id`，
  **别按顺序编名字**（和 50001/55001 同类占位）。
- 中文名 `(Test1)塞西莉亚` → 去掉前缀显示「塞西莉亚」；两处 `AGENT_CN` 必须同步。
- ★★ **`endBattle` 签名在 3.4.2 就变了**（多了 `changes: Changes.Builder(...)`）。`remielle_patch.py` 的
  `END_BATTLE_SIG` 曾经写死旧两行 → 干净源码一律报「找不到 endBattle 的签名」。现在只钉函数头 +
  message 那行，`frame` 参数插在**签名最后那个 `)` 之前**。同理 `_unpatch_quest_zig` 不能无条件补回
  `_ = message;` —— 新版本上游本来就没这行，补回去会让 revert 与 HEAD 差 17 字节。
- ★★ **三个抓取脚本都会「静默失败」**（不报错、只是不出活），改站点结构必复查：
  ① `fetch_weapon_names.py` 的正则依赖页面对象形状（`hash` 从开头挪到了末尾）；
  ② `fetch_gachabase.py` 的 `RE_MAP` 条目中间多了 `name`/`file_size`/`width`/`height`；
  ③ 新角色的 `square_icon` 可能**还没进 refs 映射** → 走 `crop_square()` 用 `IconRole<id>` 立绘裁切。
  踩坑：`get(url, None)` 返回 **str**（不是 bytes，图片要走 `get_bytes()`）；`curl -m 40` 会把 3 MB 立绘**截断**
  而退出码仍是 0（PIL 报 image file is truncated）→ 现在 120 秒 + 校验 PNG 尾部 IEND。
- ★ **上线初期 `square_icon` 缺失是正常的**，别把它当失败；也**别用立绘直接当头像**（长宽比不对）。
- 测试口径：`build_data_test` 允许**新端资源表落后于老端**（断言方向改成「新端 id ⊆ 老端 id」，
  并打印落后数量）；`hadal_calendar_test` 的新式舆 zone_id **每期都换**（3.5 是 620661/671/681），
  不要写死 id。
- 跑 `remielle_patch_test.py` 要带 `APPDATA`/`LOCALAPPDATA`/`USERPROFILE`，否则 `zig build` 报
  `AppDataDirUnavailable`（测试环境问题，不是补丁问题）。

细节见 `docs/devlog/2026-11-28.md`。

## ★★ data.json 跟**卡池/客户端**走，不跟私服模板走（2026-12-05）

用户原话：「我朋友要捏新角色的装备，你非得等到服务器更新才让他捏吗」
「你别防御性编码，难道等新版本上线了你再把告知删了？」

- **`build_data.py` 有两层来源**：① 解析 `assets/filecfg/*.zon`（服务端模板）；
  ② `merge_preview()` 用 `PREVIEW_AGENTS` / `PREVIEW_WEAPONS` 补「卡池已有、模板还没跟上」的条目。
- ★★★ **合并规则：模板里有 → 用模板的；模板里没有 → 才用垫片。**
  这条让垫片**自动过期**：私服一更新、重跑 `build_data.py`，模板自己给出同样的 id，
  垫片自动让位，**不用回来删代码**。别改成无条件覆盖（会在上游改名后把名字顶成旧的）。
  `build_data_test.py` 钉着这条（「模板已有 1691 时用模板的代号（垫片让位）」）。
- 现在垫片里是 **1691 hugie（休琪）/ 14169 `Weapon_S_1691` / 装扮 3116910**。
- **装扮 id 规则**：`"31" + avatar_id + 变体号`（变体 0 = 原始装扮，66/66 个角色都有）。
  用 `build_data.preview_skin_id()`，别在别处再写一遍。
- ★ `gear_io._valid_weapon_ids()` 是**模板 ∪ data.json**（只读模板会误伤垫片里的音擎）。
  顺带修了老 bug：以前全文 `re.findall` 把 `refine_costs` 里的道具 id **10** 也当成音擎。
- **不要**加「这个 id 服务端没有，写进去会 panic」这类提示。私服落后是常态，
  写盘是给未来的服务端准备的存档 —— 用户明确不要防御性提示。

## ★★ 危局绝境：短号 + 编号种类位（2026-12-05，改 hadal 前先读）

用户朋友原话：「你应该弄一个输入数字转绝境，现在还要6905421多麻烦。反正绝境就一个入口，
就留一行，然后列表写数字和选项。你弄三个绝境入口没啥用」「690522 690521 只有 52 是有用的」
「后缀可能是区分普通和绝境的 我不知道私服咋写的」

- **编号规律（实测 76 个 690 段 zone，0 例外）**：`690 + 短号(2位) + 种类位(1位) + 其余`
  - **种类位 `1` = 普通，`2` = 绝境**。`690521`=普通 / `690522`=绝境（同短号 52）。
  - **短号 = `zone_id` 第 4、5 位**（`6905421`→`54`、`690522`→`52`）。
  - 5 位老格式（69001~69041）没有种类位，全挂 `boss_challenge_trial_1`，不是绝境。
- 实现全在 `hadal.py`：`zone_kind()` / `zone_short()` / `adversity_options()` /
  `resolve_zone_short()` / `suggest_adversity_for()`。**前端不许自己再算一遍**，
  候选表从 `/api/hadal/info` 的 `adversity` 字段拿。
- ★★ **两条判据要交叉校验**：编号说绝境 ⇔ 挂在 `boss_challenge_adversity_*` 入口下。
  当前 15/15 一致、0 冲突。`hadal_calendar_test.py` 钉着这条 —— 上游哪天改了规律，
  测试会炸，别直接改断言，先查真实表。
- **UI：绝境 4 个入口合并成一行**（`hd-adv`），下拉写「短号 · 完整 id」，右边输短号自动补齐。
  输成普通那个（尾号 1）时**必须直接说「这是普通，绝境要用 52（690522）」**，
  别只说「找不到」（用户朋友抱怨的就是这个坑）。
- 提交时绝境行只送 `{short}`，后端解析成完整 id + 它自己那个入口 index ——
  短号规则只在一处实现，前端不重复算。



## ★ 角色收藏 / 置顶（2026-12-04，用户要求「可以让部分角色置顶」）

**一套机制，不两套**：收藏 = 存档 `AvatarItemSave` **field 7**（游戏里角色列表的「收藏」
就是这一位），收藏的角色在工具列表里**排最前** —— 这就是用户要的「部分角色置顶」。
别再加「工具内置顶」的 localStorage 偏好：那会让存档里的收藏和界面顺序各说各话，
换台机器看同一份档，人还是不在前面（第一版就是这么写的，自己删掉了）。

- 前端：`renderAgents()` 里 `key = a => (a.favorite ? 0 : 1)` 排序；卡片右上角 `☆/★`
  （`data-fav`，点击 `stopPropagation` 后调 `toggleFavorite`）。
  `visibleAgentIds()`（上下键导航）**必须**用同一套排序，否则键盘跳的人和看到的对不上。
- `toggleFavorite()` 除了改 `a.favorite`，**必须 push 进 `G.data.changedIds`** ——
  `build_bin_from_gear` 对「原档有 + 未标改动」的角色走「原样返回原档字节」捷径，
  不标 = 收藏写了等于没写（和皮肤/音擎同一个坑）。
- ★★ **`buildExportPayload()` 必须带 `skin` / `form` / `favorite`**。少任何一个，
  后端重编码该角色时就用默认值（0/false）覆盖 —— 症状是「在工具里改过这个角色，
  游戏里的装扮/收藏就没了」。`gen_usd.encode_avatar_item` 的 `favorite` 参数原来是
  写死 `False` 的，本次一并修掉。
- 新端（remielle2）的 `favorite` 在 `bits` 第 7 位，`player_storage.pack_bits` 已经支持，
  `gear2_io` 会原样带；旧端是 field 7。两边同名 `a.favorite`，前端不用分叉。
- 回归：`python favorite_roundtrip_test.py`（13 条：读写往返、未改角色不变、缺键不崩、
  **缺 extraFields 不丢段**）+ `node smoke_test.mjs`（16 条：排序、★ 图标、changedIds、
  搜索、键盘导航顺序、payload 字段）。

## ★★★ 部署前必须踢人，而且**踢人的返回值是唯一权威**（2026-12-04 真事故，别再走回头路）

用户原话：「这个踢角色我也觉得要改一下，你肯定随便踢，但是我都没在线你也要花那么多时间，
之前覆盖都是很快的，现在慢很多」。

### 我踩的坑（两次，方向相反，都必须记住）

1. **先修「慢」→ 改成看日志新鲜度**：客户端在线时会打 `KeepAliveNotify`（~7 s 一次），
   所以「日志 3 分钟没动 = 没人连着」看起来成立，部署前的在线查询从 1.3 s 降到 0.001 s。
2. **结果 2026-12-04 19:02 翻车**：日志确实停在 09:16，可服务端**内存里还挂着 uid 666 的档**，
   一次登录触发 `app.zig:225` 的 `server.kick()` → `savePlayer()`，把刚写进磁盘的收藏
   **覆盖回旧档**（md5 `55CC74CD…` → `98FF5C5A…`，用户看到的就是「完全没有一个 favorite」）。
   → **日志推出来的在线状态只能用来「提示」，绝不能当写盘闸门。**

### 现在的规矩（`deployToLocal`）

```
POST /api/remielle/kick            ← 第一步，不再先查在线（省掉 1.3 s 的 PowerShell）
  ├─ kicked=false (no_entry)  → 服务端没这个会话 → 立刻写盘（快路径，零等待）
  ├─ kicked=true              → 服务端正在 savePlayer 内存旧档
  │                              → waitDiskSettled(quietMs:900, maxMs:6000) 等它停
  │                              → 等不到就**放弃本次写入**（写了也会被盖）
  └─ ok=false                 → 中止，绝不写盘
```

- ★ `rmctl` 的退出码/返回才是权威：`rc=0` 踢到了；`no_entry` = 本来就没有会话（不是失败）。
- ★ **部署期间锁住自动保存**：`deployToLocal` 开头 `autoBusy = true` + 清 `autoTimer`，
  否则「踢人 → 等落定」那几秒里 `runAutoDeploy` 会拿**旧工作集**再 build+write 一次，
  和这次部署打架（真踩到：一次部署出现 2 次 build）。
- 日志解析（`online_uids()` / `online_state()`）**保留**，但只用于界面提示
  「要不要提醒你会踢人」，`logFresh` / `logAge` 也只是排障字段。
- ★★ **改盘什么时候生效**（这条同样关键）：`gamesv` **登录时读盘**
  （`app.zig:256 loadPlayerProperties`），**下线 / 被踢 / 服务端退出时写回**
  （`app.zig:143`、`Server.zig:415`）。所以「写盘 → 登录」能看到新数据；
  但如果这个会话里你什么都不动、直接退回标题，它会把**内存里的**状态写回去。
  **验证写盘是否成功，要在「写盘之后、登录之前」直接读文件**，别登录完再读
  —— 那时可能已经被 savePlayer 覆盖。
- 回归：`online_kick_test.py` 34 条（日志解析 / 假在线反证 / known=False /
  fast 与 full 结论一致 / fast 陈旧路径 < 0.5 s）+ `smoke_test.mjs` 里 12 条
  （kick→meta*→build 顺序、no_entry 快路径零 waiting、踢失败中止、服务端一直写盘则放弃、
  部署期间不插自动保存）。

## ★★ `build_bin_from_gear` 缺 `extraFields` 会静默丢四个段（2026-12-04 真事故）

验证收藏功能时用「只传 agents/weapons/bagDiscs」的 payload 写了一次真存档，结果
**hall(6) / mctime(8) / team(9) / accessory(10) 整块消失**，而 `verify_bin()` 照样返回 ok
（它只查盘位/uid 一致性）。

- 现在 `build_bin_from_gear` 里有安全网 `_extra_fields_from_raw(origRaw)`：
  `payload.extraFields` 为空时自动从 `origRaw` 把 5/6/7/8/9/10 捞回来。
- 前端 `buildExportPayload()` 一直是传的，但 **CLI / 脚本 / 手写 payload 都可能不传**，
  所以兜底放在后端。
- 教训：**写盘前后要比"顶层字段集合"，不能只信 `verify_bin().ok`**。
  `favorite_verify_real.py` 就是按这个思路写的（预览 → 逐字段 diff → 才 `--write`）。

## ★ 编辑器布局（2026-11-23 用户要求，改 UI 前先读）

用户原话：「把武器和人放一起，而不是现在反人类的先盘子再武器，工作台化一点，实用主义」
「这种算装扮，别和战斗 ui 混一起，放在下面都行」

`editBody` 顺序固定：**① 角色·音擎工作台**（`.bench-strip` 一行属性 + `.bench-weapon` 一行 `.wbar`
音擎工具条；添加音擎/清理折进 `<details id="weaponFold">`）→ **② 驱动盘**（批量按钮进 `.sec-tools`）→
**③ 装扮（皮肤）独立一块**（`#dress-title`，别塞回属性条）→ ④ 邦布（仅旧端）。新端缺的东西换整块说明。
**皮肤事实**：存档只有 `AvatarItemSave.skin_id`（field 9，当前穿哪套），无解锁列表；服务端不校验；
资源表只有 `{id, avatar_id}`，**id 末位 = 变体号**（UI 只显示「装扮 N · #id」，不编名字）。
**进游戏能改**（`AvatarSkinDressCsReq` cmd 7661，无解锁校验）。
★ **「一键全部解锁」绝不能写 `list[0]`** —— 那是「原始装扮」= 角色默认那套，写进去外观不变，
用户会报「皮肤完全没生效」（2026-11-25 真踩）。必须排除 id 末位 0，挑「装扮 2」；
119 套里 **42 个角色只有一套**（换了也没区别），要如实跳过并说明。**别把 `AvatarItemSave` 的 field 17 `form_id` 弄丢**（多形态角色的当前形态；
`encode_avatar_item` 必须写回，否则重建后跳回本体）。
细节见 `docs/devlog/2026-11-23.md`。

**回归**：`smoke_test.mjs`(414) · `skin_test.py`(24) · `update_chain_test.py`(32) · `hadal_calendar_test.py`(28) · `bin_roundtrip`(16) · `check_ui.py`。

## 项目是什么

绝区零（ZZZ）存档配装工具：读本地 `default_save.bin` → 在浏览器里编辑角色/驱动盘 → 写回 bin。
前端是**单文件** `index.html`（无构建、无框架），后端 `server.py` 只做文件读写与资源表重生成。

- `index.html` — 全部 UI 逻辑（编辑、撤销/重做、可视化、快捷键）
- `server.py` — 本地 API（`SimpleHTTPRequestHandler`，静态目录 = 仓库根）
- `data.json` — 资源表快照（角色/套装/武器/词条 id），**跟客户端版本走，升级会过期**
- `build_data.py` — 从 remielle 的 `assets/filecfg` 重生成 data.json
- `gear_io.py` / `gen_usd.py` — 存档 bin 读写
- `fetch_wiki_assets.py` — 抓 wiki 头像 / 套装图标到 `assets/`
- `fetch_suit_effects.py` — 抓套装 2/4 件效果文案到 `assets/suit_effects.json`（新套装没名字时的识别依据）
- `hadal.py` — 危局/试炼/深渊的「入口 → 副本期数」：解析 `Calendar.zig` + `ZoneInfoTemplateTb.zon`，读写 `CALENDAR.bin`
- `fetch_weapon_names.py` — 抓音擎（武器）中文名 → `assets/weapon_names.json`
- `smoke_test.mjs` — jsdom 冒烟测试
- `bin_roundtrip_test.py` — 写盘往返回归（新建/改盘 → bin → 读回，发现过 uid 撞号丢盘的 bug）

## 记忆放哪（重要）

用户经常换 harness，所以**不写 `.workbuddy/`**（换工具就读不到了）：

- 长期约定 / 踩坑结论 → 本文件 `AGENTS.md`
- 每日工作日志 → `docs/devlog/YYYY-MM-DD.md`（**只追加**，不覆盖）
- 跨项目的个人偏好 → `~/.workbuddy/MEMORY.md`

## 领域约定

- **角色代号**：`data.json` 里的 `agents[].name` 是内部代号（anbi/tsubaki/…），
  `agents[].id` 与公开的角色 ID 表对齐（1011=anbi … 1641=pheony、**1651=kafka**）。
  代号→中文名映射在**两处**且必须同步：`index.html` 的 `AGENT_CN` 和 `fetch_wiki_assets.py` 的 `AGENT_CN`。
  改了一处就要改另一处。
- ★ **加新角色 / 新邦布的标准流程（2026-10-31 加 kafka + 梦游布时定的）**：
  1. `build_data.py` 的 `BUDDY_NAMES`（邦布中文名）/ `suit_names`（套装名）先补，
     再跑 `python build_data.py` —— **直接手改 data.json 会在下次重生成时被冲掉**。
  2. 两处 `AGENT_CN` 同步加中文名（index.html + fetch_wiki_assets.py）。
  3. 跑 `node smoke_test.mjs`，里面有「kafka 进表 / 54024=梦游布 / 邦布下拉显示中文名」的断言。
  - **中文名数据源**（都验证过，别再瞎猜）：
    - 邦布：nanoka `https://static.nanoka.cc/zzz/<ver>/bangboo.json`（有 zh）+ gachabase
      `https://zzz.gachabase.net/bangboo/beta?lang=zh-CN` 里的 `name:{key,text}`（**新邦布只有这里有**）。
      2026-10-31 两边各 42 条完全一致，gachabase 多一个 `54024 梦游布`。
    - 角色：nanoka `character.json`（会滞后，3.4.1 快照里**没有 1651**）+ gachabase `/agents`。
  - **没有官方名的别编**：模板里 `50001`/`50002`/`55001`/`55002`/`56001` 两个源都没名字
    （特殊/占位模板），`buddies[id]` 留空 → UI 回退成 `#id`，这是预期状态。
    `kafka` 现在官方是 `(Test1)卡芙卡`（测试占位），我们按社区译名显示「卡芙卡」并去掉前缀。
- ★ **`data.json.buddies` 是「邦布 id → 中文名」，`G.data.buddies` 是「存档里的邦布数组」**
  —— 同名字两个含义，2026-10-31 真踩过：`renderBuddyPanel()` 写成 `G.data.buddies[id]`
  取不到名字，下拉只显示 `#54023`。名字表要读 **`S.buddyNames`**（`loadData()` 从
  `d.buddies` 灌进去）。
- **套装**：`suits[].id` → 中文名在 `build_data.py` 的 `suit_names`（未知 id 回退成 `套装 <id>`）。
  新增套装要同时改 `build_data.py` 和 `data.json`。
  **`gear_io.py` 的 `SUIT_NAMES`/`STAT_NAMES` 只是兜底**——启动时会用 `data.json` 覆盖，
  所以别再手写那两张表（曾经和 data.json 漂移出 14 个错名：31500 显示成「坚硬磐石」实为「灵魂摇滚」、
  33700/33900 互相错位、34100/34200 还是「新套装341」占位）。
- **`data.json` 的 `version` = 资源版本，不是客户端本体版本**（2026-10 踩过）：`build_data.py` 的
  `detect_version()` 先读 remielle README 的 `Currently supported client version`，读不到才回退
  `<游戏>\version_info`。因为 `assets/filecfg` 跟着 remielle 的版本 commit 走，而 `version_info`
  是客户端本体——两者会短暂错开（2026-10-24 资源已到 3.4.1、本体还在 3.3.4，只升了配件）。
  对不上的时候**别按 version_info 手改 version 字段**，否则新角色/新套装的新增会被误当成旧表。
- **新套装没有中文名时别瞎猜**（曾经 34300/34400 就是这样）：回落成 `套装 <id>` 是**预期状态**，
  UI 里能正常选、能正常写盘。**不要**根据套装效果自己编名字（会污染 data.json）。
  ★ 2026-10-30 已从 gachabase `/drive-discs/beta` 拿到真名：**34300 = 星之碑**、
  **34400 = 赤翼夜曲**，已写入 data.json。规则是 `/drive-discs` 会 308 重定向到 `/beta`，
  直接抓 beta 页更快。截图里的 `name.text` 就是中文名。
  图标两个源都没有（`icon_path_hash: null`），用首字占位图。
- **套装效果文案单独存 `assets/suit_effects.json`**（`fetch_suit_effects.py` 抓 gachabase 的
  `set_effects[].description`）。编辑器里选中套装会显示 2 件/4 件效果 —— 新套装还没名字时，
  这是唯一能认出它是哪套的东西，别删。文案带 `<color=#XXX>` 标签，`plainFx()` 显示前剥掉；
  文件缺失/抓不到时前端静默降级（只显示「套装 <id>」），不影响选盘写盘。
- **词条表要手工补**：`build_data.py` 的 `STATS` 是手工整理的（`assets/filecfg/*.zon` 只有数字 id，
  remielle 没有本地化表）。新词条照 `gamesv/src/logic/battle.zig` 的属性枚举补；
  元素伤的 id 见下一条，**别按直觉排**。
- ★★ **元素伤 id 是「枚举顺序」不是直觉，别再按属性直觉排（2026-11-04 朋友报的真 bug）**：
  症状「盘子编辑里选的电伤主词条，游戏里是以太伤」。根因：`build_data.py` 的 `STATS` 把
  315/316/317/318/319 五个元素的中文名**整体错位**（写成 Phys=317 / Ice=318 / Elec=319 /
  Ether=315），于是「电伤」绑到了 31903（其实是以太）→ 写盘后游戏按 key 解释就成了以太伤，
  物伤/冰伤/以太也一起错。**正确表（唯一事实来源，改前先核三处）**：

  | key | 元素 | 中文 |
  |---|---|---|
  | 31503 | Phys（源码叫 `Physics`） | 物伤 |
  | 31603 | Fire | 火伤 |
  | 31703 | Ice | 冰伤 |
  | 31803 | Elec | 电伤 |
  | 31903 | Ether | 以太伤 |
  | 32303 | Wind | 风伤 |

  三步交叉验证：① `gamesv/src/logic/battle.zig` 的 `Property` 枚举；② 客户端
  `EquipmentSuitTemplateTb.zon` 的 2 件套属性（32600 獠牙=物、32200=火、32500=冰、
  32400=电、32300=以太、33900=风）；③ gachabase 中文套装文案。
  **四处必须同步**：`build_data.py` 的 `STATS`、`data.json`（跑 `python build_data.py` 重生成，
  别手改）、`gear_io.py` 的 `STAT_NAMES` 兜底、`gen_usd.py` 的 `P`。
  前端 `applyGear()` 的 `normalizeStat()` 会按 key 覆盖老存档/老草稿里的错名字
  （只改显示层，写盘只读 key/base/add，所以修标签不会改坏已有存档）。
  回归：`stat_labels_test.py`（43 条）、`element_disc_roundtrip_test.py`（21 条，真写盘读回）、
  `smoke_test.mjs` 里 8 条（资源表标签、下拉 value=31803、老档案错标签校正）。
- **路径要可移植**：`config.json` 里配的路径只在磁盘上真实存在时才采信，否则走 `locate.py`
  扫盘探测（按 `zig-out/bin/rmctl.exe` 等特征文件）。给别人用时不要写死绝对路径。
- ★ **自动探测要认「游戏根里还套一层版本目录」（2026-11 用户朋友报的真 bug）**：
  症状「自动读取路径不对 / 客户端没找到」，用户原话「你找的是 `D:\zzz`，实际上他的包在 `D:\zzz\3.2`」。
  根因两条，都已在 `locate.py` 修掉：
  - 旧 `_candidates_under` 只扫**最深 2 层**，`D:\zzz\3.2\remielle` 永远扫不到。
    现在是 `_walk()` 有预算的**广度搜索**（6 层 / 8 秒 / 6 万目录，跳过
    `windows`/`node_modules`/`.zig-cache`/`appdata`），名字命中的目录优先出队。
  - `game_root` 不能只取 `remielle.parent`：真实布局可能是 **remielle 在 `D:\zzz\remielle`，
    客户端在 `D:\zzz\3.2`**（版本目录）。`locate.game_root_of()` 顺序：① config 的 `game_root`
    ② 父目录本身是游戏根 ③ **父目录下面的版本目录**（`find_game_root_near`：
    `remielle.exe`/`ZenlessZoneZeroBeta.exe`/`version_info`/`*_Data`）④ 父目录带 remielle 子目录
    ⑤ 往上 3 层。别把 ③ 挪到 ④ 后面——会误认成外层壳目录。
  - `Persistent/LocalStorage` 是**弱特征**：客户端的 `ZenlessZoneZeroBeta_Data\Persistent\LocalStorage`
    也有它，曾被误判成 remielle 根（候选里冒出 `…Beta_Data`）。`is_remielle_root()` 现在
    强特征（`zig-out/bin/rmctl.exe` / `assets/filecfg/AvatarBaseTemplateTb.zon` / `gamesv/config.zon`）
    命中即可；弱特征命中还要求 `_is_client_data_dir()` 为假。
- ★ **「固定路径设置」在 UI 里（`📁 路径`），别再让人手改 config.json**（2026-11 用户要求：
  「能不能给个固定路径的设置，万一你找不到它也可以手动调」）：
  - 入口：工具栏 `#btnPaths` + 顶部状态徽章 `#health`（路径有问题时徽章可点）。弹窗 `#pathMask`。
  - 接口：`GET /api/paths`（当前生效+来源+config 值）、`POST /api/paths/inspect`（只识别不写）、
    `POST /api/paths/set`（写 config.json + **立即生效**）、`POST /api/paths/scan`（扫盘列候选）。
  - `server.py` 的路径全局由 `apply_paths(cfg)` 统一算；`/api/paths/set` 调一次就让
    `gear_io.SAVE_DIR` / `gen_usd` / `LOG_DIRS` 全跟着变 —— **不要**再让各模块自己读 config 算路径。
  - 保存走 `locate.locate_from()` 真去磁盘验，验不过返回 400 且**不写 config**；
    `write_cfg_file()` 只 merge 这几个键，绝不覆盖 `port` / `update_repo`。
  - 「识别一下」必须先于「保存」：用户粘的往往是**游戏根的上一层**（`D:\zzz`），
    `locate_from` 会在下面浅扫 3 层并把候选列出来。
  - 回归：`python locate_test.py`（28 条：3/5 层布局、版本目录、`*_Data` 假阳性、扫盘预算、
    启动器注册表线索不串游戏）、
    `python paths_test.py`（33 条：真 HTTP → 写 config → 立即生效 → 坏路径不写盘 → clear）、
    `node smoke_test.mjs` 里 21 条路径弹窗断言（按钮、五行状态、只识别不保存、扫描选用）。
  - `.locate_cache.json` 是**本机专属**的扫描缓存（6 小时有效，路径失效自动丢），
    `pack_update.py` / `pack_portable.py` 都排除它 —— 千万别打包发出去。
- ★ **remielle 补丁内置在工具里（`remielle_patch.py`，2026-11-01）**：
  用户明确要求「工具内置一个对 remielle 进行操作的功能，我让他打 patch 估计他会搞错」。
  - UI：`路径` 弹窗里的「④ 服务端补丁」；接口 `GET /api/remielle/patch/status`、
    `POST .../apply`（支持 `dry` 试运行 + `build` 顺带编译）、`POST .../revert`。
    节号顺序是 **①手动指定 → ②自动探测 → ③服务端源码版本 → ④服务端补丁**，
    别再插乱（曾经出现 ①③④② 那种顺序，用户按编号找菜单找不到）。
  - **补丁内容**：`endBattle` 把结算 pb 写到
    `Persistent/LocalStorage/endbattle_<时间戳>.pb`，工具的战绩卡就能出完整
    C/D/E 图，**不需要第三方 combat-log 插件**（网站现在也是主推上传 .pb）。
    配套脚手架：`Server`/`Frame` 各加 `io` 字段、`Server.init(io, ...)`、
    5 处 `Frame` 字面量、`handlers.zig` 允许收 `*const Server.Frame`。
  - **不要改回 `git apply`**：上游版本一换 patch 就废。现在是**源码锚点插入** +
    原子性（任一锚点找不到就整体放弃、一个字节不写）+ 自动备份
    `remielle_patch_backup_<时间戳>/` + `saveBattleLog` 关键词判幂等。
  - 两个踩过的编译错误，别再犯：
    ① 删 `_ = message;` **必须限定在 endBattle 函数体内** —— 用 `count=1` 全局删会把
       `getHollowData` 那处也删掉 → `unused function parameter`；
    ② `player.zig` 的**每一处** `Frame` 字面量都要补 `.io`，只补第一处 →
       `missing struct field: io`。
  - 回归：`python remielle_patch_test.py`（**51 条**：干净副本打补丁 → **能 zig build 通过** →
    幂等 → revert 与 HEAD **逐字节一致** → 无备份时反向剔除 → 半打状态识别 → 缺文件整体放弃）。
    注意它会在 `%TEMP%` 造副本，**不碰真实仓库**。
  - `GET /api/remielle/patch/status` **必须放 do_GET**（放 do_POST 会 404 —— 这个坑踩过两次）。
  - ★★ **「还原也要真的还原干净」（2026-11-02 用户报「还原也没用」）**：
    以前 `apply()` 只备份**这次真正改过**的文件、`revert()` 只认**最新一份**备份：老补丁用户
    点「打补丁」时只需补 `build.zig` → 备份里只有它 → 点「还原」只还原 1 个文件 →
    其余仍是补丁态 → `git status` 永远脏 → `git pull` 被拒的死循环。
    现在的硬规矩（改这个文件前先读 `revert()` 的 docstring）：
    - `apply()` 备份**全部 `TARGET_RELS`**，且已打过补丁的文件先 `unpatched_text()` **反推出干净版**再存；
    - `revert()` **逐文件**在所有备份里找干净副本（新→旧），找不到就**反向剔除**
      （用户点过「⑤ 清理」把备份删了 / 拿到别人打好的源码，这两种情况都要能还原）；
    - 反向剔除**作用于当前文件**而不是直接拿备份覆盖 —— 补丁区之外的用户改动必须保留；
    - 反向剔除的判据要**宽容又保守**：注释文字在不同补丁版本里不一样（本机真实源码是
      `/// I/O implementation (handlers that write files, e.g. battle logs).`），
      所以靠「注释里带 I/O / battle log / Server.io 特征词 + 紧跟 `io: Io,`」识别，
      宁可漏剔（会被 `stillPatched` 抓住）也不能误删上游自带的 `io: Io,`；
    - `status()` 报 `files` / `patchedFiles` / `partial`：**「补丁只打了一半」必须看得出来**
      （以前只看 quest.zig，半打和没打长得一模一样）；
    - `revert()` 返回 `nonPatchChanges`：**还原 ≠ git 干净**。`Calendar.zig` 的 save_version、
      `rmctl/main.zig` 的 `ok:` 输出这些是用户/群友自己的改动，工具不许动它们，
      但必须**如实告诉用户**「这些还在、pull 仍会被拒、直接点打补丁就行」。
- ★★ **音擎 item_id 写进存档会让服务端崩（2026-11-05 真事故，朋友报的）**：
  症状：玩家一登录，服务器就
  ```
  debug(remielle-gamesv): player from 127.0.0.1:xxx has logged in into account with uid 666
  thread 7572 panic: invalid enum value
  ```
  整个 gamesv 进程退出。根因链：`gamesv/src/app.zig:256` → `Server.loadPlayerProperties`
  →`loadPlayerPropertiesFromSave`→`Properties.fromPlayerSave`（`Properties.zig:629`）的
  `weapon.ids[i] = @enumFromInt(item.id)`。`Weapon.Id` 是编译期 `.exhaustive` 枚举
  （值域 = `assets/filecfg/WeaponTemplateTb.zon` 的 `item_id` 全集），**越界即 panic**；
  而 panic 不是 error 值，`loadPlayerProperties` 的 `catch` 兜不住 → 进程直接死。
  **删掉 USD 就"好了"是因为空档不走 `fromPlayerSave`** —— 老号必中。
  - 事故 id：**14165**。3.4.2 的 `WeaponTemplateTb.zon` 里 14160–14166 只缺 14165
    （14164 属 1641、14166 属 1661）。★ **但 3.4.3 上游模板里 14165 是存在的**
    （`Weapon_S_1651` / avatar_id 1651）—— 也就是说这场事故真正的根因是
    **我们的工具模板落后于游戏**，不是"用户输了一个不存在的 id"。
    这条纠正很关键，别再把 14165 当成"非法 id"的典型。
  - ★★ **口径已改：音擎 id 不在资源表 → 只软提醒，绝不拦导出（2026-11-07 用户明确要求）**：
    原话「拦截这一块每次更新就慢人一步，希望只做软提醒，不要强制不准导出。
          你不能确定你的工具是否就是最新的，所以不要觉得工具没有的就不准用」。
    `_valid_weapon_ids()` 读的是**本机模板快照**，游戏更新比工具快是常态 ——
    拿它当"游戏里有没有"的判据 = 用一个可能过期的预言否决用户的存档。
    现在的分工（**改这个文件前先看清，别把软提醒改回硬拦**）：
    - `verify_bin()` 的 `problems` 只装**真会把存档写坏的结构性错误**
      （equip uid 重复 / 同一件盘被多个盘位引用 / 盘位指向不存在的 uid / 盘位与 itemId 不符）；
      这几条**仍然硬拦**（`ok=False` → `/api/bin/build` 不写盘、前端拒绝下载）。
    - `verify_bin()` 新增 **`warnings`**：只装「工具不认识」类（音擎 id 不在资源表）。
      **绝不影响 `ok`**；前端三处（`deployToLocal` / `runAutoDeploy` / `exportBin`）
      只打黄字日志、照常导出；自动保存那条只提示一次（`G.__warnedSoft`）。
      `warnings` 文案必须同时说两件事：① 可能是工具旧了，照常导出；
      ② 若 id 是手输猜的、游戏里其实没有，服务端读档可能 panic。
    - `badWeapons` 保留（名单本身，给命令行/UI 展示），但它不再是"拦截"的依据。
    - `#eWeaponAdd` 手输表外 id **不再弹 confirm**（用户明确说不要拦），只记一条软提醒。
    - 「删除」按钮 `#eWeaponDel` **保留**：手输错了还得能清掉
      （从背包彻底移掉 + 解绑戴着它的角色 + **置 `G.data.changedWeapons = true`**，
      不置的话武器段走「原样保留原档字节」，删了等于没删）。
      ★「卸下」不够 —— 它只把 `weaponUid` 归 0，id 还在背包里、还会被写进档。
  - 命令行兜底 `fix_weapon.py`（默认只检查，`--fix` 才写，`--all` 扫全部 USD）：
    **不要**在里面用 `gear_io.write_bin()`，它固定写 `gear_io.SAVE_DIR`，`--save-dir` 会写错目录
    （第一版就踩了，把修好的档写进了真实存档目录）。自己写 `.bak2` + `backups/` 双备份。
  - 回归：`python weapon_id_test.py`（**17 条，语义已按软提醒重写**：软提醒不再让 ok=False、
    warnings 文案两半都在、**结构性错误仍硬拦**、14165 现算合法、删完恢复完全干净）
    + `node smoke_test.mjs`（手输表外 id 不弹 confirm 且能加、仍记软提醒、14165 显示专属音擎）。
    ★ 造"结构性损坏"样本**不能用 `build_bin_from_gear`**（它会自己分配不冲突的 uid，撞不上），
    要拿已构建的合法 bin → `parse_message` → 改一个盘位引用 → 按 `(wire, value)` repack
    （wire 0 用 `f_varint`、wire 2 用 `f_bytes`，否则解析回来就散架）。
  - **还欠着**：`Properties.fromPlayerSave` 里约 30 处 `@enumFromInt` 仍是裸的
    （角色 id / section id / day_of_week / show_weapon / `Properties.zig:317` 的裸 `.unwrap()`），
    从别处拿来的档还是能绕过。根治要改服务端源码，走 `remielle_patch.py` 那套锚点插入。
  - ★ **资源表落后是常态，更新节奏要跟上**：判"有没有新东西"永远看
    `git fetch` + `git show origin/<branch>:assets/filecfg/...`，别只看本地 `data.json`。
    2026-11-07 就是这么发现 14165 / 54025 的（本地 3.4.2，上游已 3.4.3）。
- ★ **邦布养成线在上游是空的（2026-11-01 查证）**：朋友反馈「邦布精5是假的、只有精1」。
  查源码确认**不是某个邦布的 bug**：`refine` 只在 `Weapon.zig`；`Buddy.star` 只定义、
  **从不参与计算**；`skill_levels` 只被 `packers.zig` 打包给客户端显示，`battle.zig` 里
  **buddy 零命中**；伤害是客户端上报的（`EndBattleCsReq.buddy_member_data`）。→ 只是「存着好看」。
- **端口要能顺延**：`server.py` 端口被占用会自动 +1 试到 +40，并把实际端口写回 `config.json`；
  前端同源时用相对路径自动跟随。别改回「占用就退出」——本机常年跑着别的服务。
  **注意端口是"粘"的**：启动端口 = `config.json` 里的 `port`（`DISC_TOOL_PORT` 可覆盖），
  一旦顺延过就一直是新端口。要挪回 8765 得先改回 config.json 再重启（2026-10-02 踩过）。
- **头像/图标路径**：`assets/avatars/<代号>.png`、`assets/discs/<套装id>.png`，前端直接用代号拼路径，
  不查 manifest；缺图走 `onerror` 收起 img，显示彩色首字。
- **wiki 文件名**（很重要，搞错会下到立绘而不是头像）：
  - 角色头像 = `角色头像-<游戏内短名>.png`（250×250 正方形）。
    短名和显示名经常不同：星见雅→`雅`、猫宫又奈→`猫又`、狛野真斗→`真斗`、派派·韦尔→`派派`；
    `「扳机」`/`「席德」`/`「11号」` 这类艺名**必须带「」**。
    映射在 `fetch_wiki_assets.py` 的 `AGENT_WIKI`（`AGENT_CN` 只管界面显示名）。
  - 套装图标 = `驱动盘-<套装名>.png`（156×156 正方形）。
  - 注意 `<中文名>.png` 有时也能下到，但那是**立绘裁图**（如 `安比.png` 是 397×335），
    当头像用会被裁得很难看。
  - 想查真实文件名：抓角色页 HTML，抠 `px-` 开头的 thumb URL，`px-` 后面就是原始文件名。
- **盘位不能互换**：ZZZ 的盘位跟 itemId 绑死（2 号盘只能在 2 号位），换位会写坏存档。
  `swapSlots` 已删除，拖拽只能往虚线区卸下（`unwearSlot`）。别再把这个功能加回来。
- **有效词条口径**：不要恢复 `EFF_KEYS` 那种「把攻击力%/穿透/精通都算有效」的汇总——
  对大多数角色每条副词条都算有效，指标没有区分度。
  现在的口径是 `countSubs()`：每条属性各自统计「出现 1 词 + 每次强化 1 词」，只有双暴做汇总。
- **合理 / 无限制两套词条口径**（`G.unlimited`，编辑器里的「⚗ 无限制模式」按钮 / 快捷键 `U`，
  状态记在 localStorage 的 `discTool.unlimited`）。
  （2026-10-02 应要求改名：原「不合理模式」/ 代码里的 unreal 已全部统一成「无限制 / unlimited」——
  UI 文案、标识符、测试、文档都改了；老日志里的「不合理模式」就是现在的「无限制模式」。）
  - 默认（合理）= 老行为：主词条只列 `mainSlots` 里含该位置的、副词条只列有 `subBase` 的。
  - 无限制 = 两个下拉都放开成资源表全部词条：主词条不限位置（6 号位也能选穿透率），
    副词条能选「主词条专属」词条（穿透率/异常掌控/元素伤/能量/冲击力），同盘允许副词条 = 主词条。
    用途是复刻游戏里刷不出来的盘（例：6 号位主词条穿透率 + 副词条 12% 异常掌控）。
  - **只管「能选什么」，不动写盘格式**：itemId 仍 = 套装 `itemBase` + 位置，词条仍是 `{key, base, add}`。
    关掉开关不会改已存下来的盘；存档里不合规的主词条会以下拉里「（当前·不合规）」的额外选项保留，
    **不要**改成静默回退到第一项（那等于悄悄改盘）。
  - 主词条专属词条当副词条时没有 `subBase`，用 `subBaseOf()` 拿 `mainBase` 兜底。
  - **主词条初始值可改**（超级盘，合理模式也开着）：主词条下方的 `eMainBase` 默认填该词条标准
    `mainBase`，改了就按改的写盘；`eMainWant` 是「目标显示值」，反推
    `base = 目标 ÷ (1+rate/1e4)`（% 类先 ×100；S 级 15 级 rate=30000 → ÷4.0，所以掌控 30% = base 750、
    12% = base 300）；「标准值」按钮还原 base 并清掉目标。换主词条会重置 base，改等级会按目标重算 base。
  - 副词条那一行第 4 个输入框是「目标值」：填**面板显示值**（12 = 12%）自动反推
    `base = 目标 ÷（强化次数+1）`（% 类词条先 ×100）；留空 = base 手填。手改 base 会清掉目标值锁定。
  - ★★ **换副词条必须把 base 重置成新词条的标准值（2026-11-04 朋友报的真 bug）**：
    症状「副词条后面的值没有自动改动，比如这个防御该 480 一个词条，但是还停留在暴击的 240 水平」。
    根因：换词条只调了 `applyWant(i)`，而它在「目标值」留空时直接 `return`，
    于是 `base` 停在上一个词条的值（暴击率 240 → 防御力% 还是 240，盘里只有 12% 而不是 24%）。
    现在是 `resetSubBaseToStat(i)`：**有目标值**按新词条重新反推，**没目标值**回到新词条
    `subBase`（主词条专属词条用 `mainBase` 兜底）。事件绑定里 `eSubKey` 走这个函数，
    `eSubWant`/`eSubRolls` 才是 `applyWant`，`eSubBase` 是 `clearWant`。
    主词条那边早就有 `syncMainBaseFromStat()`，别把它删了。
    回归：`node smoke_test.mjs` 有 8 条（起点 240 → 换防御% 必须 480、换攻击% 300、
    穿透值 9、目标值继续生效、手改 999 后换词条不能留 999、写进盘里 base=480）。
  - `planLoadout()` 收到 `o.unlimited` 时才放开「副词条不与主词条同 key」和 1/2/3 号位主词条自选
    （冒烟测试断言的就是**默认**口径，别把默认口径改掉）。

- **改盘什么时候生效（2026-12-01 订正，旧版这段写错了一句）**：
  - `gamesv` **登录时读盘**（`app.zig:245-257`：只有账号**第一次出现**才 `setDefaults`，
    已有玩家**每次登录**都 `loadPlayerProperties` 重新读 `USD_<uid>.bin`）。
    ★ 旧版这里写的是「只在第一次见到这个玩家时读档」——**错的**，害得用户每次部署都白停一次服务端。
  - 会**覆盖文件**的是 `savePlayer`：玩家**下线 / 被踢 / 服务端退出**时把内存档写回盘。
  - 所以正确姿势：**角色退出登录（退回标题 / 关客户端）→ 工具改 + 点「部署到本机存档」→ 再登录**。
    **角色不在线时不用停服、不用重启 gamesv**，部署直接生效。
  - 在线时改文件 = 白改（下一次下线被内存档盖回去）。
  - ★★ **自动保存（写盘）默认关**（2026-12-01 用户选的 A）：它只认「存档目录能写」，
    不知道角色在不在线，在线时会打出「已自动写入」的假成功，还把 `backups/` 的 20 个槽位占掉。
    改动照样进撤销栈 + localStorage 草稿（`scheduleSaveWork` 永不关）；写盘只走用户亲手点的部署。
    `G.autosave = localStorage.getItem(AUTOSAVE_KEY) === "1"` —— **别改回默认开**。
  - 源码在 `F:\3.2\remielle\gamesv\src\{app.zig,Server.zig,Persistent.zig}`，
    要复核就搜 `savePlayer(` / `loadPlayerProperties(` 的调用点。
- ★★★ **部署前必须踢掉在线会话（2026-12-01，用户报「每次开局前点部署都无效」）**：
  - **症状**：开局前点「部署到本机存档」→ 进游戏还是老数据 → 必须「进去 → 退 → 再部署 → 再进去」才行。
  - **真因**：gamesv 在**登录**时先把同 uid 的旧会话踢掉（`app.zig:225-226` 的
    `server.kick(...)`），而 `Server.kick()` 第一件事就是 `savePlayer()`（`Server.zig:415`）
    —— 把**内存里的旧档**写回磁盘。于是「角色还挂着会话时部署」= 白改：
    `部署(写新档) → 登录 → 踢旧会话 → 内存旧档覆盖回去 → 进游戏还是老的`。
    实证：`server_20261130_161342.err` 里 7 次「没有 disconnect 的连续 login」= 7 次 kick。
  - **现在的流程**（`deployToLocal`）：查在线（`GET /api/remielle/online?uid=`）→
    在线就**弹窗明说要踢人**（用户原话「A 但是说明一下要踢人。你修改本来就得退出才能加载，
    踢人也是省时间了」）→ `POST /api/remielle/kick`（rmctl `kick-player <uid>`）→
    等 1.2s 复核 → 再写盘。
  - ★ **不做「是不是在战斗中」的检测**：用户原话「不是说正在打，而是你在线要踢人就提醒一下
    弹窗就行了，检查在不在打成本高了」。**别再把 inBattle 加回来。**
  - **在线判据只能靠日志推**（ctl 协议没有任何读命令）：`server.online_uids()` 解析
    最新日志的 `has logged in into account with uid N` / `player from <addr> disconnected`。
    读不到日志 → `known=False`，**不许**据此断言「没人在线」（前端如实提醒）。
  - ★ **`/api/health` 以前漏了 `serverRunning` 字段**，而 `deployToLocal` 一直在读它
    —— 那个「服务端在跑」的确认框**从来没弹过**。别删这个字段（`online_kick_test.py` 守着）。
  - ★★ **坑 A：「假在线」导致永远改不了（2026-12-01 用户报「我说你这个不让改啊」）**：
    日志里出现 `error(remielle-gamesv::control): kick-player: player uid 666 is not online`
    —— 服务端亲口说这人不在线，可我们靠 login/disconnect 推出来的集合还认为他在线，
    于是「踢完复核 → 仍在线 → 中止」。两条原因：① `Server.kick()` **完全不写日志**，
    踢成功后日志里没有任何痕迹；② 「登录过、没看到 disconnect」≠「现在还在线」
    （异常退出 / 旧会话残留都会留下假象）。
    → 现在把那条 `kick-player ... is not online` 当成**服务端亲口说的反证**，见到就地划掉该 uid；
    → **并且彻底删掉了「踢完再用日志复核」那道闸**：rmctl 的返回值才是权威
      （rc=0 = 踢成功；no_entry = 本来就不在线）。日志只用于「要不要提示你踢人」，
      **绝不拿它当写盘前的硬闸**。
  - ★★ **坑 B：kick 之后服务端还在写盘（2026-12-01 用户问「踢人后服务器还要写回磁盘吗」）**：
    `control/player.zig` 的顺序是 `sendEvent(Ack)` **在前**、`server.kick(...)` 在后，
    而 `kick()` 第一件事就是 `savePlayer()`。所以 **rmctl 拿到 ACK 时服务端可能还在写盘**，
    固定 sleep 一个值是在赌 —— 赌输了就是「我们写完 → 服务端又盖回去」。
    → `deployToLocal` 现在调 `waitDiskSettled(uid, {quietMs:900, maxMs:6000})`：
      轮询 `/api/save/meta` 直到 **mtime+size 连续 900ms 不变** 才继续；
      到 maxMs 还在变就**放弃本次写入**（写了也会被盖），让用户过几秒再点。
    → 落定之后要**把 `G.diskMtime` 基线跟过去**，否则 `diskChangedElsewhere()` 会把
      服务端这次写盘误判成「别处改过」，多弹一个莫名其妙的覆盖确认。
  - 回归：`python online_kick_test.py`（26 条：日志解析 / **假在线反证** / 顺序敏感 /
    known=False / no_entry 不算失败 / health 带 serverRunning / 两个接口真 HTTP）
    + `node smoke_test.mjs` 里 14 条（online→kick→**meta* 等落定**→build 的完整顺序、
    弹窗必须说「会踢下线」、取消时既不踢也不写、不在线时不踢直接写、判断不了时如实提醒、
    **弹窗里不许出现「正在战斗」**、踢完不许再用日志复核）。
- **盘位操作对背包的影响**（用户会盯着顶部「穿着 / 背包」数）：
  - 拖到虚线区卸下 → 背包 +1；「清空该位置」→ 背包 +1；「一键生成」覆盖 → 旧盘全部退回背包（+N）。
  - 「从仓库穿戴」到某位置 → 背包 -1，原来那件退回背包（净 0 或 -1）。
  - **「应用到该位置」（表单）= 改写当前这一件盘**：uid 继承所以**背包数不变**，原来那件的内容被替换
    （Ctrl+Z 可撤销）。想保留原来那件 → 先「清空该位置」再配。日志里会写明是「改写同一件盘 uid N」还是
    「该位置原来是空的 → 新盘」。
  - 「补齐空位」只填空位，不动背包。
- **顶部状态行 `#gearStat` 必须实时算**（`updateGearStat()`，在 renderAgents/renderEditor 里调）。
  曾经只在 `applyGear` 里算一次，编辑时从不刷新 —— 用户看到「给位置加了盘，仓库数量不变」以为功能坏了。

## 写盘的 uid 规矩（踩过大坑，别改回去）

- 前端表单建的盘**没有 uid**（`discFromForm` 不写 uid）。后端 `gear_io.build_bin_from_gear` 里：
  - 对「原档有 + 没标进 `changedEquipUids`」的 uid，`encode_disc` 会**原样返回原档字节**（字节级无损用）。
  - 于是改盘必须成对做两件事：`commitForm` 把原盘的 uid **继承**给新盘，并把该 uid 标进
    `changedEquipUids`。只继承不标记 = 改动被原档字节顶掉。
  - 新盘（真正的新建）分配 uid 时**必须避开原档已用的 uid**。曾经从 0 往上分配，而原档 uid 正好是从 0
    连续的，撞号后新盘被换成原档那件旧盘——症状是「改完导出/部署，游戏里盘子没变 / 多出一件仓库旧盘」。
- 回归测试：`python bin_roundtrip_test.py`（改盘 + 空位新盘 → 建 bin → 读回 + 其余盘零漂移）。
- **部署/导出前的硬闸**：`verify_bin()` 不只看结构，还查一致性 —— equip uid 重复、同一件盘被多个盘位
  引用、盘位指向不存在的 uid、盘位与 itemId 不符（`itemId % 10 != 盘位`）。任一条命中就
  `ok=False` + `problems=[...]`。
  **硬闸必须在服务端生效**（`/api/bin/build`：`write and not check.ok and not force` → 直接返回
  `written=False`，不调 `write_bin`）。曾经只在前端提示，结果是「日志说拒绝了、文件其实已经写完」。
  前端只有 `deployToLocal` 会在用户二次确认后带 `force:true` 重发（自动保存永不 force）；
  务必要看 `data.written` 而不是自己猜。
  别把这几条检查删掉：2026-10-02 就是靠它们才发现玩家存档被撞号写坏了
  （症状：**「改什么套装都没用，游戏里全变成同一件盘」**，因为新盘全被塞进同一个 uid）。
- **从脏档构建不会自动修好它**：`build_bin_from_gear` 对「未改动角色」是**原样写回原档字节**，
  所以坏掉的盘位引用会跟着一起回来（自检也会照样报脏）。修存档要显式重建受影响的角色
  （把那些角色放进 `changedIds`，或按 2026-10-02 的修复方案换掉坏盘位）。
- 前端 `eBagWear`（从仓库穿戴）会拦「N 号位的盘穿到 M 号位」——盘位不能互换，硬塞会写出
  上面那种「盘位与 itemId 不符」的坏盘。
- **「改当前盘子（套装/词条）」= 原型换装 + 批量改词条**（`openRetrofitModal` / `applyRetrofit`，
  工具栏按钮 `#eRetrofit`）：以角色**当前戴的盘**为默认值，把 `suitId` / `suitName` / `itemId` 换掉；
  `level`、`star`、**`uid`** 永远沿用。词条区是两个独立开关（2026-11-19 用户要的「把一键生成 6 件盘搬过来」）：
  - **☐ 重配主词条**：4/5/6 号位下拉默认就是这件盘现在的主词条；合理模式下 1/2/3 固定
    （`FIXED_MAIN`），开了无限制模式才有 1/2/3 下拉。**选回原来那条时整块不动**
    （否则会把用户手调的自定义 base 冲成标准值）。当前主词条不在下拉里时补一个
    「（当前·不合规）」选项 —— 静默回退成第一项等于悄悄改盘。
  - **☐ 重排副词条**：每条填「一共几词」，默认值按现有 6 件盘上的 `add` 合计填；
    分配直接复用 `planLoadout`（新增 `o.onlySlots`，只在**真正戴着的盘位**上分，空位不参与）。
    同一个词条还留在同一件盘上时保留原来的 `base`（复选框 `#rfKeepBase`，默认勾），新出现的词条才用
    `subBaseOf()`。
  - 两个都不勾 = 老行为（只换套装）。`applyRetrofit(ag, changed, stat)` 的第三个参数为 `null` 时完全旧语义。
  - 与「一键生成 6 件盘」的分工：后者从零按词条数重排、新盘新 uid、旧盘退回仓库；
    前者是同一批盘换内容，**uid 继承 → 背包数量不变**。
  - `itemId` 必须重算成 `新套装 itemBase + 盘位`（盘位跟 itemId 绑死，不能沿用旧套装的 itemId）。
    只重配词条、不改套装时 `from === to`，itemId 也随之不变。
  - **6 件同套时批量换装不能按 suitId `if (from === lay.suit4) ... else if (from === lay.suit2)` 分组**：
    此时 `suit4 === suit2`，所有行都会命中第一支，改 4 件套会把 6 件全改成新套装（用户报「6 个套装一样」）。
    现在 `currentSuitLayout` 在没有第二套时把占用的盘位按序拆成**前 4（slots4）/ 后 2（slots2）**（两组互斥），
    `rfApplyBatch` 按**盘位**映射目标套装，不再按 suitId 比较；弹窗对同套布局也明示了这个分法。
    回归：`smoke_test.mjs` 的「6 件同套」4 条（分组互斥 / 只改 4 件套时 2 件不动 / 同时改得 4+2 / 套用后落盘 4+2）。
  - 动过的盘必须全部标进 `changedEquipUids`（`applyRetrofit` 里逐个 push），否则后端走
    「原档有 + 未标改动 → 原样返回原档字节」，换的套装/词条会被悄悄顶掉。勾了词条开关时
    **所有戴着的盘位都算「动过」**（词数是全局重排的）。
  - 空位不在这里造盘（保持「补齐空位」按钮的职责）。
  - 回归：`node smoke_test.mjs`（旧 11 条 + 新 16 条 + 6 件同套 4 条：两个开关默认不勾、表单隐藏、默认值=原盘、
    词数默认按合计填、只改 4 号位主词条、副词条按填的词数重排、1/2/3 与 5/6 号位不动、
    同盘同词条保留 base、uid/等级/星级/背包不变、changedEquipUids、Ctrl+Z 整体回滚）；
    `bin_roundtrip_test.py` 有 3 条写盘断言；`sandbox_retrofit_test.py` 是**沙箱全链路**
    （真实 HTTP → 写盘 → 读回：① 换套装 ② 重配主词条+重排副词条，其余盘位 0 漂移）。
- **`encode_disc` 不能用 `or 默认值` 兜 `star` / `level` / `add`**（2026-10 修）：真实存档里
  盘的 `star` 全是 0、主词条 `add` 全是 0，写成 `int(d.get("star") or 5)` 会把这些 0 改成 5/1 ——
  于是「只换套装」这种局部改动会连带把星级和主词条字段改掉（沙箱回测抓到的真问题）。
  正确写法：`int(_v) if _v is not None else 默认值`。改这里必须跑 `bin_roundtrip_test.py`。
- **音擎（武器）显示口径**（2026-10-26 用户定的）：
  - **S 级** → 只显示「专属音擎·角色名」（谁的专武），**不显示真名**。
  - **A / B 级** → 显示**真实中文名**（`assets/weapon_names.json`，gachabase `/w-engines?lang=zh-CN` 抓）。
  - **归属不用爬**：武器 id 的**后两位 = 角色 id 的中间两位**（1641 → 14164）。
    3.4.1 的 105 把武器实测 100% 成立（64 把专武全中、0 例外）。
  - 存档里的武器对象只有 `{uid,id,level,star,refine}`，**没有 name/avatarId**，
    所以 `weaponNameOf()` 要先拿 id 去 `templateWeapons` 补，再判断归属/取名。
  - 抓不到名字时降级：S → 「专属音擎·角色名」或原代号；A/B → 「A级音擎 #id」。**不要编造名字。**
  - `fetch_weapon_names.py` 失败（gachabase 522 等）时**不写文件**并返回非 0，
    避免把空表当成"已抓到"；站点恢复后重跑即可。
  - **礼貌抓取**（2026-10-26 加）：一次运行只发 1~2 个请求（gachabase 列表页一个响应就带全部名字，
    不翻页、不遍历详情）；24h 内重复运行直接跳过（状态在 `.weapon_names_fetch.json`，
    要重抓加 `--force`）；重试 2 次、间隔 5s；单线程、普通 UA。
    **不要**把它改成多线程/翻页/遍历详情页。
  - **nanoka（zzz.nanoka.cc）不能当数据源**（2026-10-26 查证，别再试）：
    robots 允许抓取（`Allow: /`，`ai-train=no, use=reference`，我们是引用），
    但页面是纯客户端 SPA —— HTML 里零武器名，`__data.json` 只返回语言壳（122 字节），
    试过多个变体全是壳或 404。挖内部 API 要逆向 JS bundle，属于恶意且没必要。
    **按现有口径 A/B 级已 100% 覆盖，缺的两个都是 S 级（不需要真名），nanoka 没有增量。**
  - 回归：`node smoke_test.mjs` 有 9 条断言（S 级归属、S 级不显示真名、A/B 真名、
    只给 id 也能认、未知 id 不崩、下拉渲染不含光秃秃的 `Weapon_S_`）。
  - ★ **改音擎属性 / 清理音擎**（2026-11-13 用户要的「穿戴的武器能修改精炼吗，还有武器清理」）：
    - 背包 `weapons[]` 和角色身上的 `weapon` 是 JSON 里**两份独立对象**（同一把序列化两次）。
      改 `level/star/refine` 必须两边同时改，否则「当前佩戴」那行和写盘结果会对不上
      （`#eWeaponApply` 就是按这个写的，改完还会同步所有引用同一 uid 的角色）。
    - **必须置 `changedWeapons`**：`build_bin_from_gear` 对「原档有 + 没标改动」的武器段
      **原样返回原档字节**，只改数据不置标志 = 改了等于没改（2026-11-05 删音擎已踩过一次）。
    - UI：`#eWeaponLv` / `#eWeaponRefine` / `#eWeaponStar` + `#eWeaponApply`，默认选中
      **当前佩戴的那把**，所以「戴着也能改」，不用卸下重戴；精炼/星级的下拉遇到老档里的
      非标准值（如 refine 0）会把当前值保留成选项，**不能**把它悄悄改成 1。
    - 清理三兄弟：`#eWeaponDropBad`（表外 id）、`#eWeaponDropDup`（同 id + 同精炼的多余副本，
      优先保留有人戴的那把）、`#eWeaponDropDangling`（角色 weaponUid 指向背包里不存在的音擎
      → 只清绑定不删东西），都先弹 confirm 列清单。三者走同一个 `dropWeaponsByUid()`：
      删背包 + 解绑角色 + 置 `changedWeapons` + `setDirty`。**表外 id 仍是软提醒口径**
      （能加能导出），清理只是用户主动点的批量动作，不是新拦截。
    - ★ 老 bug（顺手修了）：`+下拉.value || 0` 会把空选中转成 0，于是没选东西点「删除」
      会去删背包里 **uid 0 那把**。现在 `selectedWeapon()` 先判 `raw === ""`。
    - 回归：`node smoke_test.mjs` 13 条（改精炼/等级/星级、两份对象同步、changedWeapons、
      背包数不变、三清理按钮数量与效果、占位项不误删 uid 0）+ 真 HTTP 写盘验证
      （反例：不置 `changedWeapons` 时读回精炼必须**没变**）。

- **危局期数 = 另一条持久化路径**（`hadal.py`，工具栏 `#btnHadal`，接口 `GET /api/hadal/info` +
  `POST /api/hadal/set`）：走 rmctl `mod-hadal-entrance <入口名> <zone_id>`。
  - **和 USD_*.bin 完全无关**：改盘写 `USD_<uid>.bin`（角色下线那刻被内存档覆盖）；
    改期数只动 gamesv 内存里的 calendar + `CALENDAR.bin`（`app.zig:113` 优雅关闭才写）。
    所以角色退出**不会**覆盖期数——不是管理员权限，是两条独立路径。
  - **真正的坑**：`zzz_server.ps1 stop` 是 `Stop-Process -Force`，不走优雅关闭，
    所以只调 rmctl 的话**一重启就回默认**。`hadal.save_calendar()` 会顺手写 `CALENDAR.bin`
    （先备份 `.bak`），保证重启后仍生效。
  - `CALENDAR.bin` 格式：`u32 save_version` + `u32 entrance_zones[20]` = **84 字节**。
    `save_version` 和入口名/默认值全部从 `gamesv/src/logic/Calendar.zig` 正则解析，**不要硬编码**
    （3.3.4→3.4.1 上游把 id 整体平移过，硬编码必过期）。
  - 可选期数从 `ZoneInfoTemplateTb.zon` 按 `entrance_id` 分组现算，和 remielle
    `modHadalZoneSchedule` 的校验口径一致（只要求 zone 在该表有层）。
  - ★★★ **62061 能不能玩：改服务端没用，卡在客户端（2026-11-13 两次实测，用户进游戏验证）**
    - **背景**：CNBeta 的 `ZoneInfoTemplateTb.zon` 里新式舆只有 **3 个槽**
      （`hadal_zone_scheduled_1/2/3` = entrance 1/13/14），每次资源更新**整块换成下一期**，
      历史不累积。逐版本：`3.1.12=620541/551/561` → `3.2.12=6205 71/81/91` →
      `3.3.12=6206 01/11/21` → `3.4.1+=6206 31/41/51`。
      **编号规则：CNBeta zone_id = 官服期数 × 10 + 1**，所以**官服 62061 = CNBeta `620611`**
      （layer 是 `6206101..62061053`，和 `origin/prod` 的 `62061` 逐字节同构）。
      `Calendar.zig` 的 `save_version` 注释也写了：3.4.1「upstream shifted every hadal/boss
      entrance id (620601 -> 620631, ...)」——**整体平移，不是针对性删除**。
    - **危局为什么能选老期**：`boss_challenge` 是**累积**的（69001…690501 全在表里，
      每次只换带 `1` 后缀的当期槽）；新式舆只有 3 个槽、没有历史列表。别混为一谈。
    - **★★ 实测过了，别再重复」（这是本条最重要的部分）**：
      ① 从 `origin/prod` 抠官服 `62061` 的 8 行补进本机表（entrance_id=1）→ `zig build`
      （资源表是**编译期 `@embedFile`**，不重编不生效）→ 重启 → rmctl 指过去。
      服务端日志 `-> zone 62061 (8 layers)`，**用户进游戏：一片空白**。
      ② 再从三个历史分支抠出 9 组真实期数（`620541/551/561/571/581/591/601/611/621`）
      补进表里、重编、重启，服务端全部接受，**用户再次确认：三个槽位都是空白**。
    - **根因**：**客户端有自己的一份 zone 表**，它拿 `zone_id` 去查才知道「每间是什么关卡、
      加载哪个场景」。客户端表里 3.4.3 只认 `62063x/64x/65x`，查不到就渲染空白。
      服务端补再多表也没用 —— `modHadalZoneSchedule` 只校验「zone 在服务端表里有层」，它管不到客户端。
    - 客户端那份表**不在明文**：扫 10321 个 `.blk`（55 GB）里 `ZoneInfoTemplateTb` /
      `HadalZoneQuestTemplateTb` 字符串 **0 命中**；`GameAssembly.dll`（573 MB，IL2CPP）也 0 命中。
      按层前缀搜 bundle 名：`6206301` 有 1 个，`6206101`/`6206401`/`6200101` 全 0 个。
      ⚠ **别再用「`.blk` 全文搜 layer_id」当资源存在性判据** —— `.blk` 是加密的 `mhy1` 容器
      （头 `mhy1` + 长度 + 16 字节杂凑），只能撞到明文索引里零星几个 bundle 名。
    - **要玩到 62061 只有两条路**：① 换 3.3.x 的客户端 + `0.1.x-3.3.12` 分支的服务端；
      ② 等上游更新客户端资源。**改服务端源码永远不够**，别再把这条当可行方案。
  - ★★ **式舆「7 间 / 5 间」的口径（2026-11-13 用户指出的）**：
    老式舆 = **7 间**（`62001`~`62037`、以及 `620011`/`620021` 两个变体，表里 `layer_index` 1..7）；
    新式舆 = **5 间**（2.0 改版：前 4 关 + 第 5 关下面再挂 3 个冲击子场）。
    → 新式舆在表里是 **8 行**（`6206301..6206304` + `6206305` + `62063051/52/53`），
      所以 `hadal.zones_by_entrance()` 现在同时给 **`layers`（行数）** 和 **`stages`（`layer_index` 去重 = 关数）**，
      前端下拉按 **`stages`** 说「5 关（表里 8 条）」，**不能**再把 8 行说成「8 层/8 关」。
    → `style` 字段（`old`/`new`）只对 `hadal_zone_scheduled_*` 三个入口标，判据用**关数**而不是 id 大小
      （`620011`/`620021` 数值上比 62038 大，但它们仍是 7 间）。
  - ★ **入口 1 的 111 个「选项」里 71 个是 `700001~700071` 无名占位**（各 1 条、`group_id=201`，
    和 `HadalZoneQuestTemplateTb` 的层对得上，是资源表自带的，不是我们的 bug）。
    前端用两个 `<optgroup>` 分开（「期数」/「其它 · 无名占位」），**不要**把它们删掉——
    服务端认它们，删了反而少选项；但也不能和真期数混在一个平铺列表里（111 项没法找）。
  - ★ `62001_LayerName1` / `62001_ImpactLayerName_1` 这类是内部占位名，`names` 里已过滤掉
    （否则下拉会变成「620631 · 62001_LayerName1 · 5 关」这种噪音）。
  - 服务端没跑（15810/udp 没 bind）时 rmctl 连不上，前端按钮要禁用，别让人以为改了。
  - **读取接口要放 `do_GET`**：写进 `do_POST` 会掉进静态文件处理返回 404（踩过）。
  - **拿不到的数据不要假装有**（2026-10-25 用户抓到的真错）：ctl 协议**没有任何读命令**，
    所以「服务端内存里现在生效的是哪个 zone」**从外部读不到**。第一版把默认值/磁盘记录
    当 `current` 返回，把用户实际在玩的 522 说成了 690502。
    → `/api/hadal/info` 只返回 `disk`/`fromDisk`/`default` + `canReadLive:false`；
      前端下拉**默认不预选**、第一项「— 不改（现在是什么不知道）—」，只提交明确选了的行。
      **永远不要把磁盘记录或默认值标成「当前值」。**
  - `fx()` 这类「按 zone_id 找名字」的查询必须**限定在本入口的 options 内**：
    `ZoneInfoTemplateTb.zon` 里同一个 zone_id 会出现在多个 entrance 块下
    （如 690421 有 3 条不同名字），全局查会串到别的入口、显示成"未知"。
  - **动 rmctl 前先想清楚会不会覆盖用户的内存状态**：`mod-hadal-entrance` 是写操作，
    连续调两次就会把用户手工设的值冲掉（我测试时把 690522 冲成过 690502）。
    测试用真实服务端时，改完必须把用户原来的值改回去。
    **写测试别直接调 `run_rmctl`**——它连的是真服务端，会立刻改内存。要测失败路径就把
    `RMCTL` 环境变量指到一个不存在的文件（`hadal_calendar_test.py` 就是这么干的）。
  - **rmctl 没成功时绝不写 CALENDAR.bin**（2026-11 修的真 bug）：曾经无条件写盘，于是
    rmctl 失败（没编译 / 服务端没跑）时磁盘照样被改，`CALENDAR.bin` 和 gamesv 内存脱钩；
    重启时那份假记录反过来盖内存，症状是「明明没改成功，重启后却变了」。
    现在 `/api/hadal/set` 只在 `rm["ok"]` 为真时才调 `save_calendar`。
  - **save_calendar 不许 mkdir 空树**：存档目录不存在就是路径不对，直接抛错。
    静默创建目录会让人以为写成功了，其实写到了别的地方。
  - ★★ **判 rmctl 成败只能看退出码，绝不能看输出里有没有 `ok:`**（2026-11-02 真事故：
    「危局切换以前能用，这次不行」，朋友截图只有 `boss_challenge_adversity_1: 失败`）。
    起因：`rmctl/src/main.zig` 末尾那行 `ok:` 输出是**本机未提交的工作区改动**，上游原版
    成功时**什么都不打印**。旧判据 `rc == 0 and "ok:" in out` 把「真的成功」判成失败，
    且 stdout/stderr 都是空 → 前端只剩「失败」。谁中招：所有用**上游原版源码**编 rmctl 的人。
    现在的规矩：
    - `server.run_rmctl()` 只 `ok = (rc == 0)`；失败时把剥掉 ANSI 的 stderr/stdout 放进
      `error`，前端不许再落到 `|| "失败"` 那种无信息兜底。
    - 前端判定「缺 rmctl.exe」必须用 `/没找到 rmctl|rmctlMissing|缺 rmctl/`，
      **不能**用 `/rmctl/i` —— 否则「rmctl 退出码 0，没有任何输出」会被误判成缺 rmctl，
      给出「去补 build.zig」这种完全错误的建议。
    - 回归：`hadal_calendar_test.py` 用 `.bat` 造假 rmctl 覆盖两种情况（静默成功 → 必须
      `ok=True`；rc=1 有 stderr → 必须 `ok=False` 且把原文带出来）。
      ★ 假 rmctl 要用 `.bat`，用 `.py` 会 `WinError 193`（`rmctl_ready()` 只查 `is_file()`，
      但 Windows 不认无扩展名脚本）。
  - 回归：`node smoke_test.mjs` 有 36 条危局/式舆断言（分组、不预选、空选项、磁盘记录标注、
    canReadLive 提示、只提交选中项、禁用态、日志、失败必带退出码/命令/排查步骤、
    **老式舆显示 7 关 / 新式舆显示「5 关（表里 8 条）」**）；
    `python hadal_calendar_test.py` 有 28 条（沙箱写盘、84 字节格式、报错不造目录、
    rmctl 失败不写盘、静默成功判成功、真失败带原始报错、修好后照常写、
    **stages 与 layers 分离 / old-new 按关数判 / 占位层名已过滤**）。

- **空路径不能直接塞进 `Path()`（2026-11 修的坑，症状是 WinError 5）**：
  `Path("") == Path(".")`，而 `.exists()` 对目录返回 **True**。所以「没探测到 rmctl」会退化成
  「把当前目录当 exe 去执行」：
  ```
  PermissionError: [WinError 5] 拒绝访问
  ```
  看着像"固定路径写错了"，其实探测失败被 `Path()` 静默吞掉了。规则：
  - 判空看**原始字符串**（`RMCTL_RAW`），不要 `if RMCTL:` / `if RMCTL.exists()`
  - 判断可执行用 `RMCTL.is_file()`，它骗不过 `Path(".")`
  - `server.py` 现在是 `rmctl_ready()` / `save_dir_ready()`，并且 `/api/health` 会吐
    `rmctlPath` / `remiellePath` / `pathSource`，排障先看这三个字段
  - `LOG_DIR = Path(... or SERVER_ERR.parent if SERVER_ERR else ...)` 那种三目也被 `Path(".")` 骗，
    已改成看 `SERVER_ERR_RAW`
- **一键开局（`launch.py` / `play.bat` / `start.bat`）**：
  `start.bat` 现在是「`launch.py --yes`（探测 zig → `zig build` → 起 serve-all → 提权开客户端）→
  再起 `server.py`（配盘工具）」。`play.bat` 是同一套流程的直连入口；
  `play.bat --check` 只探测不动任何东西（排障第一条命令）。
  - 每一步**先探测再动手**，全路径不写死：remielle 走 `locate.resolve_paths`，
    zig 走 `ZIG 环境变量 → PATH → <remielle>\.direnv\zig-*\zig.exe`，
    客户端走 `<游戏根>\remielle.exe`（thaumiel loader）。
  - **客户端必须开 `remielle.exe`，不是 `ZenlessZoneZeroBeta.exe`**：前者是 thaumiel 的
    loader，注入 DLL 后拉起本体；直接开本体是不带模组的原版，连不上私服。
  - `remielle.exe` 的 manifest 是 `requireAdministrator`，所以必须走 ShellExecute
    （`Start-Process -Verb RunAs` / `os.startfile`），直接 `CreateProcess` 会报 error 740。
  - `zig build serve-all` 是 **run step**（`build.zig` 里 serve-all.exe 没 `installArtifact`），
    所以不能指望 `zig-out\bin\serve-all.exe` 存在，起服务端只能 `zig build serve-all`。
  - 服务端由 `server_console.py` 起在**独立可见窗口**（`CREATE_NEW_CONSOLE`）里，
    窗口 + 日志双写；脚本退出窗口还在，关窗口/`zzz_server.ps1 stop` 都能停。
    跳过整段：`set DISC_TOOL_NO_LAUNCH=1` 再双击 `start.bat`。
  - `launch.py --check` 的输出就是排障报告（remielle/游戏根/zig/客户端/服务端/rmctl 六行）。
  - **起服务端用 `python.exe` 起 `server_console.py`**（不是 pythonw）：pythonw 没控制台子系统，
    `CREATE_NEW_CONSOLE` 也开不出窗口，用户会「找不到窗口、关都关不掉」。
    起完把 pid 写进 `.server_pid` 备查。
- **写盘前的存档时间戳闸门**：`load_gear`/`write_bin` 都返回 `mtime`，配只读接口
  `GET /api/save/meta?uid=`（只 stat，不解析 bin）。前端 `G.diskMtime` 是基线（applyGear 记、
  写盘成功更新、随本地草稿一起存），`diskChangedElsewhere()` 发现磁盘被别处改过（另一个标签页 /
  手动恢复备份 / 别的工具）就：自动保存**拦下**并提示「读本机存档同步 or 部署到本机确认覆盖」，
  手动部署先弹确认。没基线不拦。这是为了治「两个标签页互相覆盖」——2026-10-02 真把修好的存档覆盖过。
- 体检工具：`python check_save.py [bin] [--backups]` —— 只读打印撞号 / 盘位与 itemId 不符，
  并扫 `backups/` 指出最近一份干净快照。发给朋友时让他先跑这个。
- **发便携包给没装 Python 的人**：`python pack_portable.py` → `disc_tool_portable_<版本>.zip`
  （46 MB / 解压 55 MB，含官方 Python **embeddable** 3.10.11）。要点：
  - 后端只用标准库，所以 embeddable 包够用，**不要**为了打包去引入需要 pip 的依赖。
  - `runtime\python310._pth` 必须含 `..` 一行——embeddable 默认只认自己那层目录，
    少了它 `import gear_io` 直接 ModuleNotFoundError（真踩过）。
  - `start.bat` 的查找顺序是「内置 runtime → PATH python → python3 → py -3 → 常见目录」，
    内置的放第一位；每条都先用 `-c ""` 验证（排除 WindowsApps 占位别名）。
  - 打包排除 `node_modules`（jsdom 只有冒烟测试用）和 `__pycache__`。
  - 实测内存：起服务 + 打开页面 ≈ **29 MB 工作集 / 33 MB 峰值 / 15 MB 私有**，
    「重生成资源表」是最重的一次（峰值 34 MB）。给朋友报「40 MB 够、512 MB 的机器都能跑」。

## 开发约定

- 跑测试：先在仓库里 `npm i jsdom`，再 `node smoke_test.mjs`（ESM 不吃 `NODE_PATH`）；
  写盘相关改动再加 `python bin_roundtrip_test.py`。
- **沙箱全链路验证（不碰玩家存档的推荐手法）**：
  ```powershell
  $env:SAVE_DIR="C:\...\Temp\disc_sandbox"; $env:DISC_TOOL_PORT="8799"; python server.py
  ```
  `locate.resolve_paths` 认 `SAVE_DIR` 环境变量，所以服务会读写沙箱里那份 `USD_666.bin`；
  配一个 jsdom 脚本（fetch 转发到 8799）就能把「真实 UI 流程 → payload → 服务端写盘 → 读回」整条跑通，
  最后 `verify_bin` + 与干净基准逐盘位比对（应为 0 漂移）。注意：服务启动会把**实际端口写回 config.json**，
  验证完记得把 port 改回 8765。
- 改 `index.html` 后跑冒烟测试，全部须绿、运行期错误为空。
- ★ **跑全量回归前先确认没有 `pythonw.exe server.py` 在跑**（用户自己的实例会占 8815）。
  2026-11-29 真踩到：`server_new_test.py` 写死 8815 → 测试起的 server 绑不上 → 连到了用户那个
  legacy 实例 → 整片 FAIL，看着像「新端支持坏了」。已改成 `PORT = _free_port()`，
  但其它脚本要沿用这个做法，别写死端口。
- **改了 `gear_io.py` / `server.py` 要重启 `python server.py` 才生效**（`server.py` 在请求里
  `from gear_io import …`，模块已进 `sys.modules` 就不会重读）。`index.html` 是静态文件，刷新页面即可。
- **批量按行号替换 `setDirty` 会踩坑**：曾经把 `xxx.onchange = …` 这类 one-liner 整行冲掉。
  行号批量替换前先确认该行是独立语句。
- 改 bin 编码 / 后端协议属于高危操作，先备份 `default_save.bin`。
- ★★★ **旧端 protobuf → 新端 v15 有转换器了**（2026-12-06，用户推翻了「转不了」的旧结论）。
  用户原话：「你把旧格式改成新格式啊。转不了的就丢了，难道新端玩不了装备命座武器自定义吗」。
  以前 `/api/bin/upload` 收到旧档直接 400，是把「有些字段新端没有」说成了「整份档转不了」。
  - 实现在 **`migrate_legacy.py`**：`convert(raw, uid)` → `(storage_data, report)`。
  - **能搬**：角色 id/等级/阶/**命座（旧端 `talents` field 5 = 新端 `bits.mindscape`）**/收藏/
    装扮/形态/潜能激发开关/展示音擎；音擎与驱动盘的 uid·id·refine·词条（key+base+add 同构）。
  - **只能丢**（新端存储里根本没这些字段）：`skills[7]`、`buddy`、`hall/mctime/team/accessory`、
    盘与音擎的 level/star。`report` 里**逐项报出来**，别假装都转了。
  - ★★ **uid 必须重编号**：旧端 uid 是 **0 起**的背包序号，角色身上存的是**协议 uid = 背包 uid + 基址**
    （音擎 `+0x010000` / 盘 `+0x020000`）。**0 既表示「uid=0 的那件」也表示「这个盘位没穿东西」**，
    判空必须看原始值是否为 0，不能用 `v or default`（踩过：43 个角色的盘位全指到最后一件）。
  - ★ 旧端 repeated 段外面**还套一层 wrapper**：`parse_message(msg[2][0][1]).get(1, [])`，
    直接遍历 `msg[2]` 会得到 0 个角色（`migrate_legacy._entries()` 已收口）。
  - 验证口径：**必须过真 `cecilia.exe print-player`**（`migrate_legacy_test` 25 条 + 变异测试）。
- ★★ **种子档 `default_save.bin` 是「旧端 protobuf」，新端工具不会自动载入它**（2026-12-06）。
  换档步骤：① 覆盖文件；② **`attrib -R` 去掉只读**（用户给的文件常带 `ReadOnly`，
  `copy2` 会把它带进沙箱 → 写盘报 `PermissionError`，看着像存档坏了）；
  ③ 同步 `version.json` 的 `core["default_save.bin"]`（打包时 `pack_update.py` 会重算，
  但本地 `verify_core` 要自洽）；④ 跑一遍全套（有两条测试会读种子档内容）。
  ★ 测试**不许**把种子档的具体内容当断言前提（换档就假红）—— 该自己造样本；
  元素盘那条尤其：玩家可以给电系角色戴以太伤盘，那是配装不是损坏。

## 已知坑

- wiki CDN 按 IP 限流很凶（返回 `567`），额度是**全局**的。脚本已改成多轮扫描 + 冷却，
  **不要**改回「同一个文件死磕重试」，那只会烧额度。
- **别让两个 fetch 进程同时跑**——两个进程一起撞 567 额度就永远恢复不了，
  表现是「一直在抓但数量不涨」。开新任务前先确认：
  `Get-CimInstance Win32_Process -Filter "Name='python.exe'"` 看命令行。
- `api.php` 被限流，抓图一律走 `Special:FilePath/<文件名>`。
- 抓不完没关系：脚本幂等、可反复续传（已下好的自动跳过）。
- **`.bat` / `.cmd` 必须 CRLF 换行，且不能有 BOM。** `start.bat` 被 LF 重写过一次，症状极具误导性：
  cmd 解析「双与号」那一行直接报 `was unexpected at this time.` → `PY` 没被赋值 → 掉进 `py` 分支
  → py launcher 报 `No Installed Pythons Found!` → 用户看到的是「我是不是没有 python？双击打不开」。
  写文件工具默认落 LF，**写完必须转 CRLF 并验字节**（`CRLF>0 且 LF-only==0`）：
  ```powershell
  $t = [IO.File]::ReadAllText($p); $t = ($t -replace "`r`n","`n") -replace "`n","`r`n"
  [IO.File]::WriteAllText($p, $t, [Text.UTF8Encoding]::new($false))   # $false = 不要 BOM
  ```
  脚本内也刻意只用**单行 `if`**（不用 `if (...)` 多行块、不用 `&&` 串联）——就算以后又被工具写成 LF 也不至于解析崩。

- **`.bat` 在 `chcp` 之前绝对不能有非 ASCII 字节（2026-11 用户报「开始几行乱码」的真因）**：
  症状是双击启动时冒出几条
  ```
  '装' is not recognized as an internal or external command
  '何路径。' is not recognized as an internal or external command
  ```
  **根因**：cmd 读 `.bat` 用的是**系统 ANSI 代码页**（简中 Windows = 936/GBK），`chcp 65001`
  只对**它之后**的解析生效。UTF-8 中文是 3 字节，GBK 按 2 字节一对读时会错位，
  有些字节对把行尾的 `0x0A`(LF) 当成汉字第二字节**吞掉** → 下一行的 `rem` 被粘到本行末尾
  → 该行变成 `rem ...中文... rem xxx`，cmd 就把中文当命令执行了。
  **规则（别再犯）**：
  - `@echo off` + `chcp 65001` 放最前面，这两行之前**一个非 ASCII 字节都不能有**
  - **注释一律写英文**（`rem` 行也一样，因为 chcp 之前读到的就是它们）
  - 中文只放在 `echo` 行里（那时已在 chcp 之后，安全）
  - 验收：chcp 之前的字节必须全 `< 128`
    ```powershell
    $b=[IO.File]::ReadAllBytes($p); $a=[Text.Encoding]::ASCII.GetString($b)
    $pre=$b[0..($a.IndexOf('chcp 65001')-1)]; ($pre | ? { $_ -gt 127 }).Count   # 必须 0
    ```
  - `start.bat` / `play.bat` 现在就是这个结构（英文注释，中文只在 echo），**别"好心"把注释翻回中文**。

- ★ **Python 侧的 `print()` 撞 GBK 会直接把整个进程打死（2026-11-14 真事故，务必记住）**：
  症状是**用户双击桌面图标完全没反应**（服务端根本没起来、网页打不开），开发者机器上却正常。
  **根因**：`server.py` 的 `main()` 里 `print(f"[!] {RMCTL_HINT}")` 在 `serve_forever()` 之前，
  而 `RMCTL_HINT` 带 emoji `📁`(U+1F4C1)；简中 Windows 控制台/管道是 **cp936(GBK)** →
  `UnicodeEncodeError` → 异常发生在 bind 之前 → 进程退出。`app.py` 用
  `pythonw + DEVNULL` 起后端，连 traceback 都看不见。**只在「缺 rmctl.exe」的机器上触发**
  —— 恰好是最需要帮助的那批人。
  规则：
  - `print()` 出去的文字**只放 GBK 能编的东西**（中文可以，emoji / 部分符号不行）；
    UI 的 `log()` / `innerHTML` 随便放 emoji，那里不走控制台。
  - 但**根本防护是**：`server.py` / `launch.py` 启动时立刻
    ```python
    for _s in (sys.stdout, sys.stderr):
        try: _s.reconfigure(errors="replace")
        except Exception: pass
    ```
    加了之后任何 emoji 只显示成 `?`，不会再打死进程。
  - 回归：`paths_test.py` 有 4 条用 `PYTHONIOENCODING=cp936` + `DEVNULL` 起「没有 rmctl」的服务。
    ⚠ 断言里**必须显式**把子进程的 `PYTHONIOENCODING` 钉成 `cp936` ——
    继承到 `utf-8` 的话永远不会崩，断言变成永远绿（白测，已踩）。

- **桌面应用形态（`app.py` + `create_shortcut.py`，2026-11）**：把网页变成「像应用一样」的窗口。
  - 做法：Edge/Chrome **app 模式** `msedge.exe --app=<url>` + **`pythonw.exe`**（无黑框）
    + **独立 `--user-data-dir`** + 单实例锁。**不要**引入 Electron/PyInstaller：几十上百 MB、
    容易被杀软误报，而 `.lnk → pythonw app.py` 已是原生应用体验、改代码立刻生效。
  - **`server.py` 的 `webbrowser.open` 必须能被关掉**：`app.py` 用 `DISC_TOOL_NO_BROWSER=1`
    起它，否则会「应用窗口 + 普通浏览器标签页」各弹一个，看着像开了两个程序（2026-11 用户问到）。
  - **`app.py` 默认只管配盘工具**；`--game` 才拉游戏栈。分两种情况（2026-10-30 修）：
    ① 服务端没跑 → `launch.py`（**服务端 + 客户端都起**，别再传 `--no-client`，那样客户端不会开）
    ② 服务端已在跑 → 只 `launch.py --no-server --no-build` 补开客户端，**不重启服务端**
       （重启会冲掉内存里的存档态和危局期数）。桌面快捷方式默认带 `--game`。
  - 快捷方式要点：TargetPath=`pythonw.exe`、Arguments=含 `--game` 的 app.py 调用、
    WorkingDirectory=工具目录、IconLocation=`assets/app.ico,0`、
    WindowStyle=7（没 pythonw 时兜底压黑框）。
  - 桌面路径**别写死** `%USERPROFILE%\Desktop`：OneDrive 重定向/中文系统会不一样，
    用 `SHGetFolderPathW(CSIDL_DESKTOPDIRECTORY)`，退路是注册表 `User Shell Folders\Desktop`。
  - 图标 `assets/app.ico` 由 `assets/app.png`（驱动盘 31000 裁的 256 方图）生成，改主题时一起换。
  - `create_shortcut.py --remove` 可卸载快捷方式；`--no-game` 建"只开工具"的版本。

- **战斗结算报告（伤害占比）不能弄丢**：remielle 的 gamesv 在每场战斗结束往 stderr 打

  ```
  === Battle Result ===
  Agent  1601: [ DMG  97.26% | Daze  40.43% | Anomaly  52.68% | Heal 0.00% | Shield 0.00% ]
  ```

  （源码 `gamesv/src/messaging/handlers/quest.zig` 的 `endBattle`）
  - 这条**只在服务端控制台/日志里**，客户端结算界面不显示。用户很看重（2026-11 明确说「丢失了」）。
  - **别把服务端起在隐藏窗口 + 输出全丢**：那样这份报告没人看得见。现在走
    `server_console.py`（窗口 + 日志**双写**，等价 tee）：窗口里实时看，同时落盘供 UI 解析。
    `launch.py` 用 `CREATE_NEW_CONSOLE` 起它。
  - **日志可能在两个目录**：老流程（`zzz_server.ps1`）写 `<zzz_upgrade>\server_2*.err`；
    新流程（`launch.py` / `server_console.py`）写 `<游戏根>\server_<时间戳>.err`。
    `server.py` 的 `_all_logs()` 扫 `LOG_DIRS`（两处）+ 配置那份，按 mtime 旧→新。
    **只认一个目录就会「看不到战绩」**（2026-11 真踩到：日志在 `F:\3.2\`，`LOG_DIR` 却指
    `F:\zzz_upgrade\`，面板读到 0 场）。
  - 两个解析器分工：
    - `battle_sessions()` ← **UI 用这个**。只读最新那份日志（本次会话），按 header 切块，
      输出 `games[]` + `agents[]` 均值。**不落盘**。
    - `battle_reports()` ← 兼容旧接口 `/api/battle/last`，跨所有日志取最近几场。
  - 前端工具栏「战斗战绩」按钮（`#btnBattle` / `openBattleModal`），每局一张卡片、
    按 DMG 降序 + 条形图、附本次会话角色均值表、带刷新按钮。
    空态要给出"打一场就有"的可操作提示，别空白。
  - avatar_id → 名字用 `data.json` 的 `agents[].name`，查不到就显示 id。
  - 回归：`node smoke_test.mjs` 有 10 条断言（按钮、弹窗、数值、角色名、失衡/异常列、
    降序、多局分卡、均值表、关闭、空态）。
- **战绩卡（`analytics/`，2026-10-30）**：拖入一场战斗的文件 → 本地出 PNG，含表头 + C 图（角色伤害占比）
  + D 图（伤害来源 Top N）+ 可选 E 图（失衡窗口集中度）。**不联网、不上传、不依赖站点**。
  - **解析核心从 `zzz.analytics.moe` 的 bundle 原样抽出**（站点全部内联在 `js/bundle.<hash>.js`）。
    `analytics/combatlog_core.js` 是**自动生成**的：`node analytics/extract_core.mjs`
    （bundle 放 `_cache/analytics/bundle.*.js`）；`--check` 比 SHA1、`--verify` 要求每条声明是 bundle 连续子串。
  - **函数体一个字符都不能改**（改了就跟站点口径不一致）；**不要 require 整份 bundle.js**
    （依赖 `WENGINE_NAME_ALIASES` 等 `RUN_RULES` 全局，会炸）。原理见 `docs/devlog/2026-10-30.md`。
  - **C 图一律从 `model.rows` 自算**（直伤 + 异常），**绝不读 `actors[].anomaly_pct`** ——
    那个字段和 rows 口径对不上。
  - **队伍从哪来**（`combat-log.json` 没有「谁是玩家」字段）：
    ① `.pb` 的 `getFightResult(pb)[6][7]` 有权威队伍顺序（+ `[14]` 邦布、`[27]` 评分）；
    ② **但必须先校验 pb 里三个人都在这份日志里当过 attacker**，否则就是拖错了文件夹
       （实测拖错文件夹时总伤 7400 万 → 215 万，且「对账仍然通过」因为口径自洽但队伍错了）；
    ③ 没有/校验不过 → `inferTeam()`：target 远多于 attacker 的是敌人，名字在邦布表里的是邦布，
       剩下按伤害降序就是我方。
  - 名字坑：日志里写 `Soldier 0 - Anby`，站点 `AGENT_NAME_ALIASES` 会规范化成 `SS - Anby`。
    邦布/队友识别都要先过 `canonicalizeAgentName()`。`analytics/agent_names.js` 是
    英文名 ↔ id ↔ 中文名的映射（**自动生成**，`node analytics/gen_agent_names.mjs`；
    数据源 `_cache/analytics/agents_registry.json` + `data.json` + `index.html` 的 `AGENT_CN`）。
  - 站点公布的 `total_damage` 只截到约 179.5s，本地按整场算，**正常会有 <1% 差异**；
    实测 5 份日志完全一致（diff 0）。
  - 回归：
    - `node smoke_test.mjs` 有 23 条战绩卡断言（脚本加载、中文名映射、表格日志解析、
      C/D 口径、measure 无 NaN、弹窗结构）
    - `node analytics/test_battlecard.mjs --port 8799` = **真 Edge + 真 HTTP 全链路** 17 条
      （含 canvas 非空白、PNG 导出）。jsdom 没有 canvas，所以这一层必须用真浏览器。
    - 命令行出图：`node analytics/make_card.mjs --log combat-log.json [--pb endbattle.pb] [--out x.png]`，
      对账不过会非 0 退出。
  - 打包：`pack_update.py` 的 `INCLUDE_DIRS` 和 `pack_portable.py` 的 `RUNTIME_DIRS` 都已加 `analytics`。
  - UI：工具栏 `#btnBattleCard`（「战绩卡」）+ 原「战斗战绩」弹窗里的「战绩卡…」跳转。

- **战绩卡二期（自动出卡 / 中文 / 按天存档，2026-10-30 深夜）**：
  - **不用拖文件**：弹窗默认在「本次会话」页，直接列 `/api/battle/sessions` 的局；
    没有日志时点「扫描本机 endbattle 文件」（`/api/battle/pbscan`）也能出卡。
  - **两种数据源，能力不同**（别搞混）：
    - `combat-log.json` = 第三方 damage-logger mod 的产物，**私服没有**。完整版，含 E 图时间轴。
    - `endbattle_*.pb` = 游戏本体结算请求，**每场都有**。`analytics/pb_card.js` 出降级版：
      C 图 + D 图，**没有逐条命中时间所以没有 E 图**。
      pb 里 `[6][7]` 角色（`[1]`=id `[7]`=总伤 `[14]`=技能 `[29]`=异常）、`[6][14]` 邦布、`[27]` 评分。
      **每人 Σ技能+Σ异常 == [7] 总伤（实测差额 0）** —— 这是 pb 出卡可信的依据，
      回归里 `test_card_logic.mjs` 守着这条。
  - **中文**：`analytics/zh_terms.js`（自动生成，`node analytics/gen_zh_terms.mjs`；
    数据源 `_cache/analytics/` 下的 `terms.zh-Hans.json` + `sub_skills.json`）。
    ⚠ **action_id 以 `sub_skills` 为准，不要用 `terms.skills`**（后者与游戏 action_id 错位；
    用 combat-log 真实配对做裁判：sub 对 36/46，skills 对 3/24）。分类按**中文名前缀**推，
    保证名字与分类不打架。查不到的（邦布招式、陪练假人）**保留英文，不编造**。
  - **按天存档**（`battle_store.py`）：`<Documents>/盘子工坊战绩/<YYYY-MM-DD>/<时间戳>_<tag>/`
    里放 `meta.json` + `combat-log.json`（可选）+ `card.png`。
    **不建数据库**（用户否过 battle_history.json 那种「贵重」方案）——删目录就是删记录。
    默认保留 30 天（`config.json` 的 `battle_card_keep_days`，0 = 永不清理）。
    **放文档目录不放仓库**：战绩是个人数据，仓库目录可能被打包分享。
  - 接口：`/api/battle/cards/{days,runs,run,png,save,delete}` + `/api/battle/pbscan` + `/api/battle/file`。
    `file` 接口**有路径白名单**（只能读扫描目录里的 .pb/.json），回归里守着 403。
  - **PNG 由浏览器传回 base64**（`/api/battle/cards/save`）：画图逻辑只保留 JS 一份，
    Python 侧不复制画图代码。图 ~600KB → base64 ~800KB，本地回环够用。
  - 回归：
    - `node analytics/test_card_logic.mjs` = 27 条纯 Node（中文词条 / pb 模型 / C 图拆分 / 完整日志对账）
    - `node analytics/test_battlecard.mjs --port 8799` = 42 条真浏览器（原 17 条 + 存档/删除/中文/扫描/防遍历）
  - 打包：`battle_store.py` 已进 `pack_update.INCLUDE_FILES` 和 `pack_portable.RUNTIME_FILES`；
    `analytics/` 已在两个 INCLUDE_DIRS 里（约 400KB，其中 zh_terms.js 214KB）。

- **`python3` 不是 python**：`…\WindowsApps\python3.exe` 是商店占位别名（exit 9009、零输出）；
  `py -3` 也报 `No Installed Pythons Found!`（3.10 装在 `F:\code\Python\Python310`，没注册 `HKLM\SOFTWARE\Python\PythonCore`，所以 py launcher 看不见它）。
  一律用 `python`。`start.bat` 现在用 `python -c ""` **验证解释器真能跑**再采用，会自动跳过占位别名；
  需要强制指定时 `set DISC_TOOL_PY=D:\path\to\python.exe` 再双击（不写死路径，见「路径要可移植」）。
- 本仓库文本一律 **UTF-8 无 BOM**；控制台是 936(GBK)，`start.bat` 靠开头 `chcp 65001` 才能正常显示中文，
  少了它双击会看到一串乱码（不是文件坏了）。同理 PowerShell 5.1 的 `Get-Content` 默认按 ANSI 读，
  看 UTF-8 日志/文档要用 `[IO.File]::ReadAllText($p, [Text.UTF8Encoding]::new($false))`，别被乱码骗了。

## ★ 远程更新体系（2026-10-30 上线，新 agent 必读）

工具已接 GitHub Release 自动更新，**不要再手动发 46MB zip**。

- 仓库 `kaua5678/disc_tool`，`config.json` 里 `"update_repo": "kaua5678/disc_tool"`
- 发版三步：
  ```bat
  set GH_TOKEN=xxx
  python pack_update.py --notes "改了什么"      :: 增量包，10~50KB
  python gh_upload.py --repo kaua5678/disc_tool --tag v<版本> --assets version.json _release/update_<版本>.zip
  ```
- 客户端 `updater.py` 启动 3 秒后静默查 `releases/latest/download/version.json`，
  有新版标题栏亮 `↑ 新版本 x.y.z`，点了才更新（**不自动装**，避免冲掉用户未保存的编辑）。
- 更新**只动代码**：白名单后缀 + `NEVER_OVERWRITE`（config.json/battle_history.json）
  + `USD_*.bin` 永不覆盖 + `runtime\` 永不碰。失败自动回滚到 `.old_version\`。
- **上传必须用 curl**：`urllib` 传 >10MB 会被 GitHub 中途断连（重试 3 次全失败，curl 一次过）。
  `gh_upload.py` 已是 curl 优先，别改回去。
- ★★ **增量包必须「累积到能独立装」——核心文件每次全发（2026-11-02 真事故）**：
  以前只打「相对上一版改过的文件」，而 `updater.py` 只下**最新那一个** zip、不链式补装 →
  跨版本直跳会拿到「新 index.html + 旧 remielle_patch.py」：**界面功能和实际行为对不上**，
  用户报的 bug 跟源码完全对不上、根本没法复现。这个坑极难查，务必记住。
  - 规则：`pack_update.plan_changes()` 里 `CORE_EXCLUDE_PREFIXES`（`assets/discs/`、`docs/`）
    之外的文件**每次都整包重发**。实测 47 个文件 / 542 KB，比 46 MB 完整包仍是零头。
  - `version.json` 带 `core`（相对路径 → sha256）；`updater.verify_core()` 装完逐文件核对，
    不一致就把「哪几个文件还是旧的」报给更新弹窗。**没有 core 清单时要兼容**（不乱报）。
  - 回归：`python update_chain_test.py`（**22 条**：零改动时增量包仍含全部核心、
    从零装完自检零缺失、能抓到「新界面+旧 remielle_patch.py」、包 <5MB、
    白名单放行 .js/.mjs、core 清单不含 version.json）。
  - 排查口径：用户报的现象和代码对不上时，**先看那台机器的实际版本组合**
    （`/api/update/apply` 的 `staleCore`、或 `updater.py --check`），别假设是最新代码。
  - ★ 三个「自检绿但其实没修好」的坑（2026-11-02 发版演练抓到的，别再犯）：
    ① **`updater.ALLOW_SUFFIX` 必须放行 `.js` / `.mjs`** —— `analytics/` 下全是 .js 战绩卡脚本，
       漏了它们每次更新只打一行「跳过非白名单文件」，用户永远拿不到修复。新增运行时脚本记得同步白名单。
    ② **走 `api.github.com` 时 meta 里没有 `sha256` / `core`** —— `_ensure_sha()` 两个都要补；
       只补 sha256 的话 `verify_core(meta)` 拿到空清单返回 []，**看起来"自检通过"其实没查**。
    ③ **`version.json` 不能进 core 清单**（客户端会重写它，每次都假报「还是旧的」）。
  - ★★ **`github.com` 直连会 SSL 握手超时 → 必须回退 `api.github.com` 资产接口（2026-11-04）**：
    这台机器实测 `github.com/.../releases/download/...` **稳定超时 34s**（连试 3 次全失败），
    而 `api.github.com/repos/<repo>/releases/assets/<id>` + `Accept: application/octet-stream`
    两个文件都能下（zip 11s / version.json 10s）。旧代码只试直连 →
    `_ensure_sha()` 失败后**静默跳过 sha256 校验 + 装完自检**，而 `verify_core()` 对空 core
    清单按设计返回 `[]` → 打出「自检通过」（**假绿**，用户以为核对过）。
    现在：`_meta_from_api()` 记下 `_assetApiUrl` / `_versionJsonApiUrl`；新增 `_get_asset()`；
    `_ensure_sha()` 的候选是 `[(url, via_api)]` 列表、直连失败自动走 API；`_download()` 带
    `fallback` 参数。**判断走哪条下载别用「URL 里有没有 `/releases/assets/`」**（回归测试当场
    抓到这么写会失灵），要显式带 `via_api` 标志。
    没有 core 清单时必须打「跳过装完自检」，**绝不允许落到「自检通过」**。
    回归：`update_chain_test.py`（27 条，含「直连全挂仍补到 sha256/core」「两条都不通要明说」）。
  - 发版前的**必做演练**（这三条 bug 全是演练抓到的，不是读代码看出来的）：
    从上一版 setup 包解出一份干净安装 → 改 version.json 回旧版 →
    `updater.check_update()` → `apply_update()` → `verify_core()` 必须 [] →
    抽查 `remielle_patch.py` / `index.html` 里**这版新加的字符串**确实在。
    GitHub 网页通道不通时，用 `python -m http.server` 喂 `version.json` + zip 也能跑。
    ★ 但**本地假 Release 只能证明包本身没问题**：通道问题（下面的 SSL 超时）发现不了，
      所以还要**真从公网装一遍**，并把 `github.com` 打桩成必失败验一次回退。


- 打包三个关键顺序（踩过）：① 先定版本号 ② 写 version.json ③ collect/算增量/打包。
  反过来会导致「包里带上一版 version.json」，用户更新完版本号还是旧的。
- 增量**故意不含** `assets/avatars`（25MB）；`_old_avatars_wiki` / `_old_avatars_wrongsize`
  是废弃备份（13MB），**任何包都不带**。新增大量图片才用 `pack_update.py --full --with-assets`。

## ★ 桌面应用（app.py）与"关不掉的服务器"（2026-10-30）

- 桌面快捷方式 = `pythonw app.py --game`，Edge `--app` 独立窗口（无地址栏/无标签页）。
  `.lnk` 存绝对路径，**不能跨机器发**；便携包靠 `create_icon.bat` / start.bat 首次运行自动建。
- **起服务端/客户端必须用 `python.exe`，不能用 `pythonw.exe`**：pythonw 没有控制台子系统，
  `CREATE_NEW_CONSOLE` 也开不出窗口 → 用户遇到「服务端在跑但找不到窗口，关都关不掉」。
  只有 app.py 自己用 pythonw（为了无黑框）。
- `server_console.py` = 服务端可见窗口 + 日志双写（tee）。战斗结算（伤害占比）在窗口里实时打印，
  同时落盘供 `/api/battle/sessions` 解析。
- 关工具时如果服务端还在跑，app.py 会打印提示告诉用户怎么关（不自动杀，因为可能还在玩游戏）。
- **不要**把 `webbrowser.open` 留着：`app.py` 用 `DISC_TOOL_NO_BROWSER=1` 禁掉，
  否则会「应用窗口 + 浏览器标签页」各弹一个。

## ★ 启动加载顺序（2026-10-30 改，别改回去）

```
① 先读磁盘 USD_<uid>.bin（游戏里的现状）   ← 用户要求「默认就该用游戏里的档」
② 读不到才 restoreWork()（浏览器 localStorage 草稿）
③ 再没有才 loadDefaultSeed()（内置种子）
```
以前是 ②→③，会拿旧草稿盖掉游戏最新进度，改完部署就把进度冲没。

## ★ 套装名以 suitId 为准（2026-10-30）

存档里的 `suitName` 是"当时的名字"（早期对无官方名的新套装写过「套装 34300」）。
`applyGear()` 的 `normalizeSuit()` **按 `suitId` 查 data.json 覆盖**：suitId 稳定、名字不稳定，
所以永远按 id 查表。角色盘 + 背包盘都过它，只改显示层，不写回存档
（`encode_disc` 只读 main/subs/itemId/star/level）。同套路的 `normalizeStat()` 见上文副词条条目。

## ★ 邦布编辑（2026-10-30）

- `gear_io.parse_buddies()` / `build_buddies_body()`，前端编辑器有「邦布」区（`#eBuddySel`）。
- 结构：field1=id, 2=level, 3=exp, 4=rank, 5=**star(1-5)**, 6=favorite,
  7=**重复的 4 个技能等级**（`[8,5,8,8]`，passive 上限 5、其余 8）。
- **field 7 是 repeated，不能用 `{k:v}` 压成一个**，否则整段小 344 字节（真踩过）。
- ★ **不能写模板里没有的 id**：`Buddy.Id` 是编译期 `.exhaustive` 枚举，
  `EnumMap.put(@enumFromInt(item.id))` 对越界值会 panic，**服务端读档直接崩**。
  必须等 `BuddyBaseTemplateTb.zon` 更新。**UI 故意不给"手输新邦布 id"**。
  （2026-10-31：`54024 梦游布` **已经进模板了**（3.4.2），所以现在可以正常写；
   当年写这条时它还在测试服阶段、模板里没有 —— 判断依据永远是**当前**模板文件，别照抄旧结论。）

## ★ 图片抓取（2026-10-30 补充）

- `fetch_nanoka_assets.py`：nanoka 数据前缀从首页 HTML 正则抠（不要硬编码版本号）；
  真实图片路径 `https://static.nanoka.cc/assets/zzz/IconRole<id>.webp` / `Suit<英文名>.webp`。
- **nanoka 只有全身立绘（1920×2588），没有 250/512 方形头像**。直接缩会压扁；
  要用"按头部位置裁正方形"（`side=min(w*0.58, h*0.32)`，中心 `(w/2, h*0.15)`）。
- 套装**名字**在 gachabase `/drive-discs/beta`（注意 `/drive-discs` 会 308 到 `/beta`）；
  但 34300/34400 的 `icon_path_hash` 是 `null`，两个源都没有图标 → 用首字占位图顶着。

## ★ 已被用户否掉的设计（别再提）

| 被否的 | 原话 |
|---|---|
| 战斗记录永久归档 `battle_history.json` | 「不需要永久，至少这次服务器打完能看就行」「不用做的太贵重」 |
| 新手教程文档 / 工具内教程页 | 「教程不用写了，删了吧……太多文字反而没人读」 |
| 启动优先恢复浏览器草稿 | 「默认就该用游戏里的档，每次改动都是基于现状才好」 |
## ★ ReShade 滤镜 × 私服客户端 × RenoDX DLSS（2026-11-14，用户要求「和滤镜融合一下」）

游戏根 `F:\3.2` 的后处理是**三层**，详见 **`docs/reshade-dlss.md`**（动手前先读那篇）：

```
游戏 D3D12 → ① ReShade 效果链(dxgi.dll 代理) → ② RenoDX DLSS addon(DNR 神经 tonemap)
            → ③ RTX40MFG addon/asi(补帧) → 显示器
```

- ★ **不许两层同时 tonemap**：①里放 MagicHDR/SOLARIS 时必须关掉②的 DNR tone mapping，
  否则双重 tonemap（高光死白、暗部发灰）。日常用 `zzz_detail.ini`（不含 tonemap 效果），
  复刻原预设用 `zzz_cine.ini`（含 MagicHDR，需关②）。
- **装了哪些**：iMMERSE 官方仓库 main（MXAO/LAUNCHPAD/SHARPEN/SMAA/**SOLARIS**/FILMGRAIN +
  `MartysMods\*.fxh` + 3 个 png 贴图）、XXMI 自带包的 `qUINT\`、`FXShaders\`（MagicHDR）、
  `AstrayFX\Clarity.fx`、`CobraFX\RealLongExposure.fx`。
  **Clarity / RTGI 是 iMMERSE Pro（Patreon），公共仓库从无**（`Shaders/MartysMods_CLARITY.fx`
  提交历史 0 条）→ Clarity 用 `AstrayFX\Clarity.fx` 顶替。
  ★ SOLARIS 虽在官网导航挂 Pro，但**公共仓库 2026-07-08 "Release 2607" 已放出完整文件**，
  别再把它当"必须付费"。Marty 的 DMCA 打的是**二次分发**，不是"不许下载"。
- ★ **`reshade.ini` 的 `DisabledAddons` 原本写着 `Effect Runtime Sync,Generic Depth`** ——
  这两个是 ReShade 自带 addon，关掉 = MXAO/SSR/ADOF 全部拿不到 `DEPTH`。
  已改成空。ZZZ 是 **D3D12**（`client-test.log`：`Forcing GfxDevice: Direct3D 12`），
  深度靠 Generic Depth 抓；反了/颠倒了就在 `PreprocessorDefinitions=` 加
  `RESHADE_DEPTH_INPUT_IS_UPSIDE_DOWN=1`（`…_IS_REVERSED` 默认已 1）。
- **和私服启动器不冲突（已查证，别再怀疑）**：`remielle.exe`（`thaumiel/src/launcher.zig`）
  只 `CreateProcessW(suspended)` + 远程 `LoadLibraryA("thaumiel.dll")` + `ResumeThread`；
  `thaumiel.dll` 里 `dxgi`/`d3d12`/`Present` 字符串 **0 命中**，不 hook 图形栈。
  → `play.bat` / `launch.py` **不需要改**，ReShade 由游戏自己从目录加载 `dxgi.dll`。
- ★★ **`dxgi.dll` 消失 ≠ 我们装坏了（2026-11-14 两次踩，别再误判）**：
  - `F:\3.2\` 里会出现 `dxgi.dll.<10位数字>` 这种**改名残骸**。它**不是我们的备份命名** ——
    本工具只认 `dxgi.dll.3354606298`（`fx_on.bat` 也只从这一个复制）。
    数字后缀是**外部启动链**留下的既有行为（9-3 装 ReShade 那次就已经是这个格式，
    我们 11/14 00:09 第一次扫盘时 `dxgi.dll` 就已不在、只剩它）。
  - ★ **排查时 `CreationTime` 不是证据**：Windows `rename`/`MoveFile` **保留 CreationTime**，
    只有 `copy` 才产生新值（已实测：rename 前后时间戳完全一致）。
    所以「文件 CreationTime = 11:52」完全可能是「21:19 被改名」。
    **唯一可靠判据是 `ReShade.log`**：它按时间追加
    `Initializing crosire's ReShade ... loaded from 'F:\3.2\dxgi.dll'`，
    **有这条 = 那一刻 dxgi.dll 还在**。2026-11-14 21:18 有这条 → 改名只可能发生在 21:18:55 之后。
  - 恢复：关掉游戏 → `Copy-Item F:\3.2\dxgi.dll.<后缀> F:\3.2\dxgi.dll`（三份 SHA256 相同，
    `0CEE63F9C9F13F3A…`）→ 下次启动看 `ReShade.log` 有没有新记录。**不用重装任何东西。**
  - 备份 ReShade 一律用 **`.off` 后缀或独立目录**，**不要用 `名字.<随机数字>`** ——
    这个格式和"被谁改坏了"长得一模一样，会让下一个 agent 绕圈（我们就绕了一圈）。
- ★★ **本文件会被更新功能整份覆盖（重要，改之前先看）**：
  `pack_update.py` 的 `INCLUDE_FILES` 里有 `"AGENTS.md"`（约第 95 行），
  而 `updater.py` 的 `NEVER_OVERWRITE` 只挡 `config.json` / `battle_history.json` ——
  所以**发一次新版就从远端拿回来的 AGENTS.md 把本地这一份换掉**。
  → 本节（以及任何本地追加）**必须**在 `docs/reshade-dlss.md` 里留一份完整副本（已留），
    更新后如果发现这一节没了，从那份贴回来。
  → `docs/` 在 `INCLUDE_DIRS` 里，会随包发布；但**只有同名的才会被覆盖**，
    所以新增的 `docs/*.md` 不会被删。
- **验证手段**：装完先看 `F:\3.2\ReShade.log` 三件事 ——
  ① `Initializing crosire's ReShade version '6.8.0.2155'`；② `Registered add-on "RenoDX DLSS"`；
  ③ `Successfully compiled '…MartysMods_MXAO.fx'`。**没有第③条 = 效果没装上。**
  离线检查 include 的办法（不用跑游戏）：解析 `reshade-shaders\Shaders` 下所有
  `#include "..."`，按「文件所在目录 → Shaders 根」两级解析，本次 176 条全通
  （`Lilium\lilium__include\draw_text_fix.fxh` 那条是注释里的示例，假阳性）。
- 坑：`FXShaders\Pong.fx` 依赖根目录 `DrawText.fxh`（我们没装根目录那批），会编译失败 → **已删**。
- 预设参数尽量沿用朋友那份（MXAO 质量 6/半径 10、ADOF 那套、MagicHDR `Tonemap=3 Exposure=0.4`、
  SOLARIS `PERF_MODE=1`）。`reshade.ini` 原件备份在 `reshade.ini.bak_20261114`。
## ★★★ 2026-12-08（续）：存档格式**按内容判** + 工具后端守护（改这里之前先读这条）

### ① 「存档格式」是文件自己的属性，别用「服务端装没装好」推

朋友那台机器：游戏服务端（cecilia）正在重新下载，工具探不到新端 → 端别判成 legacy →
**新端 v15 的种子档被 400 拒绝 → 「不加载」**，而用户被告知「没检测到服务器」，
于是以为「改盘子导出」要等服务端装好。**其实能，而且本来就该能。**

- `gear_io.detect_save_format(data)` —— 按**内容**认格式（新端 v10..15 / 旧端 protobuf）。
- `gear_io._resolve_fmt()` —— 优先级：**显式 > 按内容 > 全局 `SAVE_FORMAT`**。
- `unified_load_gear / unified_write_bin / unified_build_bin_from_gear / unified_verify_bin`
  都有 `fmt` 覆盖参数，**跟着这份档的实际格式走**。
  ★ `unified_write_bin` 的**文件名**也跟着格式走（`<uid>.bin` / `USD_<uid>.bin`）——
  写错名字 = 服务端读不到 = 进去全空。
- `/api/bin/upload` 遇到「新端档 + 工具在旧端模式」→ **不再 400 拒绝**，照常载入，
  回 `serverMissing: true` + 一句「导出照样能用」。
- `/api/bin/build` 写盘前核对「**档的格式 vs 存档目录**」，不配对就 400 拦下并说清放哪。
- 前端「部署到本机存档」在**存档目录没探到**时 → **自动降级成「导出 bin」**（不是一句红字死路）。
  （安全性不变：不往磁盘写；变的是给一条能走通的路。）
- ★ **唯一真的需要服务端/存档目录的是「写回本机存档」**；「改盘 + 导出 bin」不需要。
- 回归：`server_missing_test.py`（14 条，含真 `player_storage` 解析 + 真 cecilia 交叉验证）。

### ② 工具后端（server.py）和游戏服务端（cecilia）是**两个进程**

用户报「启动游戏失败：连不上后端（server.py 没在跑？）」并问「你把启动服务器都删掉了吗」。
**没删任何功能**（`game_launch_test.py` 45/45 守着）。真相是两个独立问题：

- **app.py 把后端的 stdout/stderr 丢进 DEVNULL** → server.py 一崩就什么都不剩，
  用户只看到「连不上后端」，没法判断是自己关的、端口占了、还是代码崩了。
  → 现在落盘到 `logs/backend.log`（追加）。**别再丢进 DEVNULL**。
- **没人管后端死活** → 它崩了/被挤掉，页面就一直报「连不上后端」，
  用户除了重启整个工具没别的办法。
  → `app.watch_backend()` **独立守护线程**：后端退出就自动重起（3 秒检查、10 秒冷却、
  只管自己起的那个）。**所有模式都生效**（含 `--server`）。
  ★ 用**独立线程**，别塞进「等浏览器退出」那个循环 —— 那个循环只在窗口模式跑。
- 前端那条错误文案要说清：**游戏服务端是另一个进程，照常能玩**；挂的只是工具后端
  （影响读写存档）。别让用户以为游戏也不能玩了。

### ③ 其它两条

- `exportBin` 的 `atob` 要兜底 —— 非法 base64 抛 `DOMException`，
  会把整条 await 链打断（页面直接失灵）。
- `app_profile_test.py` 失败是**环境问题**（Edge 开着 → `.app_profile` 里的 Cache_Data 被锁
  → copytree Permission denied），与代码无关。

- ★★ **standalone 整合包：「服务端还没启动」也要认得出**（2026-12-08 朋友包实测）。
  朋友包 `zzz-prive-3.5.1-friend.zip` 的布局：
  `<包>\cecilia\`（cecilia.exe + cecilia.zon + cecilia-storage\players）
  + `<包>\storyteller\`（cecilia-bootstrap.exe + harp.dll）。
  ★ `cecilia-storage/players` 是**服务端首次启动后**才生成的 → 朋友刚拿到包时：
    `is_remielle_root()` = False（靠的是弱特征）→ **扫盘扫不到、手工指定也被拒**。
  → 现在 `STRONG_MARKERS` 加了 `("cecilia.exe",)` / `("cecilia.zon",)`，首次启动前也认得。
  ★★ **存档目录必须跟着「服务端 exe 所在目录」走，不能跟着 game_root 走**：
    整合包里 game_root 会被判成 `storyteller`（客户端在那儿），
    跟着它推就会得出 `storyteller\cecilia-storage\players` —— **服务端永远读不到**。
    `resolve_paths` 里 `find_new_storage` 的候选顺序：**remielle 优先**。
  ★ 包里的 `cecilia.exe` 和源码树编译的那个**不是同一个构建**（sha256 不同），
    但**存档格式一样（v15）** —— 工具写进包里的档，包内 exe 能读进去（实测）。
  → `locate_new_test.py` 63 条（新增 8 条钉住上面两条）。