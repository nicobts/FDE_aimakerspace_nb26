# Deployment: the seven answers

The research digest (`ask_research_corpus`, `summarize_research_paper`) as one container on the customer's
GCP VM, behind Traefik and a Google SSO auth proxy. Manifests: [`09_Infrastructure/challenge/deploy/`](../09_Infrastructure/challenge/deploy/).
*Measured* = on the laptop, 2026-12-14, same image, locked down as in `compose.yaml`.

| # | Question | Answer |
| --- | --- | --- |
| 1 | **What does it need to run?** | 2 CPU, 1 GB memory limit, no GPU. *Measured:* 290 MB idle, 630 MB peak; short CPU bursts on several cores while a question is answered. Image 1.1 GB. Disk: 128 MB corpus index plus the state volume (36 KB today). |
| 2 | **Is it stateless?** | **No.** `memory.sqlite` holds the review queue and the reviewers' verdicts (Week 7): a named volume at `/state`, backed up before each deploy (owner-only, kept 30 days). Everything else is read-only: the root filesystem, and the corpus, mounted from the VM. One replica only, because SQLite has one writer. |
| 3 | **Health endpoint?** | `GET /health` → `{"status": "ok", "model": ...}`. It says the process is up, not that a model answers. The first question after a start loads the models (58 s *measured*), so the deploy job asks one warm-up question (`warmup.py`) before users arrive. |
| 4 | **Where do secrets come from?** | One: the OpenRouter API key, the same key for answers and query embeddings. GitHub repository secret → written by the deploy job into `.env` on the VM (mode 600, not in git, not in the image). The job reaches GCP through workload identity federation, so no service-account key is stored in GitHub. Rotation: by hand, at OpenRouter; then re-run the job. Later: Secret Manager, or the AI gateway holding the key so the app holds none. |
| 5 | **How do you roll back?** | Re-run the deploy workflow with the previous tag: `git checkout`, rebuild on the VM (no registry), restart, warm up. How long that takes on the VM: **not measured yet**; time the first deploy. The state volume is not rolled back (the job copies `memory.sqlite` to a dated backup first), so schema changes to it must stay backward-compatible for one release. |
| 6 | **Traffic shape?** | 5 to 10 researchers (initial rollout). Requests per day: **unknown, to estimate with the R&D lead**. p95 latency 7.2 s, 5 to 7 s typical (*measured*, TC8 latency budget, Sonnet 5). Cost about $7 per 1,000 questions (*estimate*). |
| 7 | **What does it call, and on which hosts?** | **At runtime:** `openrouter.ai` (answers and query embeddings), later replaced by the customer's AI gateway. **In the user's browser:** `cdn.jsdelivr.net` (the frontend loads `@gradio/client`). **At build time, on the VM:** Docker Hub (`python:3.12-slim`), `ghcr.io` (uv), `pypi.org` and `files.pythonhosted.org`, `huggingface.co` (the classifier model, about 90 MB). **Batch, not in this container:** the paper scout calls `api.openalex.org` and the publishers' sites. |

**Found while measuring (2026-12-14):**

- `.env` holds `EMBED_API_KEY=${OPENROUTER_API_KEY}`. Python expands that; `docker run --env-file` does not, so
  every question failed with 401. `compose.yaml` now sets `EMBED_API_KEY` by Compose interpolation.
- A new volume at `/state` belonged to root while the app runs as a non-root user, so the memory silently did
  not open ("memory unavailable") and answers kept working. The Dockerfile now creates `/state` owned by the app user.

## Monitoring (TC9 extra, built and tested on the laptop 2026-12-15; not deployed yet)

How to run it and the short summary: [TC9 EXTRA](../09_Infrastructure/challenge/README.md#extra-monitoring-and-tracing-beyond-the-brief).

**What runs.** `09_Infrastructure/challenge/deploy/compose.local.yaml` starts the app and Phoenix together.

- **`/monitor`**, inside the app and behind a password (`MONITOR_PASSWORD`; the page does not exist without it). It shows:
  - status, model and version;
  - the last 24 hours: questions by outcome, and p95 latency;
  - recent questions per user, with a link to each trace;
  - the review queue, with Approve / Wrong / Poisoned buttons and a note;
  - the live verdicts, where a poisoned paper is approved back in;
  - errors and the last 500 log lines.
- **Request log** in `/state/requests.sqlite`: who asked, what, the outcome (answered, declined, flagged, withheld, refused, error), latency, sources and trace id. It is kept apart from the review memory so the log's growth never touches the queue.
- **Phoenix** (its own container, `arizephoenix/phoenix:version-21.0.0`): one trace per request, with the embedding and model calls inside it. The traces are tagged `user.id` = email and `session.id` = email + day.
  - When the output rail withholds an answer, its text is stripped from the trace before export, and the same happens for an error or an abandoned stream. Only outcomes known to be safe keep the model's text.
- **Verdicts teach the app without touching the prompt.**
  - A *poisoned* verdict removes the paper from retrieval within a minute.
  - A *wrong* verdict keeps the paper and shows the warning, with the note, to the researcher.
  - A later *approval* reverses either.
  - The reviewer is the signed-in email, which closes the Week 7 gap of a typed reviewer name.

**Measured on the laptop (2026-12-15).**

- **Memory:** Phoenix 476 MB, app 296 MB idle.
- **Retrieval check** (`retrieval_check.py`, 18 golden questions):
  - with no verdicts, all 18 retrieve exactly what they did before;
  - with one cited paper poisoned, only q01 changes, and only by losing that paper.
- **Live loop:** poisoning a paper from the page made the next identical question retrieve without it; approving it from Live verdicts put it back.
- **Latency:** Phoenix showed straight away that the query-embedding call was taking 24 to 31 s (OpenRouter, qwen3-embedding) while the answer took 4 to 8 s. A direct call outside the app measured 12.5 s and 3.9 s, so the slowness is on the provider's side, not in the app. The TC8 budget measured that stage at 1.3 s p95: watch it.
- **Cold start:** the first question after a start spends about 55 s outside any traced call, in loading the guardrails. They are not instrumented yet.
- **Review fixes (2026-12-15):**
  - Library loggers stay at WARNING, because NeMo logs the text of an answer at INFO before the output rail can withhold it; only the app's own loggers write INFO to the tail.
  - A streamed request now stays one trace across Gradio's worker threads.
  - An abandoned stream is logged as an error.
  - A Phoenix that is down costs the monitor one short lookup a minute.

**Retention, pending the DPO** (the store holds researchers' emails and questions):

- request log: 90 days, pruned at startup;
- Phoenix: 30 days (`PHOENIX_DEFAULT_RETENTION_POLICY_DAYS`).

Phoenix receives the raw email by design, because the owner chose email as the identity. If the DPO prefers otherwise, send an HMAC of the email as `user.id` and keep the mapping in the app.

**Before production (documented, not built):**

- **SSO header:**
  - confirm which proxy runs behind Traefik (oauth2-proxy expected);
  - its email header must be listed in the forwardAuth middleware's `authResponseHeaders`, so Traefik **overwrites** any copy a browser sends (otherwise anyone can sign verdicts as a colleague);
  - set `USER_EMAIL_HEADER` to that header (`X-Forwarded-Email` for oauth2-proxy);
  - set `APP_ENV=production`: the app then refuses to start if `DEV_USER_EMAIL` is set, and refuses unsigned verdicts. The `?as=` and `DEV_USER_EMAIL` stand-ins work only when `APP_ENV` is `local` or `dev`, so a forgotten variable is safe;
  - verdicts are accepted only as same-origin JSON (a cross-site page cannot reuse the reviewer's login). Behind Traefik over HTTPS, uvicorn must trust the forwarded scheme (`--proxy-headers` with Traefik as the allowed forwarder). Otherwise the page's `https://` Origin will not match and every verdict gets a 403.
- **Phoenix in production:**
  - under a path on the app's host (`PHOENIX_HOST_ROOT_PATH=/phoenix`, two Traefik labels, behind the same SSO middleware), so no new DNS record, certificate or SSO redirect is needed;
  - Phoenix auth on, with a 1 GB memory cap;
  - the VM needs about 4 GB in total (app, Phoenix, Traefik, the proxy). Its size is not confirmed yet; on 2 GB, Phoenix stays on the laptop.
- **Changes still to make then:**
  - Phoenix service and volume in `compose.yaml`;
  - `MONITOR_PASSWORD` and the Phoenix secret written by `deploy.yml` from GitHub secrets;
  - `requests.sqlite` added to the pre-deploy backup.
- **Growth path** (if users or stability demand it):
  1. A **separate admin monitoring container** that reads the same SQLite files read-only. It survives an app crash, at the cost of one more service to secure.
  2. **Grafana with Loki** (and Prometheus) when the platform team wants the app in their existing observability stack, for long-term dashboards and alerting. The review actions stay on `/monitor`.
