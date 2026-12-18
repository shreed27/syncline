"""The job queue, on real Firestore in a throwaway collection."""
import threading
import uuid

import pytest

from app import jobs
from app.firebase import db

pytestmark = pytest.mark.live


@pytest.fixture
def queue(monkeypatch):
    monkeypatch.setattr(jobs, "COLLECTION", f"jobs-test-{uuid.uuid4().hex[:10]}")
    monkeypatch.setattr(jobs, "start", lambda: None)
    monkeypatch.setattr(jobs, "_mine", set())
    ran, gave_up = [], []
    monkeypatch.setitem(jobs.HANDLERS, "t", lambda p, n: ran.append((p["x"], n)))
    monkeypatch.setitem(jobs.ON_GIVE_UP, "t", lambda p: gave_up.append(p["x"]))
    yield ran, gave_up
    for d in db.collection(jobs.COLLECTION).stream():
        d.reference.delete()


def doc(key):
    return db.collection(jobs.COLLECTION).document(key).get().to_dict()


def test_one_job_per_key_runs_once(queue):
    assert jobs.enqueue("a", "t", {"x": 1}) and not jobs.enqueue("a", "t", {"x": 2})
    assert jobs.poke() == 1 and queue[0] == [(1, 1)] and doc("a") is None


def test_a_job_whose_process_died_is_picked_up_again(queue):
    jobs.enqueue("a", "t", {"x": 1})
    ref = db.collection(jobs.COLLECTION).document("a")
    ref.update({"status": "running", "attempts": 1, "owner": "dead", "leaseUntil": jobs.now_ms() + 60_000})
    assert jobs.poke() == 0  # still someone's
    ref.update({"leaseUntil": jobs.now_ms() - 1})
    assert jobs.poke() == 1 and queue[0] == [(1, 2)]


def test_failures_wait_and_then_give_up(queue, monkeypatch):
    def boom(p, n):
        raise RuntimeError("no")
    monkeypatch.setitem(jobs.HANDLERS, "t", boom)
    jobs.enqueue("a", "t", {"x": 1})
    jobs.poke()
    assert doc("a")["status"] == "queued" and doc("a")["notBefore"] > jobs.now_ms() and jobs.poke() == 0
    db.collection(jobs.COLLECTION).document("a").update({"notBefore": 0, "attempts": jobs.MAX_ATTEMPTS})
    jobs.poke()
    assert queue[1] == [1] and doc("a") is None


def test_shutdown_hands_the_job_back_and_a_merge_during_a_run_is_run_after(queue, monkeypatch):
    started, finish = threading.Event(), threading.Event()
    monkeypatch.setitem(jobs.HANDLERS, "t", lambda p, n: (queue[0].append(p["x"]), started.set(), finish.wait(10)))
    monkeypatch.setattr(jobs, "_stop", threading.Event())
    jobs.enqueue("a", "t", {"x": 1})
    t = threading.Thread(target=jobs.poke)
    t.start()
    started.wait(20)
    assert not jobs.enqueue("a", "t", {"x": 2}, again=True) and doc("a")["again"] == {"x": 2}
    jobs.release()
    j = doc("a")
    finish.set()
    t.join()
    assert j["status"] == "queued" and j["attempts"] == 0 and doc("a")["status"] == "queued"  # the old process no longer touches it


def test_asks_for_a_waiting_job_are_combined_not_dropped(queue):
    """Merges in two repos while a check waits: both repos get checked, not just the first."""
    both = lambda a, b: {"x": a["x"] + b["x"]}
    assert jobs.enqueue("a", "t", {"x": [1]}, combine=both)
    assert not jobs.enqueue("a", "t", {"x": [2]}, again=True, combine=both)
    assert doc("a")["payload"] == {"x": [1, 2]}
