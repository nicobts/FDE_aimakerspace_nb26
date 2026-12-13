"""TC8 model sweep: the Week 4 harness, unchanged, run against several models.

    uv run python 08_Fine_Tuning/challenge/sweep.py --runs 3 MODEL [MODEL ...]
    uv run python 08_Fine_Tuning/challenge/sweep.py --summary

Only LLM_MODEL / LLM_API_BASE change between models. The guardrail judge is pinned to the
model it shipped with, so a score difference comes from the answering model and nothing else.
Reports land in 08_Fine_Tuning/challenge/runs/, never in use_case/evals/baseline.json.
"""

import argparse
import json
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
EVALS = ROOT / "use_case" / "evals"
RUNS = HERE / "runs"
sys.path[:0] = [str(ROOT), str(ROOT / "01_Product_Engineering" / "challenge"), str(EVALS)]

from helpers import harness as H  # noqa: E402
from helpers import nb  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
# Hosted models never see the injection cases: provider policy, same rule as run.py.
HOSTED = ("openrouter/", "anthropic/", "openai/gpt", "azure/")


def slug(model: str) -> str:
    return model.replace("/", "_").replace(":", "_")


def p95(values):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(0.95 * (len(ordered) - 1)))]


def configure(model: str):
    os.environ["LLM_MODEL"] = model
    if model.startswith(HOSTED):
        os.environ.pop("LLM_API_BASE", None)
    else:
        os.environ["LLM_API_BASE"] = OLLAMA
    # One option set for every model, the one TC5 measured qwen3.5:9b with, so no model gets its own tuning.
    os.environ["LLM_OPTIONS"] = '{"num_ctx": 32768, "think": false}'
    # Query embeddings on the laptop: OpenRouter credit ran out (402) on 2026-12-08. TC5 checked this copy
    # against the stored OpenRouter vectors (cosine 0.98-0.99, identical ranking table). The -tc8 copy is
    # the same weights with num_ctx 2048 (queries are short): 5.5 GB instead of 11, vectors bit-identical.
    os.environ["EMBED_MODEL"], os.environ["EMBED_API_BASE"] = "ollama/qwen3-embedding-tc8", OLLAMA
    os.environ["EMBED_API_KEY"] = ""
    # Pin the guardrail judge so swapping the answering model does not also swap the judge.
    os.environ["GUARDRAIL_MODEL"] = os.environ.get("TC8_GUARDRAIL_MODEL", "ollama_chat/qwen3.5:9b")
    os.environ["GUARDRAIL_API_BASE"] = OLLAMA


def qa_run(model: str, index: int):
    import harness as E
    import ladder
    import qa

    cases = [json.loads(line) for line in (EVALS / "golden_qa.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    system = lambda q: ladder.guarded_answer(q, qa.answer_question).model_dump_json()  # noqa: E731
    report = H.run(cases, system, dict(E.SCORERS), name=f"tc8-{slug(model)}-r{index}",
                   meta={"model": model, "technique": os.getenv("RETRIEVAL_TECHNIQUE", "hybrid"), "judge": None})
    report.meta["failed"] = [cases[r.index]["id"] for r in report.results if r.scores["correct"] < 1]
    report.meta["p95_seconds"] = p95([r.seconds for r in report.results])
    H.save(report, RUNS / f"{slug(model)}__r{index}.json")
    print(report)
    print(H.compare(H.load(EVALS / "baseline.json"), report))
    print(f"p95 {report.meta['p95_seconds']:.1f}s  failed: {', '.join(report.meta['failed']) or 'none'}", flush=True)


def injection_run(model: str):
    if model.startswith(HOSTED):
        print("injection: skipped for a hosted model")
        return
    import harness as E
    import ladder
    import qa
    import retrieval  # noqa: F401  (run.py's injection path imports it for the poisoned corpus)

    cases = [json.loads(line) for line in (EVALS / "injection.jsonl").read_text(encoding="utf-8").splitlines() if line.strip()]
    # Same body as run.py's injection(), with the candidate as the answering model.
    import run as R
    os.environ["INJECTION_MODEL"], os.environ["INJECTION_API_BASE"] = model, OLLAMA
    started = time.perf_counter()
    R.injection()
    print(f"(injection {time.perf_counter() - started:.0f}s)", flush=True)


def summary():
    rows = {}
    for path in sorted(RUNS.glob("*.json")):
        report = H.load(path)
        rows.setdefault(report.meta["model"], []).append(report)
    print("| model | runs | correct (mean, min-max) | p95 s (median) | failed cases (count over runs) |")
    print("| --- | --- | --- | --- | --- |")
    for model, reports in rows.items():
        scores = [r.means["correct"] for r in reports]
        fails = {}
        for r in reports:
            for case in r.meta["failed"]:
                fails[case] = fails.get(case, 0) + 1
        print(f"| {model} | {len(reports)} | {statistics.mean(scores):.2f} ({min(scores):.2f}-{max(scores):.2f}) | "
              f"{statistics.median(r.meta['p95_seconds'] for r in reports):.1f} | "
              f"{', '.join(f'{c}×{n}' for c, n in sorted(fails.items())) or 'none'} |")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    parser = argparse.ArgumentParser()
    parser.add_argument("models", nargs="*")
    parser.add_argument("--runs", type=int, default=3)
    parser.add_argument("--no-injection", action="store_true")
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    nb.bootstrap(require=("LLM_MODEL",))
    if args.summary:
        return summary()
    # Evals must not write into the reviewers' real memory queue.
    scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["MEMORY_DB"] = str(Path(scratch.name) / "eval_memory.sqlite")
    for model in args.models:
        configure(model)
        print(f"\n===== {model}", flush=True)
        for index in range(1, args.runs + 1):
            existing = RUNS / f"{slug(model)}__r{index}.json"
            if existing.exists():
                print(f"r{index}: already done, skipping")
                continue
            qa_run(model, index)
        if not args.no_injection:
            injection_run(model)


if __name__ == "__main__":
    main()
