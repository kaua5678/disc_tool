# 发版 / 更新流程

给朋友发过一次**完整包**之后，以后只发**增量包**（几十 KB），工具自己检查更新。

---

## 一次性：首次发布

### 1. 建 GitHub 仓库

随便建一个（私有/公开都行，但**私有仓库的 Release 附件需要 token 才能下**，
所以建议**公开仓库**，或者用 raw 文件 + 公开）。

### 2. 把仓库地址填进工具

`config.json` 加一行：

```json
"update_repo": "你的用户名/仓库名"
```

> 这一行**不会**打进包发给朋友（config.json 是他的私有配置）。
> 所以朋友那边也得有这行 —— 有两种做法：
> - 首次完整包里就带好 `config.json`（推荐）
> - 或者让朋友自己在 `config.json` 里加

### 3. 打首次完整包

```bat
python pack_portable.py
```

得到 `disc_tool_portable_<ver>.zip`（46MB，含 Python）。

### 4. 打首个更新基线

```bat
python pack_update.py --version 2026.11.0 --full --notes "首个版本"
```

产出：
- `_release/update_2026.11.0.zip`（39MB，含头像等大图；只是基线，不会发给别人）
- `version.json`（工具根目录）

### 5. 上传到 GitHub Release

新建一个 Release，tag 比如 `v2026.11.0`，然后上传**两个文件**：

- `update_2026.11.0.zip`
- `version.json`

> ⚠️ `version.json` **必须**放在 Release 附件里。
> 客户端第一优先走 `releases/latest/download/version.json`。

---

## 以后每次：发增量

### 1. 改完代码，打增量包

```bat
python pack_update.py --notes "修了邦布界面 / 新增 xxx"
```

输出类似：

```
[+] 版本 2026.11.1
    改动 3 个文件
    包: _release\update_2026.11.1.zip  (12 KB)
```

**只含改动过的文件**，通常 10~50 KB。

### 2. 传到新 Release

⚠️ **2026-12-09 起多一步：把更新包也放进仓库根**（否则**旧版**更新器升不上来）

旧版 `updater._zip_url` 的规则是「version.json 在哪，包就在同目录」。
release 那条路没问题，但**从 raw 兜底**时它拼出的是
`raw.githubusercontent.com/<repo>/main/update_x.y.z.zip` —— 仓库根没有这个文件就是 404，
用户表现为「看到新版本、点了更新失败、永远停在旧版」（真事故：朋友卡在 2026.11.52）。

新版已修，但**还没升级的机器只能靠旧逻辑**，所以发版时要把 zip 同时放进仓库根：

```python
# 用 GitHub contents API 提交（本机 git push 常被 Connection was reset）
import base64, json, urllib.request, os
name = "update_2026.11.59.zip"
api = "https://api.github.com/repos/kaua5678/disc_tool/contents/" + name
h = {"Authorization": "Bearer <TOKEN>", "Accept": "application/vnd.github+json", ...}
# GET 拿 sha（已存在要带上）→ PUT 上传（base64 内容）
```

同时 **`version.json` 也要提交进仓库**（raw 源才不落后）。
提交完等 1~2 分钟 CDN 同步，再验证：

```
https://raw.githubusercontent.com/kaua5678/disc_tool/main/version.json
https://raw.githubusercontent.com/kaua5678/disc_tool/main/update_<ver>.zip   ← 必须 200
```



tag `v2026.11.1`，上传这两个：

- `_release/update_2026.11.1.zip`
- `version.json`（根目录那个，每次打包都会更新）

完成。朋友下次打开工具，3 秒后标题栏会出现 **`↑ 新版本 2026.11.1`**，点一下就能更新。

---

## 客户端是怎么更新的

```
启动 3 秒后 → 静默请求 version.json
     ↓ 版本比本地新？
标题栏亮起「↑ 新版本 x.y.z」
     ↓ 点击
弹窗显示版本/大小/更新说明
     ↓ 点「立即更新」
下载 update_x.y.z.zip → 校验 sha256 → 覆盖文件 → 备份到 .old_version\
     ↓
提示「重启工具生效」
```

### 安全设计（不会把朋友的工具搞坏）

| 保护 | 说明 |
|---|---|
| **只更新代码** | 白名单后缀（.py/.html/.json/.bat/.md/.png…），`runtime\` 永远不碰 |
| **不覆盖用户配置** | `config.json` / `battle_history.json` 即使出现在包里也会跳过 |
| **sha256 校验** | 下到半截 / 被篡改 → 放弃更新，原封不动 |
| **zip slip 防护** | 拒绝 `../` 和绝对路径 |
| **失败回滚** | 每个文件先备份到 `.old_version\`，写入失败自动还原 |
| **手动回滚** | `python updater.py --rollback` |

---

## 体积说明

| 包 | 大小 | 什么时候用 |
|---|---|---|
| `disc_tool_portable_*.zip` | ~46 MB | **只发一次**（含 Python 运行时） |
| `update_*.zip`（增量） | 10~50 KB | 每次改代码 |
| `update_*.zip`（`--full`） | ~39 MB | 只在首次建基线时；也用于新增大量图片时 |

> 增量包**故意不含** `assets/avatars`（24MB 头像）和旧图备份。
> 它们只在「新增角色」时变，那时用 `--with-assets` 或者干脆让对方重下完整包。

---

## 常见问题

**Q: 朋友说没看到更新角标**
- 检查他那边 `config.json` 有没有 `update_repo`
- 检查 Release 是不是**最新**（`releases/latest` 只认最新一个）
- 让他在控制台跑 `python updater.py --check` 看具体报错

**Q: 更新后工具打不开**
- 回滚：`python updater.py --rollback`（在工具目录里跑）
- 或者删掉 `.old_version` 之外的新文件，从 `.old_version` 拷回

**Q: 想强制所有人重下完整包**
- `version.json` 里把 `minVersion` 设成新版本号，客户端会提示必须重装
  （这条逻辑目前是"提示"，不做强制拦截）

**Q: 能不能自动更新不点确认**
- 不建议。朋友那边可能有未保存的编辑；手动点一下更安全。
