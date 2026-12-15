# Monitoring page and Phoenix tracing (local) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the research digest, a password-protected `/monitor` page and Phoenix together on the laptop, with every request logged by user email and traced, and reviewer verdicts from the page that exclude poisoned papers from retrieval.

**Architecture:** Four small stdlib modules beside the app (`identity.py`, `requestlog.py`, `logtail.py`, `tracing.py`) plus `monitor.py` (FastAPI routes and one HTML page) mounted on the existing `gradio.Server`. The three endpoints gain a `gr.Request` parameter and go through one `observe()` wrapper that logs, traces and never fails the answer. Phoenix runs as its own container from a standalone `compose.local.yaml`.

**Tech Stack:** Python 3.12, gradio 6.26 (`gradio.Server`, FastAPI), SQLite (stdlib), `arize-phoenix-otel` + `openinference-instrumentation-litellm` (approved), `arizephoenix/phoenix` image, Docker Compose.

**Spec:** `docs/superpowers/specs/2026-12-15-monitoring-phoenix-design.md`

## Global Constraints

- App code lives in `01_Product_Engineering/challenge/`; tests in `tests/` at the repo root, importing the app the way `tests/test_ladder.py` does (`sys.path.insert(0, .../01_Product_Engineering/challenge)`).
- Tests needing gradio or OpenTelemetry run in the app's environment: `uv run --project 01_Product_Engineering/challenge --with pytest python -m pytest tests/<file> -q`. Pure-stdlib tests also pass under `make test`'s root env (guard heavy imports with `pytest.importorskip`).
- Only new dependencies: `arize-phoenix-otel>=0.17` and `openinference-instrumentation-litellm>=0.1.52` in `01_Product_Engineering/challenge/pyproject.toml`. Everything else stdlib.
- Monitoring never costs an answer: every log/trace write is in `try/except`, logs a warning, and the endpoint returns normally.
- Withheld answer text and reviewer note text never go to the request log or to Phoenix.
- No production files change: `compose.yaml`, `deploy.yml`, `main.tf` untouched. Example emails use `example.com`. No real hostnames.
- Comments explain why. No AI attribution anywhere, commits included.
- `flag_id` from the spec's request-log columns is not recorded: `guarded_answer` does not return it, and the page's queue already shows the question. (Deviation, noted.)

## Review Focus

1. **The public API must not change.** Adding `request: gr.Request` must not add an input to `/gradio_api/info` or break `warmup.py`'s `[question, 5]` call. Test in Task 6.
2. **A forged `X-Dev-User-Email` in production.** With `APP_ENV=production` the dev header and `DEV_USER_EMAIL` are ignored and startup refuses `DEV_USER_EMAIL`. Test in Task 1.
3. **Phoenix down or never started.** The app answers normally with `PHOENIX_COLLECTOR_ENDPOINT` set to a dead address. Test in Task 5.
4. **Streaming endpoint.** `summarize_research_paper` is a generator; the log row is written once, after the last chunk, with the final card's outcome. Test in Task 6.
5. **`MONITOR_PASSWORD` unset.** Every `/monitor` route returns 404, not an open page. Test in Task 7.

---

## File structure

| File | Responsibility |
|---|---|
| `challenge/identity.py` | who is asking: header, dev stand-in, production rule |
| `challenge/requestlog.py` | `requests.sqlite`: record, recent, 24 h summary, prune |
| `challenge/logtail.py` | in-memory ring of the last 500 log lines; logging setup |
| `challenge/tracing.py` | Phoenix setup, root span helper, withheld-trace redaction |
| `challenge/monitor.py` + `challenge/frontend/monitor.html` | `/monitor` page, JSON API, Basic auth, verdict action |
| `challenge/memory.py` (modify) | `poisoned_papers()`, `live_verdicts()` |
| `challenge/retrieval.py` (modify) | drop poisoned papers in `search` |
| `challenge/app.py` (modify) | `gr.Request` params, `observe()` wrapper, startup, mount monitor |
| `challenge/ladder.py` (modify) | its 4 `print(..., file=sys.stderr)` become `logging` warnings |
| `challenge/frontend/index.html` (modify) | pass `?as=` as `X-Dev-User-Email` |
| `challenge/Dockerfile`, `challenge/pyproject.toml`, `uv.lock` | new files and deps |
| `09_Infrastructure/challenge/deploy/compose.local.yaml` | app + Phoenix on the laptop |
| `09_Infrastructure/challenge/deploy/seed_demo.py` | sample traffic as two users |
| `09_Infrastructure/challenge/deploy/retrieval_check.py` | the retrieval-only before/after check |
| `use_case/deployment.md`, `09_Infrastructure/challenge/README.md` | Monitoring section, extra section pointer |

(`challenge/` = `01_Product_Engineering/challenge/`.)

---

### Task 1: Who is asking (`identity.py`)

**Files:** Create `challenge/identity.py`; Test `tests/test_identity.py`

**Interfaces:**
- Produces: `user_email(headers: Mapping[str, str], *, env: Mapping[str, str] = os.environ) -> str` and `check_startup(*, env: Mapping[str, str] = os.environ) -> None` (raises `RuntimeError`).

Rules: production = `env.get("APP_ENV") == "production"`. Header name `env.get("USER_EMAIL_HEADER", "X-Forwarded-Email")`, matched case-insensitively. Strip an `accounts.google.com:` prefix. Outside production only: `X-Dev-User-Email` header, then `DEV_USER_EMAIL`. Lowercase and trim; nothing found -> `"unknown"`. A value without `@` is treated as not found.

- [ ] **Step 1: Write the failing tests**

```python
def test_sso_header_wins(): assert user_email({"x-forwarded-email": "Carla@Example.com"}, env={}) == "carla@example.com"
def test_iap_prefix_stripped(): assert user_email({"X-Goog-Authenticated-User-Email": "accounts.google.com:a@example.com"}, env={"USER_EMAIL_HEADER": "X-Goog-Authenticated-User-Email"}) == "a@example.com"
def test_dev_header_then_dev_env(): 
    assert user_email({"X-Dev-User-Email": "marco@example.com"}, env={"DEV_USER_EMAIL": "dev@example.com"}) == "marco@example.com"
    assert user_email({}, env={"DEV_USER_EMAIL": "dev@example.com"}) == "dev@example.com"
def test_production_ignores_dev_stand_ins(): assert user_email({"X-Dev-User-Email": "x@example.com"}, env={"APP_ENV": "production"}) == "unknown"
def test_not_an_email_is_unknown(): assert user_email({"X-Forwarded-Email": "nobody"}, env={}) == "unknown"
def test_startup_refuses_dev_email_in_production():
    with pytest.raises(RuntimeError): check_startup(env={"APP_ENV": "production", "DEV_USER_EMAIL": "d@example.com"})
    check_startup(env={"DEV_USER_EMAIL": "d@example.com"})  # local: fine
```

- [ ] **Step 2:** `uv run --project 01_Product_Engineering/challenge --with pytest python -m pytest tests/test_identity.py -q` -> FAIL (module missing)
- [ ] **Step 3:** Implement both functions; a comment states the trust assumption (header only trustworthy because the proxy overwrites it; see deployment.md "Before production").
- [ ] **Step 4:** Same command -> PASS
- [ ] **Step 5:** `git add` both files; commit `TC9 extra: identify the user from the SSO header, dev stand-in for local`

### Task 2: The request log (`requestlog.py`)

**Files:** Create `challenge/requestlog.py`; Test `tests/test_requestlog.py`

**Interfaces:**
- Produces: `class RequestLog(path: str)` with
  - `record(*, email: str, endpoint: str, question: str, outcome: str, latency_ms: int, sources: list[str] = (), error: str = "", trace_id: str = "") -> None`
  - `recent(*, limit: int = 100, email: str | None = None, outcome: str | None = None) -> list[dict]` newest first
  - `summary(*, hours: int = 24) -> dict` keys `total, answered, declined, flagged, withheld, refused, error, p95_ms` (p95 over all rows in the window, `None` when empty)
  - `emails() -> list[str]` distinct, for the filter
  - `prune(*, days: int = 90) -> int` rows deleted
- `OUTCOMES = ("answered", "declined", "flagged", "withheld", "refused", "error")`; `record` raises `ValueError` on anything else.
- `default() -> RequestLog`: path `REQUEST_DB`, else beside `MEMORY_DB`'s directory, else `use_case/data/requests.sqlite` (same root rule as `memory.default`).
- Table `requests(id, ts, email, endpoint, question, outcome, latency_ms, sources JSON, error, trace_id)`, index on `ts`. Timestamps UTC ISO like `memory._now`.

- [ ] **Step 1: Failing tests** (all on `tmp_path`): `test_record_and_recent_newest_first`; `test_filters_by_email_and_outcome`; `test_summary_counts_and_p95` (record latencies 100..2000 step 100 all `answered` -> `total == 20`, `p95_ms == 1900` using nearest-rank `sorted[ceil(0.95*n)-1]`); `test_summary_window_excludes_old_rows` (insert a row with `ts` 2 days old via SQL); `test_prune_deletes_older_than_days`; `test_unknown_outcome_rejected`.
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Implement; connection per call like `memory.ReviewMemory._connect`, WAL mode.
- [ ] **Step 4:** run -> PASS
- [ ] **Step 5:** commit `TC9 extra: request log in its own SQLite file`

### Task 3: Log tail and logging (`logtail.py`, `ladder.py`)

**Files:** Create `challenge/logtail.py`; Modify `challenge/ladder.py` (the 4 `print(..., file=sys.stderr)` calls); Test `tests/test_logtail.py`

**Interfaces:**
- Produces: `setup(*, capacity: int = 500) -> None` (idempotent: adds one `RingHandler` and one stderr `StreamHandler` to the root logger, level INFO, format `%(asctime)s %(levelname)s %(name)s: %(message)s`); `lines(*, limit: int = 200, min_level: int = logging.NOTSET) -> list[dict]` each `{ts, level, logger, message}` oldest first.
- `ladder.py` uses `log = logging.getLogger("ladder")` and `log.warning(...)` with the same message text.

- [ ] **Step 1: Failing tests:** `test_ring_keeps_last_capacity` (setup capacity 3, log 5 -> last 3); `test_min_level_filters_errors` (`lines(min_level=logging.WARNING)` excludes INFO); `test_setup_twice_adds_one_handler`; in `tests/test_ladder.py` existing tests must still pass.
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Implement with `collections.deque(maxlen=capacity)` and a lock; change the 4 prints.
- [ ] **Step 4:** `... pytest tests/test_logtail.py tests/test_ladder.py -q` -> PASS
- [ ] **Step 5:** commit `TC9 extra: in-memory log tail; ladder diagnostics through logging`

### Task 4: Poisoned papers leave retrieval (`memory.py`, `retrieval.py`)

**Files:** Modify `challenge/memory.py`, `challenge/retrieval.py:111-114`; Test `tests/test_poison_filter.py`

**Interfaces:**
- Produces: `ReviewMemory.poisoned_papers() -> set[str]` (live verdicts with `verdict='poisoned'`); `ReviewMemory.live_verdicts() -> list[dict]` (live `wrong`/`poisoned` rows: `paper, verdict, note, reviewer, created_at, flag_id`, newest first); `retrieval.excluded_papers() -> frozenset[str]` (cached 60 s, from `memory.default()`; on `sqlite3.Error`/`OSError` returns empty and logs a warning); `retrieval.search(query, *, k=5, technique="hybrid", exclude: Iterable[str] | None = None) -> list[dict]` where `exclude=None` means `excluded_papers()`.
- Over-fetch: rank `k + 4*len(excluded)` (capped at the corpus size), drop chunks whose `source` is excluded, return the first `k`. When nothing is excluded the call is exactly today's (`RANKERS[technique](query, k)`), so the eval is unchanged.

- [ ] **Step 1: Failing tests** (stub `RANKERS["hybrid"]` and `corpus()` with monkeypatch; temp `MEMORY_DB`): `test_nothing_excluded_is_todays_call` (ranker called with `k`, same rows); `test_poisoned_paper_dropped_and_k_kept` (poison one source, `len(result) == k`, source absent); `test_approval_reincludes` (record poisoned then approved on the same paper via `record_verdict` against the same flag -> present again after cache clear); `test_memory_unreadable_excludes_nothing` (`MEMORY_DB` pointing at a directory); `test_live_verdicts_lists_wrong_and_poisoned_not_approved`.
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Implement; expose `excluded_papers.cache_clear()` for tests (time-bucketed cache, e.g. keyed on `int(time.monotonic() // 60)`). Comment: exclusion is decided by verdict, never note text (Week 6 injection path).
- [ ] **Step 4:** run + `tests/test_corpus_qa.py tests/test_memory_scenarios.py` -> PASS
- [ ] **Step 5:** commit `TC9 extra: a poisoned verdict removes the paper from retrieval`

### Task 5: Tracing (`tracing.py`)

**Files:** Create `challenge/tracing.py`; Modify `challenge/pyproject.toml` (+ `uv lock` in that folder); Test `tests/test_tracing.py`

**Interfaces:**
- Produces: `setup(*, env=os.environ) -> bool` (no-op returning False when `PHOENIX_COLLECTOR_ENDPOINT` unset; else registers a tracer provider with project `PHOENIX_PROJECT_NAME` default `research-digest`, the LiteLLM instrumentor, and `RedactWithheld(BatchSpanProcessor(OTLPSpanExporter(endpoint)))`); `request_span(endpoint: str, *, email: str, question: str) -> ContextManager[RootSpan]` where `RootSpan.finish(*, outcome: str, output: str) -> None` sets `user.id`, `session.id = f"{email}:{date}"`, `input.value`, `output.value` (the outcome text instead of the answer when `outcome == "withheld"`), `research_digest.outcome`; `RootSpan.trace_id -> str` (32-hex, `""` when tracing is off); `phoenix_url() -> str` from `PHOENIX_PUBLIC_URL` (default `http://localhost:6006`).
- `RedactWithheld(inner: SpanProcessor)`: buffers ended spans per trace id until that trace's root span (no parent) ends; if the root's `research_digest.outcome == "withheld"`, removes from every buffered span the attributes `input.value`, `output.value` and any key starting `llm.input_messages` / `llm.output_messages`, then forwards all to `inner.on_end`. Buffers older than 300 s are flushed unredacted-but-content-stripped (same strip) and dropped. Note in a comment that `ReadableSpan` attributes are replaced via its private `_attributes` and why (no public mutator after end).
- `setup` uses `phoenix.otel.register(..., set_global_tracer_provider=True, batch=False)` then `add_span_processor`, or builds the SDK provider directly — implementer's choice, verified against `arize-phoenix-otel` 0.17 docs.

- [ ] **Step 1: Failing tests** (`pytest.importorskip("opentelemetry.sdk")`; use `InMemorySpanExporter` + `SimpleSpanProcessor` as `inner`): `test_withheld_trace_strips_child_content` (child span with `llm.output_messages.0.message.content="secret"` and `output.value`; root outcome withheld -> exported child has neither, root `output.value == "withheld"`); `test_normal_trace_keeps_content`; `test_setup_without_endpoint_is_noop` (returns False, `request_span(...).trace_id == ""`); `test_dead_collector_does_not_raise` (endpoint `http://127.0.0.1:9/v1/traces`, open and finish a span, `force_flush(timeout_millis=2000)` returns without exception).
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Add deps to `challenge/pyproject.toml`, run `uv lock` there, implement.
- [ ] **Step 4:** run -> PASS
- [ ] **Step 5:** commit `TC9 extra: Phoenix tracing with withheld answers redacted`

### Task 6: Wire the endpoints (`app.py`)

**Files:** Modify `challenge/app.py`, `challenge/Dockerfile:22` (COPY the new modules); Test `tests/test_app_observe.py`

**Interfaces:**
- Consumes: Tasks 1, 2, 3, 5.
- Produces: `classify(result_json: str) -> tuple[str, list[str]]` -> (outcome, sources): parse JSON; `needs_human_reason` starting `Not sent to the model` -> `refused`; any flag containing `withheld by` or reason starting `Blocked by guardrail` -> `withheld`; non-empty `flags` -> `flagged`; `needs_human` -> `declined`; else `answered`. Card responses (`Response`) use the same keys.
- `observe(endpoint: str, question: str, request) -> ContextManager` that times the call, opens `tracing.request_span`, and on exit records one `requestlog` row (outcome from `classify` of the final JSON, or `error` with `type(exc).__name__: msg` truncated to 300 chars, then re-raises). Record failures log a warning only.
- Each endpoint gains a last parameter `request: gr.Request = None` (import `gradio as gr`; `schema.Request` keeps its name). `summarize_research_paper` records once after the final yield; its `question` is `title or document_text[:200]`.
- Startup (module level, before `app` serves): `identity.check_startup()`, `logtail.setup()`, `tracing.setup()`, `requestlog.default().prune(days=90)` in try/except.

- [ ] **Step 1: Failing tests** (`pytest.importorskip("gradio")`; stub `ladder.guarded_answer` and `qa.answer_question` via monkeypatch; temp `REQUEST_DB`, `MEMORY_DB`): `test_classify_each_outcome` (six JSON fixtures -> six outcomes); `test_ask_records_one_row_with_email` (call `app.ask_research_corpus("q", 5, request=FakeRequest({"X-Dev-User-Email": "carla@example.com"}))`, one row, email carla, outcome answered); `test_error_recorded_and_raised`; `test_log_write_failure_keeps_answer` (`REQUEST_DB` is a directory -> answer still returned); `test_stream_records_once_after_last_chunk`; `test_api_info_unchanged` (`fastapi.testclient.TestClient(app.app).get("/gradio_api/info")` -> `ask_research_corpus` parameters are exactly `question`, `k`).
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** run + `tests/test_ladder.py tests/test_agent.py` -> PASS
- [ ] **Step 5:** commit `TC9 extra: every request logged and traced with the user's email`

### Task 7: The monitor page (`monitor.py`, `monitor.html`)

**Files:** Create `challenge/monitor.py`, `challenge/frontend/monitor.html`; Modify `challenge/app.py` (one `monitor.mount(app)` call), `challenge/Dockerfile`; Test `tests/test_monitor.py`

**Interfaces:**
- Consumes: Tasks 1-4, `memory.default()`, `memory.history(paper)`, `memory.open_flags()`, `memory.record_verdict(...)`.
- Produces: `mount(app) -> None` adding:
  - `GET /monitor` (HTML), `GET /monitor/api/status` (`{status, model, version, uptime_s, phoenix_url}` plus `summary(hours=24)`), `GET /monitor/api/requests?email=&outcome=&limit=`, `GET /monitor/api/queue` (open flags, each with `history` for every retrieved paper), `GET /monitor/api/verdicts` (`live_verdicts()`), `GET /monitor/api/logs?errors=0|1` (`lines(limit=200)` or `min_level=WARNING`), `POST /monitor/api/verdict` JSON `{flag_id: int, verdict: str, paper: str|null, note: str}` -> `{ok: true}` or 400 with the `ValueError` text.
  - Auth dependency on every route: `MONITOR_PASSWORD` unset -> 404; Basic auth password compared with `hmac.compare_digest` (username ignored) else 401 with `WWW-Authenticate: Basic realm="monitor"`.
  - Verdict reviewer = `identity.user_email(request.headers)`; in production and `unknown` -> 403. Note capped at 1000 chars. After a verdict, `retrieval.excluded_papers.cache_clear()`.
  - Requests rows carry `trace_url` = `f"{phoenix_url()}/projects"` plus the trace id shown for search (the exact per-trace URL is checked against Phoenix 21 in Task 9 and switched if a stable one exists).
- Page: plain HTML/JS, no CDN; header status line, 24 h counters, recent questions table with user/outcome filters, review queue with Approve/Wrong/Poisoned + note per paper, Live verdicts panel with "Approve (re-include)", errors + log tail. Polls every 15 s; the page carries `?as=` through to the verdict POST as `X-Dev-User-Email`.

- [ ] **Step 1: Failing tests** (`TestClient` on a bare `FastAPI()` with `mount`): `test_unset_password_is_404`; `test_wrong_password_401_right_200`; `test_verdict_uses_header_email_as_reviewer` (then `memory.history(paper)[-1]["reviewer"] == "carla@example.com"`); `test_verdict_refused_without_email_in_production` (403); `test_bad_verdict_is_400`; `test_poisoned_verdict_clears_exclusion_cache`; `test_status_includes_summary`.
- [ ] **Step 2:** run -> FAIL
- [ ] **Step 3:** Implement routes, then the page.
- [ ] **Step 4:** run -> PASS
- [ ] **Step 5:** commit `TC9 extra: password-protected monitor page with review actions`

### Task 8: Local stack, demo traffic, frontend `?as=`

**Files:** Create `09_Infrastructure/challenge/deploy/compose.local.yaml`, `09_Infrastructure/challenge/deploy/seed_demo.py`; Modify `challenge/frontend/index.html:941-942`

**Interfaces:**
- `index.html`: read `new URLSearchParams(location.search).get("as")`; when present pass `{ headers: { "X-Dev-User-Email": as } }` to `Client.connect` (confirm the option name for the `@gradio/client` version the CDN serves; if headers are not supported there, send it as a query parameter the server reads only outside production and note it).
- `compose.local.yaml` (standalone): service `app` built from `../../../01_Product_Engineering/challenge`, `ports: ["127.0.0.1:7860:7860"]`, `env_file: .env`, environment `CORPUS_DIR=/data`, `MEMORY_DB=/state/memory.sqlite`, `REQUEST_DB=/state/requests.sqlite`, `EMBED_API_KEY: ${OPENROUTER_API_KEY:?}`, `APP_ENV=local`, `DEV_USER_EMAIL=dev@example.com`, `PHOENIX_COLLECTOR_ENDPOINT=http://phoenix:6006/v1/traces`, `PHOENIX_PUBLIC_URL=http://localhost:6006`; corpus mount read-only from `${CORPUS_PATH:-../../../use_case/data}`; volume `state:/state`; same hardening as `compose.yaml` (read_only, tmpfs, cap_drop, no-new-privileges, mem_limit 1g). Service `phoenix`: `arizephoenix/phoenix:<pinned 21.x tag>`, `ports: ["127.0.0.1:6006:6006"]`, `PHOENIX_WORKING_DIR=/mnt/data`, `PHOENIX_DEFAULT_RETENTION_POLICY_DAYS=30`, `PHOENIX_ENABLE_AUTH=false`, volume `phoenix:/mnt/data`, `mem_limit: 1g`. `MONITOR_PASSWORD` comes from `.env`.
- `seed_demo.py` (stdlib, like `warmup.py`): base URL arg default `http://localhost:7860`; asks as `carla@example.com` and `marco@example.com` via `X-Dev-User-Email`: two on-topic questions, one off-topic (decline), one that trips the input rail (flagged), and one error that reaches the endpoint (Gradio rejects a wrong-typed `k` before the function runs, so that would leave no row; pick an input the endpoint itself fails on, and if none exists live, say so and rely on the Task 6 unit test). Prints each outcome.

- [ ] **Step 1:** `docker compose -f 09_Infrastructure/challenge/deploy/compose.local.yaml config -q` -> exit 0
- [ ] **Step 2:** `docker compose -f ... up -d --build --wait` -> both healthy; `curl -s localhost:7860/health`, `curl -s -o /dev/null -w "%{http_code}" localhost:6006` -> 200
- [ ] **Step 3:** `python 09_Infrastructure/challenge/deploy/seed_demo.py` -> one line per request with its outcome; answered, declined and flagged all present
- [ ] **Step 4:** commit `TC9 extra: local stack with Phoenix and demo traffic`

### Task 9: End-to-end check, retrieval before/after, docs

**Files:** Create `09_Infrastructure/challenge/deploy/retrieval_check.py`; Modify `use_case/deployment.md`, `09_Infrastructure/challenge/README.md` (append section "Beyond the brief: monitoring and tracing"), `challenge/monitor.py` if a per-trace Phoenix URL is confirmed

**Interfaces:**
- `retrieval_check.py --memory-db <path> [--poison W...]`: with a temp empty `MEMORY_DB`, for each question in `use_case/evals/golden_qa.jsonl` record `retrieval.search(q, k=5)` source ids; with `--poison`, record a poisoned verdict for that paper in the temp db and compare: prints per-case `same` / `lost <paper>` / `CHANGED` and exits 1 on any `CHANGED` (a case whose ids differ other than by losing the poisoned paper's chunks and gaining the next ranks). Embeddings call OpenRouter (query embeddings), no answer model.

- [ ] **Step 1:** `uv run --project 01_Product_Engineering/challenge python 09_Infrastructure/challenge/deploy/retrieval_check.py` -> all 18 `same` vs a fresh run (determinism), exit 0
- [ ] **Step 2:** pick a paper a golden case retrieves; run with `--poison <it>` -> only cases that retrieved it report `lost`, exit 0. Record the output for the owner (owner writes the decisions.md row).
- [ ] **Step 3: Browser walk-through** on the running stack: `/monitor` asks for the password; counters match the seed; filter by marco; click [trace] -> the trace in Phoenix shows user.id and the LiteLLM child spans; Poisoned on a flagged paper with a note -> paper appears in Live verdicts, asking the same question no longer retrieves it; Approve from Live verdicts -> it returns; the withheld case (force with a question that makes the output rail fire, or a unit-level span check if none fires live) shows no answer text in Phoenix.
- [ ] **Step 4:** Write `use_case/deployment.md` "Monitoring" section per the spec's "Before production" (what runs, retention 90/30 days pending DPO, SSO header overwrite check, Phoenix under `/phoenix` with `PHOENIX_HOST_ROOT_PATH`, about 4 GB VM, changes still to make, growth path: separate admin monitoring container, then Grafana/Loki). Append the README extra section: what it is, one command to run it, three URLs, pointer to deployment.md.
- [ ] **Step 5:** Full test run: `uv run --project 01_Product_Engineering/challenge --with pytest python -m pytest tests/test_identity.py tests/test_requestlog.py tests/test_logtail.py tests/test_poison_filter.py tests/test_tracing.py tests/test_app_observe.py tests/test_monitor.py tests/test_ladder.py tests/test_corpus_qa.py -q` -> all pass; `make test` -> no new failures.
- [ ] **Step 6:** commit `TC9 extra: monitoring docs, retrieval before/after check`; push to origin only after the owner says so.
