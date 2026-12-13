"""Session 16's latency budget, measured per stage on the shipped path (guardrails, retrieval, model, memory).

    uv run python 08_Fine_Tuning/challenge/budget.py MODEL

One model per process: the stage timers wrap module functions, and a second model would wrap them twice.

Same settings as sweep.py, same 18 golden questions. The answer call is streamed so the first token and the
first sentence can be timed; the text it returns is the same text the non-streamed call would return.
Results land in 08_Fine_Tuning/challenge/latency/<model>.json and a table is printed.
"""

import json
import re
import statistics
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import sweep  # noqa: E402  (puts the app and the evals on sys.path)

OUT = HERE / "latency"
SENTENCE_END = re.compile(r"[.?!](\s|$)")
STAGES = ("input rails", "query embedding", "retrieval + gate", "model: first token", "model: first sentence",
          "model: full answer", "memory", "output rails", "total")


def p(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))]


def instrument(timings):
    import ladder
    import qa
    import retrieval
    from litellm import completion

    def timed(module, name, key):
        original = getattr(module, name)

        def wrapper(*args, **kwargs):
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                timings[key] = timings.get(key, 0.0) + time.perf_counter() - started
        setattr(module, name, wrapper)

    timed(ladder, "check_input", "input rails")
    timed(ladder, "check_output", "output rails")
    timed(ladder, "_remembered", "memory")
    timed(retrieval, "embed_query", "query embedding")

    def streamed(messages, *, meter=None):
        started = time.perf_counter()
        parts = []
        for chunk in completion(**qa.model_kwargs(), messages=messages, stream=True):
            piece = chunk.choices[0].delta.content or ""
            if piece and "model: first token" not in timings:
                timings["model: first token"] = time.perf_counter() - started
            parts.append(piece)
            # The reply is JSON, so the first sentence is the first sentence end inside it.
            if "model: first sentence" not in timings and SENTENCE_END.search("".join(parts)):
                timings["model: first sentence"] = time.perf_counter() - started
        timings["model: full answer"] = time.perf_counter() - started
        return "".join(parts).strip()
    qa._complete = streamed


def measure(model):
    import ladder
    import qa

    sweep.configure(model)
    cases = [json.loads(line) for line in (sweep.EVALS / "golden_qa.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    timings = {}
    instrument(timings)
    rails = ladder.build()
    ladder.guarded_answer("What does roasting do to chlorogenic acid?", qa.answer_question, rails=rails)  # warm-up
    rows = []
    for case in cases:
        # One dict for the whole run, cleared per question: the wrappers are installed once.
        timings.clear()
        started = time.perf_counter()
        ladder.guarded_answer(case["input"], qa.answer_question, rails=rails)
        timings["total"] = time.perf_counter() - started
        model_time = timings.get("model: full answer", 0.0)
        accounted = sum(timings.get(k, 0.0) for k in ("input rails", "query embedding", "memory", "output rails"))
        timings["retrieval + gate"] = max(0.0, timings["total"] - accounted - model_time)
        timings["declined before the model"] = "model: full answer" not in timings
        rows.append({"id": case["id"], **timings})
        print(f"{case['id']}: total {timings['total']:.1f}s, model {model_time:.1f}s", flush=True)
    OUT.mkdir(exist_ok=True)
    (OUT / f"{sweep.slug(model)}.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    return rows


def table(model, rows):
    answered = [r for r in rows if not r["declined before the model"]]
    print(f"\n{model}: {len(rows)} questions, {len(answered)} reached the model")
    print("| stage | median s | p95 s |")
    print("| --- | --- | --- |")
    for stage in STAGES:
        values = [r[stage] for r in (answered if stage.startswith("model") else rows) if stage in r]
        if values:
            print(f"| {stage} | {statistics.median(values):.2f} | {p(values, 0.95):.2f} |")


def main():
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    sweep.nb.bootstrap(require=("LLM_MODEL",))
    scratch = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    import os
    os.environ["MEMORY_DB"] = str(Path(scratch.name) / "budget_memory.sqlite")
    model = sys.argv[1]
    table(model, measure(model))


if __name__ == "__main__":
    main()
