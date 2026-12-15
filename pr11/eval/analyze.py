"""Аналіз журналу: повільні, невдалі, повторні, витрати, кеш."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path


def load(path: Path, since: str | None = None) -> list[dict]:
    records: list[dict] = []
    broken = 0
    with path.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except ValueError:
                broken += 1
                continue
            if since and str(record.get("ts", "")) < since:
                continue
            records.append(record)
    if broken:
        print(f"(пропущено рядків, що не розбираються: {broken})", file=sys.stderr)
    return records


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round((len(ordered) - 1) * p)))
    return ordered[index]


def summary(records: list[dict]) -> None:
    if not records:
        print("записів немає")
        return
    stamps = [r.get("ts", "") for r in records]
    print(f"записів: {len(records)}; від {min(stamps)} до {max(stamps)}")
    print("рівні:", dict(Counter(r.get("level") for r in records)))
    print("події:")
    for event, count in Counter(r.get("event") for r in records).most_common():
        print(f"  {count:>6}  {event}")


def slow(records: list[dict]) -> None:
    durations = []
    for r in records:
        if r.get("event") in ("llm.success", "llm.fail", "draft.done") and r.get("duration_ms") is not None:
            try:
                durations.append(float(r["duration_ms"]))
            except (TypeError, ValueError):
                pass
    if not durations:
        print("немає записів із duration_ms")
        return
    print(
        f"тривалість (ms): n={len(durations)}, "
        f"медіана={percentile(durations, 0.5):.0f}, "
        f"p95={percentile(durations, 0.95):.0f}, "
        f"max={max(durations):.0f}"
    )
    top = sorted(
        [r for r in records if r.get("duration_ms") is not None],
        key=lambda x: float(x.get("duration_ms") or 0),
        reverse=True,
    )[:10]
    print("найдовші:")
    for r in top:
        print(
            f"  {r.get('duration_ms')} ms  event={r.get('event')} "
            f"provider={r.get('provider')} draft={r.get('draft_id')} "
            f"attempt={r.get('attempt')} kind={r.get('kind')}"
        )


def failed(records: list[dict]) -> None:
    fails = [r for r in records if r.get("event") in ("llm.fail", "draft.failed")]
    if not fails:
        print("невдалих записів немає")
        return
    by_kind = Counter(r.get("kind") for r in fails)
    print("за видом збою:", dict(by_kind))
    drafts_failed = {r.get("draft_id") for r in records if r.get("event") == "draft.failed"}
    drafts_done = {r.get("draft_id") for r in records if r.get("event") == "draft.done"}
    print(f"чернеток failed: {len(drafts_failed)}, done: {len(drafts_done)}")
    # скільки мали невдалу спробу, але все ж done
    fail_attempts = {r.get("draft_id") for r in records if r.get("event") == "llm.fail"}
    rescued = fail_attempts & drafts_done
    print(f"чернеток із невдалою спробою, що все ж завершились: {len(rescued)}")


def repeated(records: list[dict]) -> None:
    by_draft = defaultdict(list)
    for r in records:
        if r.get("event") == "llm.attempt" and r.get("draft_id"):
            by_draft[r["draft_id"]].append(r)
    multi = {d: attempts for d, attempts in by_draft.items() if len(attempts) > 1}
    print(f"чернеток із >1 спробою: {len(multi)}")
    for d, attempts in list(multi.items())[:10]:
        print(f"  {d}: {len(attempts)} спроб, providers={[a.get('provider') for a in attempts]}")
    hits = sum(1 for r in records if r.get("event") == "cache.hit")
    misses = sum(1 for r in records if r.get("event") in ("cache.put",) or r.get("event") == "llm.attempt")
    bypass = sum(1 for r in records if r.get("event") == "cache.bypass")
    print(f"cache.hit={hits}, cache.bypass={bypass}")


def spend(records: list[dict]) -> None:
    costs = []
    by_model: dict[str, float] = defaultdict(float)
    estimated = 0
    known = 0
    for r in records:
        if r.get("event") in ("llm.success", "draft.done") and r.get("cost") is not None:
            try:
                c = float(r["cost"])
            except (TypeError, ValueError):
                continue
            costs.append(c)
            known += 1
            if r.get("cost_estimated"):
                estimated += 1
            model = r.get("model") or "?"
            by_model[model] += c
    total = sum(costs) if costs else 0.0
    print(f"вартість разом: {total:.6f} $ (відома для {known} записів, з них оцінок {estimated})")
    if costs:
        print(f"середня: {total / len(costs):.6f} $, max: {max(costs):.6f} $")
    print("за моделлю:")
    for m, c in sorted(by_model.items(), key=lambda x: -x[1]):
        print(f"  {m}: {c:.6f} $")


def cache_report(records: list[dict]) -> None:
    hits = sum(1 for r in records if r.get("event") == "cache.hit")
    puts = sum(1 for r in records if r.get("event") == "cache.put")
    bypass = sum(1 for r in records if r.get("event") == "cache.bypass")
    attempts = sum(1 for r in records if r.get("event") == "llm.attempt")
    total_lookups = hits + puts  # приблизно
    rate = (hits / total_lookups * 100) if total_lookups else 0
    print(f"hits={hits}, puts={puts}, bypass={bypass}, llm.attempt={attempts}")
    print(f"частка влучань (hits/(hits+puts)): {rate:.1f}%")
    saved_cost = 0.0
    for r in records:
        if r.get("event") == "cache.hit" and r.get("cost") is not None:
            try:
                saved_cost += float(r["cost"])
            except (TypeError, ValueError):
                pass
    print(f"орієнтовна зекономлена вартість (з hits): {saved_cost:.6f} $")


SECTIONS = {
    "summary": summary,
    "slow": slow,
    "failed": failed,
    "repeated": repeated,
    "spend": spend,
    "cache": cache_report,
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("log", nargs="?", default="logs/app.jsonl")
    parser.add_argument("--since", help="брати записи від цієї дати/часу (ISO)")
    parser.add_argument("--section", choices=["all", *SECTIONS], default="all")
    args = parser.parse_args()

    path = Path(args.log)
    if not path.exists():
        print(f"журналу немає: {path}", file=sys.stderr)
        return 1
    records = load(path, args.since)

    names = list(SECTIONS) if args.section == "all" else [args.section]
    for name in names:
        print(f"\n=== {name}")
        try:
            SECTIONS[name](records)
        except NotImplementedError as exc:
            print(f"(заготовка: {exc})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
