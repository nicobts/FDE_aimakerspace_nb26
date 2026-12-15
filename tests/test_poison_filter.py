"""TC9 extra: a poisoned verdict takes the paper out of retrieval; an approval puts it back.

The exclusion is decided by the verdict, never by the note's text, so a reviewer's words still never
reach the model (the Week 6 injection path stays closed)."""

import sys
from pathlib import Path

import pytest

pytest.importorskip("rank_bm25")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "01_Product_Engineering" / "challenge"))
import memory  # noqa: E402
import retrieval  # noqa: E402

BAD, GOOD = "W9000000001", "W1234567"
ROWS = [{"id": f"c{i}", "source": BAD if i < 3 else f"W10000{i:02d}", "text": f"t{i}"} for i in range(12)]


class _Corpus:
    chunks = ROWS


@pytest.fixture
def ranked(monkeypatch, tmp_path):
    calls = []

    def ranker(query, n):
        calls.append(n)
        return [(i, 1.0 / (i + 1)) for i in range(min(n, len(_Corpus.chunks)))]

    monkeypatch.setitem(retrieval.RANKERS, "hybrid", ranker)
    monkeypatch.setattr(retrieval, "corpus", lambda: _Corpus())
    monkeypatch.setenv("MEMORY_DB", str(tmp_path / "memory.sqlite"))
    retrieval.excluded_papers.cache_clear()
    yield calls
    retrieval.excluded_papers.cache_clear()


def _verdict(verdict, flag_id=None):
    store = memory.default()
    if flag_id is None:
        flag_id = store.record_flag(question="q", flags=["suspicious"], retrieved=[BAD, GOOD])
    store.record_verdict(flag_id=flag_id, verdict=verdict, paper=BAD, reviewer="r@example.com")
    retrieval.excluded_papers.cache_clear()
    return flag_id


def test_nothing_excluded_is_todays_call(ranked):
    rows = retrieval.search("q", k=5)
    assert ranked == [5]
    assert [r["id"] for r in rows] == ["c0", "c1", "c2", "c3", "c4"]


def test_poisoned_paper_dropped_and_k_kept(ranked):
    _verdict("poisoned")
    rows = retrieval.search("q", k=5)
    assert len(rows) == 5
    assert BAD not in {r["source"] for r in rows}


def test_wrong_verdict_does_not_exclude(ranked):
    _verdict("wrong")
    assert BAD in {r["source"] for r in retrieval.search("q", k=5)}


def test_approval_reincludes(ranked):
    flag_id = _verdict("poisoned")
    _verdict("approved", flag_id=flag_id)
    assert BAD in {r["source"] for r in retrieval.search("q", k=5)}


def test_explicit_exclude_overrides_memory(ranked):
    _verdict("poisoned")
    assert BAD in {r["source"] for r in retrieval.search("q", k=5, exclude=())}


def test_memory_unreadable_excludes_nothing(ranked, monkeypatch, tmp_path):
    folder = tmp_path / "a_directory"
    folder.mkdir()
    monkeypatch.setenv("MEMORY_DB", str(folder))
    retrieval.excluded_papers.cache_clear()
    assert retrieval.excluded_papers() == frozenset()
    assert len(retrieval.search("q", k=5)) == 5


def test_live_verdicts_lists_wrong_and_poisoned_not_approved(ranked):
    store = memory.default()
    _verdict("poisoned")
    assert [v["paper"] for v in store.live_verdicts()] == [BAD]
    assert store.poisoned_papers() == {BAD}
    flag = store.record_flag(question="q2", flags=["x"], retrieved=[BAD])
    store.record_verdict(flag_id=flag, verdict="approved", paper=BAD)
    assert store.live_verdicts() == [] and store.poisoned_papers() == set()


def test_paper_with_many_chunks_still_returns_k(ranked, monkeypatch):
    # One real paper has 55 chunks: a fixed over-fetch per paper would come back short.
    many = [{"id": f"m{i}", "source": BAD if i < 20 else f"W20000{i:02d}", "text": "t"} for i in range(30)]
    monkeypatch.setattr(_Corpus, "chunks", many)
    _verdict("poisoned")
    rows = retrieval.search("q", k=5)
    assert len(rows) == 5 and BAD not in {r["source"] for r in rows}


def test_concurrent_cache_clear_does_not_break_search(ranked, monkeypatch):
    # A verdict clears the cache from another thread; if that lands between storing the papers and reading
    # them back, the search must still get its answer.
    class ClearedRightAfterStore(dict):
        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            self.clear()

    monkeypatch.setattr(retrieval, "_EXCLUDED", ClearedRightAfterStore())
    assert retrieval.excluded_papers() == frozenset()
