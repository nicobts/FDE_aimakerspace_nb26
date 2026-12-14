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
