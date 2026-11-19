"""进战斗卡死 = `开启ecsBuildTask` 之后没有 `结束ecsBuildTask`。

用法：
    python check_battle_hang.py                 # 扫所有 NAP_*.log，逐个判定
    python check_battle_hang.py <某个 .log>      # 只查一个

判定：把日志里每次「开启ecsBuildTask」和「结束ecsBuildTask」按出现顺序配对。
最后一对如果能配上 → 该次进战斗完成（GREEN）。
配不上（开了没关）→ 那一次就是卡死（RED）。

这是本项目「进战斗卡死」的**唯一可靠信号**：Windows 的 AppHang 事件要等 5 分钟
才出现，client-test.log 里只有一堆 PostLateUpdate 噪音，只有这条能秒判。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

LOG_DIR = Path(r"F:\3.2\ZenlessZoneZeroBeta_Data\Persistent\LogDir")

OPEN_RE = re.compile(r"^\[(?P<ts>[\d\-: .]+)\s+\d+\]\[LOADING\]\[I\]:\s+开启ecsBuildTask")
CLOSE_RE = re.compile(r"^\[(?P<ts>[\d\-: .]+)\s+\d+\]\[LOADING\]\[I\]:\s+结束ecsBuildTask")


def analyse(path: Path) -> dict:
    """返回 {pairs, open_count, close_count, hung_at, hung_elapsed, entries}"""
    opens: list[str] = []
    closes: list[str] = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        m = OPEN_RE.match(line)
        if m:
            opens.append(m.group("ts").strip())
            continue
        m = CLOSE_RE.match(line)
        if m:
            closes.append(m.group("ts").strip())

    # 顺序配对：第 i 次「开启」应当有第 i 次「结束」
    hung_at = None
    if len(opens) > len(closes):
        hung_at = opens[len(closes)]

    return {
        "pairs": min(len(opens), len(closes)),
        "opens": len(opens),
        "closes": len(closes),
        "hung_at": hung_at,
    }


def main(argv: list[str]) -> int:
    targets = [Path(argv[1])] if len(argv) > 1 else sorted(LOG_DIR.glob("NAP_*.log"))
    if not targets:
        print(f"没找到日志：{LOG_DIR}\\NAP_*.log")
        return 2

    red = 0
    print(f"{'日志':44} {'进战斗':>6} {'完成':>5}  判定")
    print("-" * 84)
    for p in targets:
        r = analyse(p)
        if r["opens"] == 0:
            verdict = "没打过战斗"
        elif r["hung_at"]:
            verdict = f"RED  卡死在 {r['hung_at']}（开了 ecsBuildTask 没结束）"
            red += 1
        else:
            verdict = "GREEN 全部完成"
        print(f"{p.name:44} {r['opens']:>6} {r['closes']:>5}  {verdict}")

    print()
    print(f"{len(targets)} 份日志，{red} 份卡死")
    return 1 if red else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
