# Monitoring page, review actions and Phoenix tracing (TC9 last mile)

## Intent

The research digest is about to run on one GCP VM (Docker, Traefik, Google SSO proxy) for 5 to 10
researchers. Before Demo Day and the rehearsal, the owner wants to see what happens in production
without SSH and `docker logs`:

- whether the app is up, which model it runs, how it is doing in the last 24 hours;
- what each person asked, what came back, how long it took, and what failed;
- the inside of any one request (retrieval, guardrails, model call, tokens), in Phoenix;
- the review queue, with reviewers acting from the page so their verdicts teach the app.

**Scope decided 2026-12-15: local only.** This work runs the app, the monitor and Phoenix together on
the owner's laptop. Nothing is deployed now. Everything that depends on the SSO proxy or GCP is
*documented* in `use_case/deployment.md` as pre-production checks (section "Before production" below),
not built: no changes to `compose.yaml`, `deploy.yml` or `main.tf`.

## Goals

1. Every question to `ask_research_corpus` and `ask_research_corpus_agent` (and every card from
   `summarize_research_paper`) is recorded with the user's SSO email, outcome, latency, error and
   trace id.
2. A `/monitor` page, password protected, shows status, 24 h counters, recent questions filterable
   by user and outcome, the open review queue with actions, and the error and log tail.
3. Phoenix receives one trace per request, tagged with the user's email, and the monitor links each
   row to its trace.
4. Reviewers approve, mark wrong or mark poisoned from the page, with a note; the reviewer is the SSO
   email, not a typed name.
5. A poisoned verdict removes the paper from retrieval; a wrong verdict keeps the paper but keeps the
   warning (with the note) on every answer that uses it; a later approval reverses either.
6. A local compose override runs all of it on the laptop; a development-only email stand-in lets the
   rehearsal show two different users.

## Non-goals

- Alerting, paging, uptime monitoring from outside the VM.
- Metrics dashboards over weeks (Grafana-style). See Approaches.
- Per-user rate limits or quotas.
- Editing or deleting request history from the page.

## Anti-goals (would make this a failure even if it works)

- **Reviewer notes reaching the model.** Week 6 closed the injection path; notes stay out of every
  prompt (Week 7 decision). Exclusion is a filter in code, decided by verdict, never by note text.
- **Mounting the Docker socket** into any container to read logs: that is root on the VM.
- **The development email stand-in working in production.** It must refuse to start when the
  production marker is set.
- **Monitoring that can cost a researcher an answer.** A failing log write, a down Phoenix or a full
  disk is logged and ignored; the answer still returns (same rule as `ladder._queue`).
- **Secrets, the withheld text of a blocked answer, or note text in logs or traces.** The output rail
  withholds text for a reason; the request log and the trace store the fact, not the text.

## Constraints

- No new dependencies without the owner's OK. **Approved for this work:** `arize-phoenix-otel` and
  `openinference-instrumentation-litellm` in the app's `pyproject.toml` and image, and the
  `arizephoenix/phoenix` image in compose. Everything else uses the standard library (password check,
  log ring buffer, SQLite).
- The app image stays read-only with `/state` the only writable volume (TC9 compose).
- Public repo: no real hostnames, IPs or emails in committed files; example emails use `example.com`.
- Week 4 eval fingerprint `b459a1f048871586` stays unchanged; the retrieval filter must be a no-op
  when nothing is poisoned.
- Comments explain why; helpers keyword-only.

## Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| 1 | **Monitor inside the app**: `/monitor` routes on the same FastAPI app, request log in `/state`, Phoenix as its own container | One image, one process writing SQLite, reuses `memory.py`; the monitor goes down with the app (Docker restarts both, Phoenix keeps the traces) | **Chosen** |
| 2 | Separate admin monitor container reading the same SQLite read-only | Survives an app crash; a second service to build, deploy and secure, two processes on one SQLite file | Secondary option, the first step if the user base grows or the app becomes unstable |
| 3 | Grafana + Loki (+ Prometheus) | The standard stack, long-term dashboards and alerting; three or more extra services, no review actions | Secondary option for later, when the firm's platform team wants the app in their existing observability stack |

Options 2 and 3 are written into `use_case/deployment.md` as the documented growth path, not dropped.

## Design

### Who is asking

- In production the SSO proxy sets the user's email in a request header. The header name is
  configuration (`USER_EMAIL_HEADER`, default `X-Forwarded-Email` for oauth2-proxy; IAP uses
  `X-Goog-Authenticated-User-Email` with an `accounts.google.com:` prefix to strip).
- Gradio endpoints receive the request by declaring a `gr.Request` parameter; the email is read there.
  The parameter must not change the public API signature (Gradio injects it; verify with the MCP
  schema and `warmup.py`).
- The app must only trust the header because Traefik is the only way in (TC9: internal proxy network,
  no published port). That assumption is written next to the code.
- Local: `DEV_USER_EMAIL` sets a default, and `?as=<email>` on the page URL overrides it per tab
  (the frontend passes it through). Both are ignored, and the app refuses to start, when
  `APP_ENV=production` (set in production later; see "Before production").
- No email at all records `unknown`.

### The request log

- A new table `requests` in its own file `/state/requests.sqlite` (kept apart from the review memory so
  a log that grows never locks or bloats the review queue): `id, ts, email, endpoint, question,
  outcome, latency_ms, sources, error, trace_id, flag_id`.
- `outcome` is one of `answered`, `declined` (needs_human from retrieval), `flagged` (sent to review),
  `withheld` (output rail), `refused` (length or budget), `error`.
- Written by a wrapper around the three endpoints, after the result is known, in a `try` that only
  logs on failure. The withheld answer text is never stored; the question is (reviewers need it).
- Retention *(my call, pending the DPO who owns retention per Week 7)*: `requests.sqlite` rows older
  than 90 days are deleted on startup; Phoenix traces kept 30 days (its retention setting). The
  deploy backup covers `requests.sqlite` alongside `memory.sqlite`; Phoenix's volume is not backed up
  (traces are diagnostic, losing them costs nothing the request log does not keep).
- When `APP_ENV=production`, a verdict with no SSO email is refused (403), never recorded as
  `unknown` *(my call; the check is a few lines, kept so the code is ready)*.

### The log tail

- A `logging` handler keeps the last 500 formatted lines in memory (a `deque`), and the app's existing
  `print(..., file=sys.stderr)` diagnostics go through `logging` as well so they appear in both the
  container log and the tail. Lines at WARNING and above are the "errors" panel.
- Lost on restart by design; the container log (json-file, 10m x 5) keeps the history.

### The page

```
Research digest monitor                       [status: OK · model: sonnet-5 · up 3h]
─ Last 24 h:  42 questions · 38 answered · 3 declined · 1 error · p95 6.8 s
─ Recent questions   (filter: user ▾  outcome ▾)
  10:42  carla@…   "Cold brew and caffeine?"      answered  5.9 s  2 sources  [trace ↗]
  10:40  marco@…   "VPN on laptops?"              declined  0.7 s             [trace ↗]
  10:31  carla@…   "Darker roast acrylamide?"     ERROR     timeout           [log ↗]
─ Review queue (3 open)   question · flags · papers read · [Approve] [Wrong] [Poisoned] + note
─ Errors and log tail (last 200 lines)
```

- Served at `/monitor` as plain HTML from the app (no build step, same style as `frontend/index.html`),
  with a small JSON API under `/monitor/api/...` the page polls every 15 s.
- Password: HTTP Basic, username ignored, password from `MONITOR_PASSWORD` compared with
  `hmac.compare_digest`. If the variable is unset the monitor returns 404 (off, not open).
  In production it sits behind SSO as well, so it is two locks.
- Review actions POST to `/monitor/api/verdict` with `flag_id, verdict, paper, note`; the reviewer is
  the request's SSO email (`dev` stand-in locally). Calls `memory.record_verdict`. The page shows the
  paper's verdict history (`memory.history`) before the reviewer clicks.
- `[trace ↗]` opens the request's trace in Phoenix (URL built from `PHOENIX_PUBLIC_URL` and the trace
  id). *(Builder: confirm Phoenix's trace URL format for the pinned version.)*

### Phoenix

- `arizephoenix/phoenix` container, pinned by version, its data on a named volume, published on
  `127.0.0.1:6006`.
- App side: `phoenix.otel.register(project_name="research-digest", endpoint=...)` at startup when
  `PHOENIX_COLLECTOR_ENDPOINT` is set, plus the LiteLLM instrumentor (a span per model and embedding
  call). Unset means no tracing, no error.
- One root span per request named after the endpoint, with attributes `user.id` (email),
  `session.id` (email + day, so Phoenix's session view groups one person's day), `input.value`
  (question), `output.value` (answer, or the outcome when withheld), outcome, latency. Child spans for
  input rails, retrieval (ids and scores), the answer, memory apply and output rail.
  The trace id goes into the request log row.
- Phoenix's own auth: off locally (bound to 127.0.0.1); production auth is in "Before production".
- Phoenix is outbound-only from the app: if it is down, spans are dropped by the batch exporter and the
  answer is unaffected.
- **Withheld answers never reach Phoenix** *(my call)*. The LiteLLM instrumentor records the model's
  reply on its span before the output rail runs, so a plain setup would put the withheld text in the
  trace. A small span processor in front of the batch exporter holds a request's spans until its root
  span ends; if the outcome is `withheld`, it strips `output.value` and the LLM output-message
  attributes from every span of that trace before export. All other traces keep the full detail.
  Tested with a forced output-rail block.

### Learning from verdicts (C + A)

- `retrieval.search` drops chunks whose source paper has a live `poisoned` verdict, over-fetching so the
  caller still gets `k` results. The set of poisoned ids is read from memory with a short cache
  (60 s) so a verdict takes effect within a minute without a query per search. Memory unreadable
  means nothing is excluded and a warning is logged (noisier, never quieter, same as `_remembered`).
- `wrong` and `approved` keep today's Week 7 behaviour in `memory.apply`: the warning with the note
  is shown to the researcher, not to the model.
- An `approved` verdict on a poisoned paper supersedes it and the paper returns to search (the
  existing one-live-verdict rule). A poisoned paper never appears in a new flag again, so the page has a
  **Live verdicts** panel (every paper with a live wrong/poisoned verdict, its note, reviewer, date)
  where a reviewer re-verdicts against the original flag, which `record_verdict` already accepts
  *(my call; no change to memory.py's rules)*.
- The filter lives inside `retrieval.search` (every caller, the agent path included) and reads the
  store named by `MEMORY_DB`. The eval runs with `MEMORY_DB` pointed at an empty temporary file, so
  leftover TC7 verdicts on the laptop never leak into a measurement *(my call)*.
- Measurement *(my call)*: model scores already vary 0.67-0.78 between identical runs (decisions.md),
  so the gate is retrieval-only and needs no model calls: for all 18 golden questions the retrieved ids
  with an empty memory equal today's, and with one poisoned paper only the cases that retrieved it
  change, and only by losing that paper. One full eval run with the paper poisoned is reported
  alongside for context. Results recorded in `use_case/decisions.md` by the owner.

### Local run

- A standalone `09_Infrastructure/challenge/deploy/compose.local.yaml` (not an override of the
  production file, so no Traefik, SSO or external network to work around): the app built from the same
  Dockerfile on `localhost:7860`, Phoenix on `localhost:6006` with a named volume, Phoenix's own auth
  off (laptop only, bound to 127.0.0.1), app env `DEV_USER_EMAIL=dev@example.com`,
  `PHOENIX_COLLECTOR_ENDPOINT` pointing at the Phoenix container, `MONITOR_PASSWORD` from `.env`.
  One command: `docker compose -f compose.local.yaml up --build`.
- Three tabs: the app, `/monitor`, Phoenix. A short script asks a handful of questions as two users
  (`carla@example.com`, `marco@example.com`), including one decline, one flagged and one forced error,
  so the rehearsal has data.

### Before production (documented only, not built)

A new **Monitoring** section in `use_case/deployment.md` records:

- What runs: the page, the request log, Phoenix, retention, and the growth path: a separate admin
  monitoring container (option 2), then Grafana/Loki (option 3) when the platform team wants the app in
  their existing stack.
- Pre-launch checks for the SSO proxy: which proxy runs behind Traefik; the email header must be in
  forwardAuth `authResponseHeaders` so Traefik **overwrites** any copy the browser sends (otherwise a
  user can forge it); `USER_EMAIL_HEADER` set to that header; `APP_ENV=production` set.
- Phoenix in production: proposed under a path on the app host (`/phoenix`, no new DNS, certificate or
  SSO redirect) behind the same SSO middleware, 1 GB memory cap; needs a VM with about 4 GB, otherwise
  Phoenix stays on the laptop. VM size not yet confirmed.
- Changes still to make then: Phoenix service and volume in `compose.yaml`, `MONITOR_PASSWORD` and the
  Phoenix secret written by `deploy.yml`, `requests.sqlite` added to the backup.

## Testing

- Unit: header parsing (oauth2-proxy and IAP forms, missing header, production refusing the stand-in),
  password check (unset = 404, wrong = 401), request-log write failure not affecting the answer,
  poisoned filter (excluded, over-fetch returns k, approval re-includes, memory unreadable excludes
  nothing), verdict endpoint uses the SSO email.
- Eval: fingerprint and score unchanged with no verdicts.
- Local end to end: compose up, the seeding script, then check each panel, one verdict from the page,
  the same question again shows the paper gone, and the trace link opens the right trace in Phoenix.

## Left to the builder

- Exact Phoenix version and trace URL format (check docs for the pinned version).
- Page styling, polling interval details, table pagination.
- Retention number (90 days proposed).
- How `?as=` travels from the page to the API (header or extra field), as long as production ignores it.
