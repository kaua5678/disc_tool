---
name: zzz-gachabase-fetch
description: 绝区零（ZZZ）资源抓取与官方名同步。当用户要给 ZZZ 工具/站点补齐角色头像、驱动盘套装图标，或校正角色/套装的中文名（data.json 名字错位、靠猜填的二手名）时使用。数据源是 gachabase.net（不限流，比 bilibili wiki 的 250×250 清楚，头像是 512×512 原图）。适用于：新角色/新套装上线后一键补齐图源、修复整批错位的套装名、生成权威名册 assets/official_names.json。
agent_created: true
---

# 绝区零资源抓取（gachabase 图源 + 官方名同步）

给 ZZZ 配装/图鉴类工具补图、校正名字的标准流程。**别再用 bilibili wiki**：它的 CDN 按 IP 限流极狠（返回 567，实测约 1 次/分钟，62 个头像要抓 1~2 小时），而且 wiki 的套装名/角色名经常和游戏内对不上（早期就是靠 wiki 猜名，导致整套套装名错位）。改用 **gachabase.net**，不限流、名字权威、图片更清晰。

## 站点结构（2026-09 实测，前端是 SPA 但 curl 能拿到内联数据）

| 用途 | URL | 说明 |
|------|-----|------|
| 角色列表 | `https://zzz.gachabase.net/agents` | 内联全部 agent（id / internal_name / slug / name） |
| 角色详情 | `https://zzz.gachabase.net/agents/<agentId>` | 含本角色的 `square_icon_path_hash` 和「hash→CDN URL」映射表 |
| 驱动盘列表 | `https://zzz.gachabase.net/drive-discs` | 内联全部套装（id / icon_path_hash）和完整 refs 映射 |
| 官方中文名 | 以上任意 URL 加 `?lang=zh-CN` | 返回 locale 切换后的官方中文名 |
| CDN | `https://cdn.gachabase.net/zzz/assets/<md5>.png` | 真实图片地址，头像 512×512，套装图标 152×152 |

> 注意是 `.net` 不是 `.com`（.com 是停放页）。站点 SPA，但数据直接内联在 HTML 里，`curl` 一把就能拿到，不用等 JS 渲染。

## 关键机制（踩过坑才知道）

1. **头像必须逐个抓详情页**。列表页 `/agents` 的 refs 映射表只有几条，拿不到全量图标 hash→URL。正确做法：对 `data.json` 里每个 agent，抓 `/agents/<agentId>`，正则找 `square_icon_path_hash:"<数字>"`，再在同一页的 `refs` 映射（`"<hash>":{id:"<hash>",url:"https://cdn.gachabase.net/zzz/assets/<md5>.png",width:512}`）里查真实 URL。
2. **套装图标一次抓列表页就够**。`/drive-discs` 同时给出每套的 `icon_path_hash` 和页尾的 `refs` 完整映射（50+ 条），按 hash 匹配即可。
3. **套装名错位会连锁导致图标 404 / 显示错名**。`fetch_gachabase.py --discs` 是按 **suit id** 匹配的，id 对就不会 404；但 id 正确、name 错（ hallucinated 二手名）会让 UI 显示错名（如 31500 显示成「坚硬磐石」实为「灵魂摇滚」）。所以**永远先跑 `sync_official_names.py --apply` 校正名字，再抓图**。
4. **refs 映射会随时间变全**。早期抓 `/drive-discs` 时 12 个套装因 refs 不完整被跳过；过段时间 gachabase 把 refs 补全后再跑一次就全有了。所以补图若缺几个，先重抓列表页、再跑 `--discs` 即可。
5. **gachabase 不限流**，可以一口气抓 62 个头像 + 30 个套装，不用做退避/分批。
6. 头像文件名 = 角色 `internal_name`（如 `anbi.png`），要和 `data.json` 的 `agents[].name` 以及 UI 里的 `assets/avatars/${a.name}.png` 一致。

## 标准流程（新角色/新套装上线后补齐）

```bash
cd <项目根目录>   # 含 data.json / assets/ 的那层（本 skill 就放在该层的 skills/ 下）

# 1) 先校正官方名（角色 + 套装），写入 assets/official_names.json 并同步 data.json / index.html
python skills/zzz-gachabase-fetch/scripts/sync_official_names.py --apply

# 2) 抓角色头像（512×512）。已存在的跳过；--force 全量重下
python skills/zzz-gachabase-fetch/scripts/fetch_gachabase.py --root <项目根目录>

# 3) 抓套装图标（152×152）。依赖第 1 步校正后的 id/名
python skills/zzz-gachabase-fetch/scripts/fetch_gachabase.py --root <项目根目录> --discs

# 4) 校验：所有 agent 都有头像、所有 suit 都有图标、冒烟测试通过
node smoke_test.mjs   # 若项目有此测试
```

`<skill>` 指本 skill 的 `scripts/` 目录（即本项目内的 `skills/zzz-gachabase-fetch/scripts`）。两个脚本都接受 `--root` 指向项目根（默认当前目录），所以可以从任意位置调用。

## 两个脚本做了什么

### `fetch_gachabase.py`
- 头像：`data.json` 里每个 agent → `/agents/<id>` → `square_icon_path_hash` → 同页 refs → CDN 512×512 PNG，存 `assets/avatars/<internal_name>.png`。校验 PNG 魔数，<500 字节当坏图丢弃。
- 套装：`/drive-discs` → 每套 `icon_path_hash` + 页尾 refs → 存 `assets/discs/<suitId>.png`。
- 跑完重写 `assets/manifest.json`（头像/套装以磁盘实际文件为准）。
- 参数：`--force` 全量重下、`--discs` 顺带抓套装、`--only 1611 1631` 只处理指定 agentId、`--sleep` 请求间隔（默认 0.4s，gachabase 不限流可设 0）。

### `sync_official_names.py`
- 抓 `/agents?lang=zh-CN` 和 `/drive-discs?lang=zh-CN` 的官方中文名。
- 预览模式（不带 `--apply`）只打印与现有 `data.json` / `index.html` 的差异；`--apply` 才写入。
- 产出 `assets/official_names.json`（权威名册，agents/suits 按 id），并同步：
  - `build_data.py` 的 `suit_names`
  - `data.json` 的 `suits[].name`
  - `index.html` 的 `AGENT_CN`（角色代号→官方中文名）
- 未正式上线角色名可能带 `(Test1)` 前缀，脚本用 `clean()` 去掉。

## 校验清单（交付前必做）

- [ ] `assets/avatars/*.png` 数量 == `data.json` 的 `agents` 数量，且每个 agent 的 `name` 都有对应文件
- [ ] `assets/discs/*.png` 数量 == 套装总数，且文件名 == `suitId`
- [ ] 所有 PNG 魔数正确、>500 字节（没下到停放页/HTML）
- [ ] `assets/manifest.json` 里 `avatars`/`discs` 数量对得上
- [ ] `node smoke_test.mjs` 通过（若有），尤其「index.html 的 AGENT_CN 与 official_names.json 一致」这类断言

## 反模式（别做）

- 别回 bilibili wiki 抓图（限流 + 名字易错）。
- 别先抓图再校正名 —— 名字错会让套装显示错名，且旧 wiki 错图（立绘裁图而非头像）要手动清理。
- 别手写 `AGENT_CN` / `suit_names` —— 一律用 `sync_official_names.py` 生成，否则会和名册漂移、被 smoke 测试拦下。
