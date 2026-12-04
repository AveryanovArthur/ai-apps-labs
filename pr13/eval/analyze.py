"""Аналіз JSONL-журналу: затримки, kinds, без виводу текстів користувача."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path


def main() -> None:
    p = argparse.ArgumentParser(description="Розбір logs/app.jsonl")
    p.add_argument("--log", default=str(Path(__file__).resolve().parent.parent / "logs" / "app.jsonl"))
    args = p.parse_args()
    path = Path(args.log)
    if not path.exists():
        print(f"Немає файлу {path}")
        return
    events = Counter()
    kinds = Counter()
    latencies: list[int] = []
    tokens = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        payload = rec if "event" in rec else rec
        events[payload.get("event") or payload.get("msg")] += 1
        if payload.get("kind"):
            kinds[payload["kind"]] += 1
        if isinstance(payload.get("latency_ms"), int):
            latencies.append(payload["latency_ms"])
        tokens += int(payload.get("prompt_tokens") or 0) + int(payload.get("completion_tokens") or 0)
    print("Події:", dict(events))
    print("Види помилок:", dict(kinds))
    if latencies:
        latencies.sort()
        p95 = latencies[max(0, int(len(latencies) * 0.95) - 1)]
        print(f"Затримка n={len(latencies)} p50={latencies[len(latencies)//2]} мс p95={p95} мс")
    print("Токени (з журналу):", tokens)


if __name__ == "__main__":
    main()
