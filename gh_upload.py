# -*- coding: utf-8 -*-
"""gh_upload.py —— 用 GitHub API 上传 Release 资产（替代 gh CLI，免安装）。

## 为什么不用 gh CLI

用户机器上没装 gh，装它要另外配。GitHub 的上传接口就是普通 HTTP POST，
Python 标准库足够，不需要任何依赖。

## 用法

    set GH_TOKEN=ghp_xxx
    python gh_upload.py --repo user/repo --tag v1.0.0 --assets a.zip b.json
    python gh_upload.py --repo user/repo --tag v1.0.0 --remove   # 删掉该 tag 的 release
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"


def token() -> str:
    t = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or ""
    if not t:
        sys.exit("[!] 没设 GH_TOKEN 环境变量")
    return t


def req(url: str, method: str = "GET", data: bytes | None = None,
        ctype: str = "application/json", timeout: float = 600.0) -> tuple[int, dict | list | str]:
    t = token()
    r = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {t}",
        "Accept": "application/vnd.github+json",
        "User-Agent": "disc-tool-uploader",
        "Content-Type": ctype,
        "X-GitHub-Api-Version": "2022-11-28",
    })
    try:
        with urllib.request.urlopen(r, timeout=timeout) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", errors="replace")
    except Exception as e:  # noqa: BLE001
        return 0, str(e)


def find_release(repo: str, tag: str) -> dict | None:
    code, data = req(f"{API}/repos/{repo}/releases/tags/{tag}")
    return data if code == 200 and isinstance(data, dict) else None


def upload_asset(repo: str, release_id: int, path: Path, name: str | None = None) -> str | None:
    """上传单个资产。

    ★ 用 curl.exe 而不是 urllib：实测 urllib 传 >10MB 会被 GitHub 中途断连
      （`Remote end closed connection without response`），重试三次都失败；
      同一台机器、同一个文件，curl 一次就过。Windows 10+ 自带 curl.exe。
    ★ 失败才回退到 urllib（比如没有 curl 的环境）。
    """
    name = name or path.name
    url = f"{UPLOADS}/repos/{repo}/releases/{release_id}/assets?name={urllib.parse.quote(name)}"
    size_mb = path.stat().st_size / 1048576
    print(f"[*] 上传 {name} ({size_mb:.1f} MB) …")
    t0 = time.time()

    if shutil.which("curl"):
        ct = "application/zip" if name.endswith(".zip") else "application/json"
        cmd = [
            "curl", "-sS", "-X", "POST",
            "-H", f"Authorization: Bearer {token()}",
            "-H", "Accept: application/vnd.github+json",
            "-H", f"Content-Type: {ct}",
            "--data-binary", f"@{path}",
            url,
        ]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
            body = (r.stdout or "").strip()
            if '"browser_download_url"' in body:
                try:
                    meta = json.loads(body)
                    print(f"    [+] OK  {time.time()-t0:.0f}s  {meta.get('browser_download_url')}")
                    return meta.get("browser_download_url")
                except json.JSONDecodeError:
                    pass
            print(f"    [!] curl 失败: {(body or r.stderr or '')[:300]}")
        except Exception as e:  # noqa: BLE001
            print(f"    [!] curl 异常: {e}")

    print("    [i] 回退到 urllib …")
    data = path.read_bytes()
    ct = "application/zip" if name.endswith(".zip") else "application/json"
    code, resp = req(url, "POST", data, ct, timeout=1800)
    if code in (200, 201) and isinstance(resp, dict):
        print(f"    [+] OK  {time.time()-t0:.0f}s  {resp.get('browser_download_url')}")
        return resp.get("browser_download_url")
    print(f"    [!] 失败 HTTP {code}: {str(resp)[:300]}")
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="上传 GitHub Release 资产")
    ap.add_argument("--repo", required=True, help="user/repo")
    ap.add_argument("--tag", required=True, help="tag，如 v2026.11.0")
    ap.add_argument("--assets", nargs="*", default=[], help="要上传的文件")
    ap.add_argument("--remove", action="store_true", help="删除该 tag 的 release")
    ap.add_argument("--recreate", action="store_true",
                    help="先删再建（内容变了要重发同一版本时用）")
    ap.add_argument("--notes", default="", help="release 说明")
    args = ap.parse_args()

    if args.remove or args.recreate:
        rel = find_release(args.repo, args.tag)
        if rel:
            code, _ = req(f"{API}/repos/{args.repo}/releases/{rel['id']}", "DELETE")
            print(f"[*] 已删除旧 release {rel['id']} (HTTP {code})")
            time.sleep(2)

    rel = find_release(args.repo, args.tag)
    if not rel:
        code, resp = req(f"{API}/repos/{args.repo}/releases", "POST", json.dumps({
            "tag_name": args.tag, "name": args.tag,
            "body": args.notes or "更新", "draft": False, "prerelease": False,
        }).encode("utf-8"))
        if code not in (200, 201):
            print(f"[!] 创建 release 失败 HTTP {code}: {str(resp)[:300]}")
            return 1
        rel = resp
        print(f"[+] 创建 release {args.tag}  id={rel['id']}")

    # 已存在的同名资产先删（GitHub 不允许同名重复上传）
    code, assets = req(f"{API}/repos/{args.repo}/releases/{rel['id']}/assets")
    existing = {a["name"]: a["id"] for a in assets} if isinstance(assets, list) else {}
    ok = 0
    for a in args.assets:
        p = Path(a)
        if not p.is_file():
            print(f"[!] 文件不存在: {a}")
            continue
        if p.name in existing:
            req(f"{API}/repos/{args.repo}/releases/assets/{existing[p.name]}", "DELETE")
            print(f"[*] 已删同名旧资产 {p.name}")
        if upload_asset(args.repo, rel["id"], p):
            ok += 1

    print(f"\n完成：{ok}/{len(args.assets)} 个资产")
    print(f"Release: https://github.com/{args.repo}/releases/tag/{args.tag}")
    return 0 if ok == len(args.assets) else 1


if __name__ == "__main__":
    sys.exit(main())
