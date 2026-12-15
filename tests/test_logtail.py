"""TC9 extra: the last log lines the monitor page shows, and the ladder writing through logging."""

import logging
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
import logtail  # noqa: E402


@pytest.fixture(autouse=True)
def fresh():
    logtail.reset()
    yield
    logtail.reset()


def test_ring_keeps_last_capacity():
    logtail.setup(capacity=3)
    for i in range(5):
        logging.getLogger("app").info("line %d", i)
    assert [line["message"] for line in logtail.lines()] == ["line 2", "line 3", "line 4"]


def test_min_level_filters_errors():
    logtail.setup()
    logging.getLogger("app").info("fine")
    logging.getLogger("app").warning("bad")
    assert [line["message"] for line in logtail.lines(min_level=logging.WARNING)] == ["bad"]
    assert logtail.lines()[-1]["level"] == "WARNING"


def test_setup_twice_adds_one_handler():
    logtail.setup()
    logtail.setup()
    assert sum(isinstance(h, logtail.RingHandler) for h in logging.getLogger().handlers) == 1


def test_ladder_diagnostics_reach_the_tail():
    pytest.importorskip("nemoguardrails")
    import ladder

    logtail.setup()
    ladder._NoMemory.record_flag(question="q", flags=["x"])
    assert any("review item not written" in line["message"] for line in logtail.lines(min_level=logging.WARNING))


def test_library_info_stays_out_of_the_tail():
    # NeMo logs every colang event at INFO, the bot message text included: a withheld answer would land in
    # the tail (and the container log) before the rail withholds it.
    logtail.setup()
    logging.getLogger("nemoguardrails.colang.v1_0.runtime.runtime").info("Processing event: {'text': 'SENTINEL'}")
    logging.getLogger("LiteLLM").info("SENTINEL in a prompt")
    logging.getLogger("app").info("kept")
    messages = [line["message"] for line in logtail.lines()]
    assert "kept" in messages and not any("SENTINEL" in m for m in messages)
