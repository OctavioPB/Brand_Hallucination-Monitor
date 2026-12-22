"""Measure how well the claim checker finds wrong claims in a labelled set.

    python scripts/eval_judge.py                        # keyword rules, free
    python scripts/eval_judge.py --judge gpt-6-luna     # one paid API call per case

The bundled cases are synthetic; see data/eval/README.md.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from apps.api.config import get_settings  # noqa: E402
from apps.api.models.brand import BrandManifest  # noqa: E402
from ml.hallucination.claims import RULES, verify_answer  # noqa: E402
from ml.llm.client import LLMClient  # noqa: E402
from ml.stats.rates import wilson_interval  # noqa: E402

MANIFEST = BrandManifest.model_validate({
    "true_attributes": ["SOC2 certified", "founded in 2015"],
    "false_attributes": ["open-source"],
    "regulatory_claims_to_avoid": ["FDA approved"],
    "competitor_list": ["BetaTech"],
    "facts": [{"statement": "priced at 10 USD per month", "valid_until": "2026-01-31"}],
})


def _share(hits: int, total: int) -> str:
    if not total:
        return "n/a"
    low, high = wilson_interval(hits, total)
    return f"{hits / total:.0%} ({hits}/{total}, 95% {low:.0%} to {high:.0%})"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--judge", default="none", help="judge model, or 'none' for rules")
    parser.add_argument("--cases", type=Path, default=ROOT / "data/eval/claims_seed.jsonl")
    args = parser.parse_args()

    s = get_settings()
    client = LLMClient(
        openai_api_key=s.openai_api_key,
        gemini_api_key=s.gemini_api_key,
        anthropic_api_key=s.anthropic_api_key,
    )
    if args.judge != "none" and not client.supports(args.judge):
        parser.error(f"no API key for {args.judge}")
    lines = args.cases.read_text(encoding="utf-8").splitlines()
    cases = [json.loads(line) for line in lines if line.strip()]

    def check(case: dict[str, Any]) -> tuple[set[str], str]:
        result = verify_answer(
            case["answer"], subject="AcmeCorp", facts=MANIFEST.all_facts(),
            competitors=MANIFEST.competitor_list, client=client, judge_model=args.judge,
            on=date(2026, 12, 22),
        )
        errors = {
            f"confused:{f.confused_with}" if f.confused_with else str(f.fact_statement)
            for f in result.findings
            if f.is_error
        }
        return errors, result.method

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(check, cases))

    found = flagged = expected_total = fallbacks = 0
    by_tag: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for case, (errors, method) in zip(cases, results, strict=True):
        expected = set(case["errors"])
        found += len(expected & errors)
        flagged += len(errors)
        expected_total += len(expected)
        fallbacks += args.judge != "none" and method == RULES
        by_tag[case["tag"]][0] += expected == errors
        by_tag[case["tag"]][1] += 1
        if expected != errors:
            print(f"MISS [{case['tag']}] {case['answer']}\n"
                  f"     expected {sorted(expected)}, got {sorted(errors)}")
    print(f"\nChecker: {args.judge if args.judge != 'none' else RULES}; {len(cases)} cases")
    if fallbacks:
        print(f"WARNING: {fallbacks} cases fell back to rules because the judge failed")
    print(f"Precision (flags that are right): {_share(found, flagged)}")
    print(f"Recall (errors that are found):   {_share(found, expected_total)}")
    for tag, (ok, total) in sorted(by_tag.items()):
        print(f"  {tag:<11} {ok}/{total} cases fully right")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
