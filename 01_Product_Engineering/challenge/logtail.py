"""The last few hundred log lines, kept in memory for the monitor page.

The page does not read Docker's log: that would mean mounting the Docker socket, which is root on the
VM. Lines here are lost on restart by design; the container log keeps the history.
"""

import logging
import sys
import threading
from collections import deque
from datetime import datetime, timezone

FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
# Only the app's own loggers speak at INFO. Libraries stay at WARNING: NeMo logs every colang event at INFO,
# including the text of an answer the output rail is about to withhold, and that must not reach the tail
# or the container log.
APP_LOGGERS = ("app", "ladder", "monitor", "tracing", "retrieval", "requestlog")


class RingHandler(logging.Handler):
    def __init__(self, capacity: int):
        super().__init__()
        self.ring: deque[dict] = deque(maxlen=capacity)
        self._ring_lock = threading.Lock()

    def emit(self, record: logging.LogRecord) -> None:
        line = {"ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="seconds"),
                "level": record.levelname, "levelno": record.levelno, "logger": record.name,
                "message": record.getMessage()}
        with self._ring_lock:
            self.ring.append(line)


_handler: RingHandler | None = None
_stream: logging.Handler | None = None


def setup(*, capacity: int = 500) -> None:
    """Idempotent: one ring and one stderr handler on the root logger, however often it is called."""
    global _handler, _stream
    if _handler is not None:
        return
    root = logging.getLogger()
    _handler = RingHandler(capacity)
    _stream = logging.StreamHandler(sys.stderr)
    _stream.setFormatter(logging.Formatter(FORMAT))
    root.addHandler(_handler)
    root.addHandler(_stream)
    root.setLevel(logging.WARNING)
    for name in APP_LOGGERS:
        logging.getLogger(name).setLevel(logging.INFO)


def lines(*, limit: int = 200, min_level: int = logging.NOTSET) -> list[dict]:
    """Oldest first, like a terminal."""
    if _handler is None:
        return []
    with _handler._ring_lock:
        kept = [line for line in _handler.ring if line["levelno"] >= min_level]
    return [{k: v for k, v in line.items() if k != "levelno"} for line in kept[-limit:]]


def reset() -> None:
    """Remove the handlers again; tests need a clean root logger."""
    global _handler, _stream
    root = logging.getLogger()
    for handler in (_handler, _stream):
        if handler is not None:
            root.removeHandler(handler)
    _handler = _stream = None
