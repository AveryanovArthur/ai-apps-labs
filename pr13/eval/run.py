"""Прогін наборів eval/cases.json і holdout без мережі (inprocess / mock)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval.scorer import score_case  # noqa: E402
from eval.targets.inprocess import InProcessTarget  # noqa: E402


def load_cases(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))["cases"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Оцінювання генератора чек-листа")
    parser.add_argument("--cases", default=str(ROOT / "eval" / "cases.json"))
    parser.add_argument("--out", default=str(ROOT / "eval" / "results" / "last.json"))
    args = parser.parse_args()
    cases = load_cases(Path(args.cases))
    target = InProcessTarget()
    rows = []
    passed = 0
    for case in cases:
        result = target.generate(case["input"]["text"])
        ok, reason = score_case(case, result)
        rows.append({"id": case["id"], "kind": case["kind"], "ok": ok, "reason": reason, "status": result["status"]})
        passed += int(ok)
        mark = "OK" if ok else "FAIL"
        print(f"{mark:4} {case['id']:8} {case['kind']:12} {reason}")
    summary = {"total": len(cases), "passed": passed, "failed": len(cases) - passed, "rows": rows}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Підсумок: {passed}/{len(cases)} → {out}")
    return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
