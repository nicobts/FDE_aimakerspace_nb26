"""Before and after a poisoned verdict: does excluding one paper change anything else?

    uv run --project ../../../01_Product_Engineering/challenge python retrieval_check.py [--poison W...]

Retrieval only, no answer model: answer scores already move 0.67-0.78 between identical runs
(decisions.md), so a score cannot show that nothing else moved. Retrieved ids can. Runs against an empty
temporary review memory, so verdicts left on this laptop never leak into the measurement. Each question
costs one query embedding.

For every golden question it prints:
    same          nothing changed (always, without --poison)
    lost W...     the poisoned paper's chunks are gone and the next ones moved up; nothing else changed
    CHANGED       anything else: exit status 1
"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "01_Product_Engineering" / "challenge"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--poison", help="paper id to mark poisoned for the second run")
    parser.add_argument("--k", type=int, default=5)
    args = parser.parse_args()

    os.environ["MEMORY_DB"] = str(Path(tempfile.mkdtemp()) / "memory.sqlite")
    import memory
    import retrieval

    questions = [json.loads(line) for line in (ROOT / "use_case" / "evals" / "golden_qa.jsonl").read_text(encoding="utf-8").splitlines() if line]
    retrieval.excluded_papers.cache_clear()
    before = {q["id"]: [hit["id"] for hit in retrieval.search(q["input"], k=args.k)] for q in questions}
    sources = {chunk["id"]: chunk["source"] for chunk in retrieval.corpus().chunks}

    if args.poison:
        store = memory.default()
        flag = store.record_flag(question="retrieval_check", flags=["retrieval_check"], retrieved=[args.poison])
        store.record_verdict(flag_id=flag, verdict="poisoned", paper=args.poison, reviewer="retrieval_check")
    retrieval.excluded_papers.cache_clear()
    failed = 0
    for q in questions:
        after = [hit["id"] for hit in retrieval.search(q["input"], k=args.k)]
        kept_before = [c for c in before[q["id"]] if sources[c] != args.poison]
        if after == before[q["id"]]:
            verdict = "same"
        elif args.poison and after[:len(kept_before)] == kept_before and args.poison not in {sources[c] for c in after}:
            verdict = f"lost {args.poison}"
        else:
            verdict, failed = "CHANGED", failed + 1
        print(f"{q['id']}  {verdict}")
    print(f"{len(questions)} questions, {failed} changed beyond the poisoned paper")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
