"""Ask the running server one question so the first researcher does not wait for the models to load.

Run inside the container, against the server's own API (a new Python process would warm only itself):
    docker compose exec -T app python - < warmup.py
"""

import json
import time
import urllib.request

BASE = "http://127.0.0.1:7860/gradio_api/call/ask_research_corpus"

started = time.perf_counter()
request = urllib.request.Request(BASE, data=json.dumps({"data": ["What does roasting do to chlorogenic acid?", 5]}).encode(),
                                 headers={"Content-Type": "application/json"})
event_id = json.load(urllib.request.urlopen(request, timeout=30))["event_id"]
# The result arrives as server-sent events; the last "data:" line is the answer or the error.
with urllib.request.urlopen(f"{BASE}/{event_id}", timeout=180) as stream:
    last = [line for line in stream.read().decode().splitlines() if line.startswith("data:")][-1]
if "needs_human" not in last:  # the answer is JSON inside JSON, so its quotes arrive escaped
    raise SystemExit(f"warm-up failed: {last[:300]}")
print(f"warm-up answered in {time.perf_counter() - started:.0f}s")
