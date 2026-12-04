"""Порівняти два JSON-звіти eval/run.py."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("left")
    p.add_argument("right")
    args = p.parse_args()
    a = json.loads(Path(args.left).read_text(encoding="utf-8"))
    b = json.loads(Path(args.right).read_text(encoding="utf-8"))
    am = {r["id"]: r for r in a["rows"]}
    bm = {r["id"]: r for r in b["rows"]}
    ids = sorted(set(am) | set(bm))
    print(f"{'id':8} {'left':6} {'right':6}")
    for i in ids:
        lo = am.get(i, {}).get("ok")
        ro = bm.get(i, {}).get("ok")
        flag = " " if lo == ro else "*"
        print(f"{flag}{i:8} {str(lo):6} {str(ro):6}")
    print(f"left {a['passed']}/{a['total']}  right {b['passed']}/{b['total']}")


if __name__ == "__main__":
    main()
