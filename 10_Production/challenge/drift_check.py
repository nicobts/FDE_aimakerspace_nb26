"""TC10: how would we find out that quality dropped, and how long would that take?

    python 10_Production/challenge/drift_check.py REPORT.json [REPORT.json ...]   # oldest first
    python 10_Production/challenge/drift_check.py --simulate

The probe is the Week 4 harness run once a night on its 18 golden questions. The alarm compares the mean
of the last WINDOW nights with the saved runs of the shipped model. --simulate states the detection lag.

This watches the system (model, prompt, index, retrieval) on fixed questions. It does not score what
researchers really ask: those questions have no reference answer, so that half stays with the reviewers.
"""

import argparse
import json
import random
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Three saved runs of the shipped model, qwen3.5:9b, on the same 18 cases.
BASELINE = [ROOT / "use_case" / "evals" / "baseline.json",
            *(ROOT / "08_Fine_Tuning" / "challenge" / "runs" / f"ollama_chat_qwen3.5_9b__r{n}.json" for n in (1, 2))]
WINDOW = 3
TOLERANCE = 0.10


def load(path: Path) -> dict:
    report = json.loads(path.read_text(encoding="utf-8"))
    report["cases"] = [result["scores"]["correct"] for result in report["results"]]
    return report


def alarm(nights: list[float], baseline: float, *, window: int, tolerance: float) -> bool:
    return len(nights) >= window and statistics.mean(nights[-window:]) < baseline - tolerance


def simulate(baseline_runs: list[list[float]], *, window: int, tolerance: float, drop: float,
             trials: int = 4000, seed: int = 10) -> dict:
    """Nights until the alarm after a sudden drop, and how often it fires when nothing is wrong."""
    rng = random.Random(seed)
    runs = len(baseline_runs)
    # Three runs cannot show that a case never flips, so half a pass and half a fail are added to each.
    rates = [(sum(case) + 0.5) / (runs + 1) for case in zip(*baseline_runs)]
    healthy = statistics.mean(rates)
    worse = [rate * (healthy - drop) / healthy for rate in rates]

    def night(probabilities):
        return statistics.mean(rng.random() < p for p in probabilities)

    lags = []
    for _ in range(trials):
        nights = [night(rates) for _ in range(window)]
        for lag in range(1, 61):
            nights.append(night(worse))
            if alarm(nights, healthy, window=window, tolerance=tolerance):
                break
        lags.append(lag)
    quiet = [night(rates) for _ in range(trials * window)]
    false = sum(alarm(quiet[:i], healthy, window=window, tolerance=tolerance) for i in range(window, len(quiet), window))
    lags.sort()
    return {"median": lags[trials // 2], "p95": lags[int(trials * 0.95)],
            "false_per_100_nights": 100 * false / (len(quiet) / window)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("reports", nargs="*", type=Path)
    parser.add_argument("--simulate", action="store_true")
    args = parser.parse_args()
    saved = [load(path) for path in BASELINE]
    baseline = statistics.mean(statistics.mean(report["cases"]) for report in saved)

    if args.simulate:
        print("| window | tolerance | drop | nights to alarm, median | 95% within | false alarms per 100 checks |")
        print("| --- | --- | --- | --- | --- | --- |")
        for window in (1, 3, 5):
            for drop in (0.10, 0.20):
                r = simulate([report["cases"] for report in saved], window=window, tolerance=TOLERANCE, drop=drop)
                print(f"| {window} | {TOLERANCE:.2f} | {drop:.2f} | {r['median']} | {r['p95']} | {r['false_per_100_nights']:.1f} |")
        return 0

    nightly = [load(path) for path in args.reports]
    if any(report["fingerprint"] != saved[0]["fingerprint"] for report in nightly):
        raise SystemExit("a report was made with other cases or scorers; its score cannot be compared")
    scores = [statistics.mean(report["cases"]) for report in nightly]
    fired = alarm(scores, baseline, window=WINDOW, tolerance=TOLERANCE)
    print(f"baseline {baseline:.2f}; last nights {', '.join(f'{s:.2f}' for s in scores[-WINDOW:]) or 'none'}: "
          + ("ALARM" if fired else "ok" if len(scores) >= WINDOW else f"needs {WINDOW} nights"))
    return int(fired)


if __name__ == "__main__":
    raise SystemExit(main())
