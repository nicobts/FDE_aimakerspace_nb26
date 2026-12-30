"""TC10: how many researchers can ask at once before the wait gets worse?

    python 10_Production/challenge/load_test.py [--base http://localhost:7860] [--levels 1,2,4]

Talks to a RUNNING app over its own API, so the shipped queue and limits are part of what is measured.
It asks real golden questions, each a real model call. Start the app with throwaway MEMORY_DB and
REQUEST_DB files, or the test questions land in the reviewers' queue and the request log.
"""

import argparse
import json
import statistics
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "use_case" / "evals" / "golden_qa.jsonl"


def ask(base: str, question: str) -> tuple[float, str]:
    """(seconds from sending to the full answer, outcome)."""
    url = f"{base}/gradio_api/call/ask_research_corpus"
    started = time.perf_counter()
    try:
        post = urllib.request.Request(url, data=json.dumps({"data": [question, 5]}).encode(),
                                      headers={"Content-Type": "application/json"})
        event_id = json.load(urllib.request.urlopen(post, timeout=30))["event_id"]
        with urllib.request.urlopen(f"{url}/{event_id}", timeout=600) as stream:
            lines = stream.read().decode().splitlines()
        if [line for line in lines if line.startswith("event:")][-1].strip() == "event: error":
            return time.perf_counter() - started, "error"
        result = json.loads(json.loads([line for line in lines if line.startswith("data:")][-1][5:])[0])
        # A refusal is instant and would make a saturated server look fast, so it is counted apart.
        refused = (result.get("needs_human_reason") or "").startswith("Not sent to the model")
        outcome = "refused" if refused else "declined" if result.get("needs_human") else "answered"
    except (OSError, ValueError, IndexError, KeyError) as exc:
        outcome = f"error: {type(exc).__name__}"
    return time.perf_counter() - started, outcome


def level(base: str, users: int, questions: list[str]) -> dict:
    started = time.perf_counter()
    with ThreadPoolExecutor(users) as pool:
        rows = list(pool.map(lambda q: ask(base, q), questions))
    wall = time.perf_counter() - started
    served = [seconds for seconds, outcome in rows if outcome in ("answered", "declined")]
    return {"users": users, "requests": len(rows), "served": len(served),
            "median_s": round(statistics.median(served), 1) if served else None,
            "slowest_s": round(max(served), 1) if served else None,
            "per_minute": round(60 * len(served) / wall, 1),
            "not_served": [outcome for _, outcome in rows if outcome not in ("answered", "declined")]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:7860")
    parser.add_argument("--levels", default="1,2,4")
    parser.add_argument("--per-user", type=int, default=2)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    base = args.base.rstrip("/")
    health = json.load(urllib.request.urlopen(f"{base}/health", timeout=10))
    cases = [json.loads(line) for line in GOLDEN.read_text(encoding="utf-8").splitlines() if line.strip()]
    # Questions the app declines skip the model, which would flatter the timing.
    questions = [case["input"] for case in cases if case["kind"] != "decline"]
    print(f"model {health['model']}; warm-up {ask(base, questions[-1])[0]:.1f}s", flush=True)

    rows, used = [], 0
    print("| users at once | requests | served | median s | slowest s | answers per minute |")
    print("| --- | --- | --- | --- | --- | --- |")
    for users in map(int, args.levels.split(",")):
        count = users * args.per_user
        batch = [questions[(used + i) % len(questions)] for i in range(count)]
        used += count
        row = level(base, users, batch)
        rows.append(row)
        print(f"| {users} | {row['requests']} | {row['served']} | {row['median_s']} | {row['slowest_s']} | "
              f"{row['per_minute']} |" + (f"  {row['not_served']}" if row["not_served"] else ""), flush=True)
    if args.out:
        args.out.write_text(json.dumps({"model": health["model"], "levels": rows}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
