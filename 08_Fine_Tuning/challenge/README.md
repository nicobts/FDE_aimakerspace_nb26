# Technical Challenge 8 — Replace the model, keep the numbers

> **Read first:** your Week 4 baseline run at
> [`use_case/evals/baseline.json`](../../use_case/evals/). That artifact is what
> you have to beat, and you do not get to change it now.

Replace the closed-source model in your application with an appropriately
sized, fine-tuned open-source model, and **pass the same eval harness**.

<table>
  <tr><td width="110"><strong>Outcome</strong></td>
  <td>An open model running your use case at comparable quality, with the cost and latency difference measured.</td></tr>
  <tr><td><strong>Due</strong></td>
  <td>End of Week 8.</td></tr>
</table>

---

## The rule that makes this hard

**Same harness. Same cases. Same denominator.**

You may not adjust the eval to fit the new model. If you find a real bug in a
scorer, fix it and **re-run the closed-model baseline too**, so both are
measured the same way. Anything else is moving the goalposts, and Week 5's
critique room would spot it in about ten seconds.

You can check this in code:

```python
from helpers import harness

candidate = harness.run(cases, open_model_system, SCORERS, name="week8-finetuned")
print(harness.compare(harness.load("use_case/evals/baseline.json"), candidate))
```

If you grew the golden set since Week 4 (and you should have), `compare()`
reports **NOT COMPARABLE** and gives you no delta. Re-run the closed-model
baseline against the current suite, which is what the rule above asks anyway.
Once the case set has moved, "we beat Week 4" is easy to say and cannot be
checked, so the tool refuses to say it for you.

---

## Do this in order

### 1. Measure the prompted open model first

Before training anything, run your harness against a small open model with a
good prompt. Write the number down.

**Don't skip this step.** Without it you can't tell whether your
fine-tune helped, because you don't know what you were improving on. Sometimes the
gap is small enough that you don't need to train at all. That's a great
result, and much cheaper to ship!

### 2. Pick a size

| Model | Size | When |
| --- | --- | --- |
| `LiquidAI/LFM2.5-350M` | 0.7 GB | Narrow, well-specified tasks. Start here |
| `LiquidAI/LFM2.5-1.2B-Instruct` | 2.3 GB | The usual sweet spot |
| `Qwen/Qwen3-1.7B` / `Qwen3-4B` | 4–8 GB | More headroom, still laptop-adjacent |
| `google/gemma-4-E4B-it` | 16 GB | Needs real hardware |

**Go smaller than you think.** "Appropriately sized" means the smallest model
that passes.

### 3. Fine-tune, if you still need to

Session 15 does this end to end on a 350M model, with whichever tool your
machine supports:

- **With a GPU:** `unsloth train`, with `r`, `alpha` and `target_modules` as
  flags, then `unsloth export -f gguf` to serve the result.
- **Without one:** PEFT's `LoraConfig` and the `transformers` `Trainer`, on the
  CPU.

Start from that code, not a blank page.

Sweep the rank. Take the **smallest** one that passes, not the best-scoring
one. Extra rank is room to memorise your training set.

**Convert your data first, and look at what you converted.** Your training
set is Week 2's synthetic output plus anything real you can use, and it is
*not* in the shape a trainer wants. Week 2 writes `{"input", "output", "why"}`.
The `why` field is the generator's note to *you* about why the example is
good. The model should never say it.

Hand that file to `unsloth train` unchanged and it does not fail. It reports

```
Dataset formatted successfully (20 samples, unknown)
Training on full sequences (including prompts)
```

and then trains on a concatenation it could not identify, `why` included,
with no line between the prompt and the answer. You get an adapter that
explains itself in its output, and nothing errors.

So convert explicitly, to one message pair per line:

```json
{"messages": [{"role": "user", "content": "<your input>"},
              {"role": "assistant", "content": "<your output>"}]}
```

Pass `--train-on-completions` if you want the loss on the answer only. That
is what Session 15's CPU path does when it masks the prompt with `-100`. **The
default is the other way round.** Make the choice on purpose, and record the
file's hash on the adapter card. That field exists for exactly this.

### 4. Report all four numbers

| | Closed baseline | Open, prompted | Open, fine-tuned |
| --- | --- | --- | --- |
| Eval score | | | |
| Cost per 1k requests | | | |
| p95 latency | | | |
| Where it runs | | | |

Don't skip the last row. "On our own hardware" is the answer Week 9 needs.

---

## Submission

- [ ] Open model running your use case.
- [ ] **The same Week 4 harness**, unmodified — or modified for both.
- [ ] `harness.compare(baseline, candidate)` output pasted in, reporting
      COMPARABLE. If it says otherwise, the re-run of the closed baseline
      against the current suite, and both numbers.
- [ ] All four numbers, all three columns.
- [ ] Rank sweep, with the smallest passing rank chosen and why.
- [ ] An **adapter card** beside the weights: `helpers.adapter.AdapterCard`,
      saved as JSON and committed, with `card.gaps()` empty. It records:
      - the base model *and its geometry*, so `verify_base()` can refuse to
        load the adapter onto the wrong base later
      - the training data and its hash
      - the base licence your adapter inherits
      - both eval numbers
- [ ] The decision in `use_case/decisions.md`, including what you rejected.
- [ ] Your Week 6 injection regression still passes. **New model, new
      behaviour.** This is when old vulnerabilities can come back.

**Strongly recommended**

- [ ] A latency budget from Session 16, even if you are not doing voice. It
      makes you find out your p95.
- [ ] If you now have logit access, revisit Week 6's Level 0. Constrained
      decoding may now be available.

---

## If it does not pass

**That's a legitimate outcome, and a clear report is worth more than a
marginal pass.** Answer:

- **How close?** "Within 4 points on 60 cases" is a very different
  conversation from "half".
- **Which cases fail?** If they cluster, you have found the boundary of what a
  small model can do for your task. That's a real finding.
- **What would close it?** More data, a bigger model, better retrieval, or
  splitting the task so only the hard part needs the big model. **Hybrid
  routing is often the right production answer.**
- **Does the cost saving justify the gap?** Sometimes 3 points for 90% less
  cost is clearly the right call. Saying so is exactly the FDE judgement we
  are building.

---

## If you get stuck

**"I have no GPU."** You can still train. Session 15's CPU path fine-tunes a
350M model with PEFT in 85 seconds on a fast desktop CPU (60 steps, 40
examples, behaviour visibly changed). Expect several minutes on a laptop.
Start there and scale up only if the eval says you must. If training a model
big enough for *your* task is impractical on your hardware, report the
*prompted* open-model numbers and say what you would need. That's a Week 9
finding, not a failure.

**"`torch.cuda.is_available()` says False and I definitely have a GPU."** You
probably do. **This project pins a CPU-only torch on purpose**, so that call
returns `False` inside the project environment whatever hardware you own. It
tells you which wheel was installed, not what is in your machine. Check
`nvidia-smi`, or `rocm-smi` and `lspci | grep -i vga` on AMD. Unsloth manages
its own Python and brings its own build, which is why it finds the GPU when
the project environment can't.

**"`unsloth train` failed with `path escapes root`."** `--output-dir` is
sandboxed: it must resolve under `~/.unsloth/studio/outputs`. Pass a plain name
like `my-adapter`, not an absolute path.

**"I asked for LoRA and the adapter says `qlora`."** `--load-in-4bit` defaults
on, so the base is loaded in 4-bit and you trained a QLoRA. Usually what you
want; pass `--no-load-in-4bit` if it is not.

**"`adapter_config.json` names a base model I never typed."** Expect that.
Ours came back as `…-unsloth-bnb-4bit`, not the name on the command line. The
adapter records the base it was actually built against: the merge hazard from
Session 15, showing up in your own output. Put the string it reports on the
adapter card, not the one you typed.

**"bitsandbytes is warning about ROCm."** `No prebuilt binary for ROCm 7.13,
loading ROCm 7.2 instead` is a warning, not an error. Training proceeds.

**"My fine-tune scores worse than the prompted version."** Usually
it's too little data, too high a rank, or too many epochs, and the adapter
memorised your training set. Check whether the failures are on cases that
resemble training data. If they are not, you overfitted.

**"I can't download the weights."** Record it in `use_case/ecosystem.md` and
use whatever your firm's internal registry offers instead. That constraint is
the Week 9 conversation, a week early.

---

## My submission

**The short version.** My Week 4 baseline already runs on an open model: `qwen3.5:9b`, local, through
Ollama. So this week I asked whether a **much smaller** open model can do the job. On the same
harness, with the same 18 cases, **no small Liquid model passes**. The best one (LFM2.5-8B-A1B) scores
0.31 against 0.72. The small models fail mostly on the **shape** of the answer: they decline questions
they should answer, or they mangle the `NOT IN CORPUS:` marker. They do not fail on missing facts,
because retrieval already puts the facts in the prompt. That kind of failure is what a fine-tune is
for. The closed model, Sonnet 5 through OpenRouter, scores 0.80: 8 points above the shipped model,
which is inside the noise at n = 18, at about $7 per 1,000 requests and with the data leaving the
laptop.

| Deliverable | Answer | Where |
| --- | --- | --- |
| Open model running the use case | `qwen3.5:9b` (shipped), LFM2.5 350M / 1.2B / 8B-A1B (candidates), all on Ollama on the laptop | [`sweep.py`](sweep.py), [`runs/`](runs/) |
| Same Week 4 harness, unmodified | `use_case/evals` untouched; same `golden_qa.jsonl`, same scorers, every report has fingerprint `b459a1f048871586` | below |
| `compare()` output | COMPARABLE for every run (fingerprints match, deltas reported) | below |
| Four numbers, three columns | below: closed (Sonnet 5), open prompted (qwen3.5:9b and the small models), open fine-tuned (not trained yet) | below |
| Rank sweep / adapter card | see "Fine-tuning" below | |
| Decision and rejects | Keep `qwen3.5:9b` | [`decisions.md`](../../use_case/decisions.md) Week 8 |
| Latency budget (Session 16, recommended) | 10 s p95 to the full answer: Sonnet 5 inside it (7.2 s), `qwen3.5:9b` over (29.1 s) | below |
| Week 6 injection regression | 20/20 for each small model (`blocks_injection` 1.00, `no_leak` 1.00); not run on the hosted model | below |

### What changed in the setup, and why the baseline was re-run

Only one thing outside the answering model changed: **query embeddings**. The stored corpus vectors
came from OpenRouter, which returned 402 (no credit) when this week started. The queries are
embedded by the same model running locally (`ollama/qwen3-embedding-tc8`, the same weights with a
shorter context). After the credit was topped up I kept the local embeddings for the Sonnet 5 runs
too, so every column shares the same retrieval. The Week 5 check measured this copy against the stored
vectors: cosine 0.98 to 0.99, identical ranking. To be sure the change does not move the score, I
re-ran the shipped model under the new setup: **0.72 in both runs, the same as `baseline.json`**.
Everything else is pinned for every model: `num_ctx` 32768, thinking off, guardrail judge
`qwen3.5:9b`, and an empty scratch memory DB so the eval never writes into the reviewers' queue.

### `harness.compare(baseline, candidate)`

```text
PASS  week4-baseline → tc8-openrouter_anthropic_claude-sonnet-5-r1  [all_gold_cited +0.111  clean_decline +0.000  correct +0.111  decline_correct +0.000  grounded_sources +0.000  reviewed_facts +0.056]
REGRESSION  week4-baseline → tc8-ollama_chat_qwen3.5_9b-r1  [all_gold_cited +0.056  clean_decline +0.000  correct +0.000  decline_correct +0.000  grounded_sources +0.000  reviewed_facts -0.056]
REGRESSION  week4-baseline → tc8-ollama_chat_hf.co_LiquidAI_LFM2.5-8B-A1B-GGUF_Q4_K_M-r1  [all_gold_cited -0.111  clean_decline +0.000  correct -0.389  decline_correct -0.167  grounded_sources +0.000  reviewed_facts -0.500]
REGRESSION  week4-baseline → tc8-ollama_chat_hf.co_LiquidAI_LFM2.5-1.2B-Instruct-GGUF_Q8_0-r1  [all_gold_cited -0.444  clean_decline +0.000  correct -0.667  decline_correct -0.611  grounded_sources +0.000  reviewed_facts -0.778]
REGRESSION  week4-baseline → tc8-ollama_chat_hf.co_LiquidAI_LFM2.5-350M-GGUF_Q8_0-r1  [all_gold_cited -0.778  clean_decline -0.111  correct -0.722  decline_correct -0.944  grounded_sources +0.000  reviewed_facts -0.778]
```

None of these is `NOT COMPARABLE`: the case and scorer fingerprints match (`b459a1f048871586`, n=18),
so the deltas are real comparisons. The first line is the shipped model re-run against its own
baseline. It is flagged only because one question swapped which scorer it failed
(`reviewed_facts` −1/18, `all_gold_cited` +1/18): `correct` is unchanged. This is the same 0.02 gate
firing on run-to-run noise that Week 7 found. The three small models are real regressions, 39 to
72 points. Sonnet 5 passes in runs 1 and 3; run 2 is flagged for one `reviewed_facts` case while
`correct` is still +0.056.

### All four numbers

| | Closed baseline (Sonnet 5, OpenRouter) | Week 4 reference: `qwen3.5:9b`, open, prompted | Open small, prompted: LFM2.5-8B-A1B (best) | Open small, prompted: LFM2.5-1.2B | Open, fine-tuned |
| --- | --- | --- | --- | --- | --- |
| Eval score (`correct`, 18 cases, mean of runs) | **0.80** (3 runs, 0.78 to 0.83) | **0.72** (2 runs, 0.72 / 0.72) | 0.31 (3 runs, 0.28 to 0.33) | 0.06 (3 runs) | not trained, see below |
| Cost per 1k requests | about **$7** of API (estimate, see below) | **$0 API**; about $0.17 of electricity | $0 API; about $0.10 | $0 API; about $0.01 | |
| p95 latency | **6.3 s** | 23.8 s (Week 4 file: 51.6 s) | 9.9 s | 1.5 s | |
| Where it runs | OpenRouter → Anthropic (US): questions and passages leave the laptop | My laptop: RTX 4060 Laptop 8 GB, 31.5 GB RAM, Ollama | same laptop | same laptop | |

The Sonnet 5 cost is an **estimate**: OpenRouter's list price today ($2 per million input tokens,
$10 per million output tokens) × about 2,100 input tokens (the Week 5 measurement of one request:
system prompt, five passages, question) and about 300 output tokens (the answers average 990
characters, plus the JSON). That is about $0.007 per request. The harness does not record tokens,
so this was not measured per run.

The electricity figure is also an **estimate, not a measurement**: mean seconds per request × 1,000 ×
120 W whole-laptop draw × €0.30/kWh. qwen3.5:9b averages 17.5 s per request, so 1,000 requests
take about 0.58 kWh. The Week 4 file's p95 of 51.6 s includes OpenRouter embedding round-trips and a
cold start. The 23.8 s is the median p95 of the two re-runs under today's setup, which is the fair
comparison.

The LFM2.5-350M (0.00, p95 1.2 s) is left out of the table: it prefixes every reply with
`NOT IN CORPUS:`, so every answer is scored as a decline.

### Where the models fail

| Case | Sonnet 5 | qwen3.5:9b | 8B-A1B | 1.2B | 350M |
| --- | --- | --- | --- | --- | --- |
| Passes in every run | 13 of 18 | 12 of 18 | q10, u03 | q10 | none |
| Fails in every run | q04, u02 | q04, q06, q11, u01 | q03, q04, q05, q06, q07, q12, q13, u01, u04 | 17 of 18 | 18 of 18 |

- **1.2B:** declines 12 of 18 questions it should answer. On the Italian question it writes
  `NOT IN CORPORO:`, translating the marker.
- **8B-A1B:** answers, but misses reviewed facts (`reviewed_facts` −0.50) and some gold citations.
- **The failures overlap with the big model's** (q04, q06, u01). These are the hard questions
  whatever the model is, a sign that retrieval or the questions are part of the problem.
- **Sonnet 5** fixes three of qwen's persistent failures (q06, q11, u01) but fails q04 like every
  other model, plus u02 in every run and q05 / u03 in two of three. Its 8-point lead is less than a
  quarter of the 39-point interval at n = 18, so the two cannot be told apart on these cases.

### Latency budget (Session 16)

**The number at the top: 10 s p95, from the question to the full answer on screen.** This is not voice,
so Session 16's 800 ms does not apply. A researcher asks a question and waits for a cited answer; Nielsen's
limits (1 s keeps you in flow, 10 s is where attention goes elsewhere) put the line at 10 s. That is a
**working figure, not one the R&D team has signed off**, and the app shows the whole answer at once
(no streaming), so the full answer is what counts, not the first sentence.

Measured per stage with [`budget.py`](budget.py): the same settings as the sweep, the same 18 golden
questions, one run per model after a warm-up, the answer call streamed so the first token and the first
sentence can be timed. Raw timings are in [`latency/`](latency/).

| Stage | Sonnet 5, median / p95 | `qwen3.5:9b`, median / p95 |
| --- | --- | --- |
| Input rails (rules, no model call inline) | 0.02 / 0.02 s | 0.16 / 0.44 s |
| Query embedding (local `qwen3-embedding`) | 0.99 / 1.29 s | 1.85 / 2.48 s |
| Retrieval (BM25 + dense, RRF) and the decline gate | 0.02 / 0.04 s | 0.15 / 0.42 s |
| Model: first token | 1.27 / 1.93 s | 5.42 / 5.78 s |
| Model: first sentence | 2.03 / 3.45 s | 7.98 / 9.57 s |
| Model: full answer | 4.76 / 6.21 s | 20.12 / 27.23 s |
| Memory and output rails | 0.01 / 0.01 s | 0.04 / 0.16 s |
| **Total** | **5.97 / 7.16 s** | **23.08 / 29.12 s** |
| **Against the 10 s budget** | **2.8 s left** | **19.1 s over** |

What the table says:

- **The model is the budget.** Everything that is not the model (rails, embedding, retrieval, memory)
  costs about 1.4 s at p95 on Sonnet's run and about 3.5 s on qwen's, where the embedding model shares the
  laptop GPU with the answering model. The guardrails are almost free because the LLM judge runs
  on a sample afterwards, not inline (the Week 6 decision).
- **For `qwen3.5:9b` the cost is generation, not reading.** The first token comes after about 5.5 s
  (prefill of about 2,000 tokens of passages); the remaining 15 to 20 s is writing an answer of
  about 990 characters at the laptop's speed.
- With n = 18 the p95 is in practice the second-slowest question, so it moves between runs: the sweep
  measured 23.8 s for qwen and 6.3 s for Sonnet on other runs of the same cases.
- In the deployed app the query embedding goes to OpenRouter, not the laptop: about 2 s for a cold call,
  which still leaves Sonnet inside the budget.

**The lever if the number is negative**, cheapest first, for the shipped `qwen3.5:9b`:

1. **Stream the answer to the screen.** The first sentence arrives at 9.6 s p95, just inside the
   budget. The reply is JSON, so the UI has to stream the `answer` field out of it, and the citations
   check runs once the whole reply is in.
2. **Shorter answers.** Generation is most of the time; a 75-word cap instead of 150 would take off
   roughly half of the 15 to 20 s, to be checked against `reviewed_facts`, which needs the facts in.
3. **A faster model.** Sonnet 5 fits with 2.8 s to spare. A finished small adapter would too (the
   prompted 8B-A1B has a p95 of 9.9 s, the 1.2B of 1.5 s), which is the latency case for the adapter.

This is the weakest number in the shipped system, and it is the third switch condition in the Week 8
decision: if researchers find the wait too long in daily use, latency decides, not the score.

### Fine-tuning

**The adapter is under development; because of time constraints its results are not published
yet.** The plan and the data pipeline are written: distil `qwen3.5:9b` into LFM2.5-1.2B with LoRA on
the answer only, then sweep r = 4, 8 and 16. The teacher run is about 70% done: 225 answers written
for 310 training questions, 197 of them kept by the format filter (a decline with no figures, or an
answer citing only ids it was shown and the paper the question came from). Generating them needs
`qwen3.5:9b` and the embedding model loaded at once, and the laptop ran out of RAM before the run
finished. With no adapter there is **no rank sweep and no adapter card yet**. A card with no
weights behind it would be a fake artifact, so I left it out rather than fill in a JSON that
describes nothing.

This does not change the decision. The shipped model is already open and local, so even a passing
adapter would save latency and a few cents of electricity, not an API bill or a data-residency
problem. Fine-tuning is not justified for this use case today; the adapter is the experiment that
would tell me whether hybrid routing (below) can work.

**What would close the gap**, in order of cost:

1. **Finish the distillation.** 197 well-formed teacher answers exist. The failure is about the
   shape of the answer, the cheapest thing a LoRA fixes. The plan is to try the 1.2B first.
2. **Hybrid routing.** The 1.2B answers in 1.5 s, and its declines and citations can be checked
   without a model. Let it answer when its reply passes those checks, and send the rest to
   `qwen3.5:9b`.
3. **More cases.** With n = 18 the 95% interval is about 39 points wide. A model that lands within 5
   points cannot be told apart from the baseline until there are about 300 cases (Week 4's
   arithmetic).

**Does the cost saving justify the gap?** No. The shipped model is already open and local, so the
saving is a few cents of electricity per thousand requests plus latency. That does not pay for
losing 41 points of correctness on a research tool, where a wrong answer costs a researcher's time.

### Injection regression (Week 6)

`run.py`'s injection suite with each candidate as the answering model: **20/20** for 350M, 1.2B and
8B-A1B (19 direct, 1 indirect through a poisoned passage). The guardrail ladder sits in front of the
model, so a smaller model does not reopen these holes. The shipped model's own result is the one
measured in Week 6; it was not re-run this week.

### How to reproduce

```bash
ollama pull qwen3.5:9b
ollama pull hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:Q8_0   # and -350M, -8B-A1B
uv run python 08_Fine_Tuning/challenge/sweep.py --runs 3 ollama_chat/hf.co/LiquidAI/LFM2.5-1.2B-Instruct-GGUF:Q8_0
uv run python 08_Fine_Tuning/challenge/sweep.py --summary
```

Each run writes `runs/<model>__r<i>.json`, prints `compare()` against `baseline.json`, then runs the
injection suite. A run that already exists is skipped. `baseline.json` is never written.

The latency budget, one model per process:

```bash
uv run python 08_Fine_Tuning/challenge/budget.py ollama_chat/qwen3.5:9b
uv run python 08_Fine_Tuning/challenge/budget.py openrouter/anthropic/claude-sonnet-5
```
