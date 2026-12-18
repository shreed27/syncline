"""Background work that survives a restart.

A job is a Firestore document. A worker claims it with a lease and renews the lease while it runs; when the process
dies, the lease runs out and any worker picks the job up again. One job per key runs at a time (a workspace's checks, a
pull request's review). Delivery is at least once, so jobs must be safe to repeat: checks skip flags they already saved,
and audits carry on from the last page they finished.
"""
import os
import re
import threading
import traceback
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

from google.cloud import firestore as gcf

from . import settings
from .core import now_ms
from .firebase import db

# Each deployment has its own queue, so a laptop never takes the hosted server's work, or the other way round.
COLLECTION = "jobs-" + re.sub(r"[^a-z0-9]+", "-", settings.env("JOBS_QUEUE") or settings.APP_URL.split("//")[-1].split("/")[0].lower())
WORKERS = 4
LEASE_MS = 180_000
RENEW_SECONDS = 45
POLL_SECONDS = 60
MAX_ATTEMPTS = 3
ME = f"{os.getpid()}-{uuid.uuid4().hex[:8]}"

HANDLERS: dict[str, Callable[[dict, int], None]] = {}  # kind: fn(payload, attempt)
ON_GIVE_UP: dict[str, Callable[[dict], None]] = {}
_wake = threading.Event()
_stop = threading.Event()
_mine: set[str] = set()
_lock = threading.Lock()
_started = False


def _ref(key: str):
    return db.collection(COLLECTION).document(key.replace("/", "_"))


def enqueue(key: str, kind: str, payload: dict, again: bool = False,
            combine: Callable[[dict, dict], dict] | None = None) -> bool:
    """Add a job. False when one with this key is already waiting or running; `again` then runs it once more after.
    `combine(old, new)` folds the new payload into one already waiting (or into the run-after), so nothing asked for is lost."""
    ref = _ref(key)

    @gcf.transactional
    def run(tx) -> bool:
        cur = ref.get(transaction=tx)
        if cur.exists:
            j = cur.to_dict()
            if j.get("status") == "queued" and combine:
                tx.update(ref, {"payload": combine(j["payload"], payload)})
            elif again and j.get("status") == "running":
                tx.update(ref, {"again": combine(j["again"], payload) if combine and j.get("again") else payload})
            return False
        tx.set(ref, {"kind": kind, "payload": payload, "status": "queued", "attempts": 0, "queuedAt": now_ms(), "notBefore": 0})
        return True
    added = run(db.transaction())
    start()
    _wake.set()
    return added


def _claim(ref) -> dict | None:
    @gcf.transactional
    def run(tx) -> dict | None:
        snap = ref.get(transaction=tx)
        j = snap.to_dict() if snap.exists else None
        now = now_ms()
        if not j or j.get("notBefore", 0) > now or (j["status"] == "running" and j.get("leaseUntil", 0) > now):
            return None
        if j["attempts"] >= MAX_ATTEMPTS:
            tx.delete(ref)
            return {**j, "gaveUp": True}
        j.update(status="running", attempts=j["attempts"] + 1, owner=ME, leaseUntil=now + LEASE_MS)
        tx.set(ref, j)
        return j
    return run(db.transaction())


def _settle(ref, change) -> None:
    """Apply `change(job)` (new fields, or None to delete) if this process still holds the job."""
    @gcf.transactional
    def run(tx) -> None:
        snap = ref.get(transaction=tx)
        j = snap.to_dict() if snap.exists else None
        if j and j.get("owner") == ME:
            new = change(j)
            tx.delete(ref) if new is None else tx.set(ref, {**j, **new})
    run(db.transaction())


def _done(j: dict) -> dict | None:
    if j.get("again"):
        return {"payload": j["again"], "again": None, "status": "queued", "attempts": 0, "owner": None, "leaseUntil": 0}
    return None


def _work(doc_id: str, job: dict) -> None:
    ref = db.collection(COLLECTION).document(doc_id)
    ended = threading.Event()

    def renew() -> None:
        while not ended.wait(RENEW_SECONDS):
            try:
                _settle(ref, lambda j: {"leaseUntil": now_ms() + LEASE_MS})
            except Exception:
                traceback.print_exc()
    threading.Thread(target=renew, daemon=True).start()
    try:
        HANDLERS[job["kind"]](job["payload"], job["attempts"])
        ended.set()
        _settle(ref, _done)
    except Exception:
        traceback.print_exc()
        ended.set()
        wait = 60_000 * 2 ** job["attempts"]
        _settle(ref, lambda j: {"status": "queued", "owner": None, "leaseUntil": 0, "notBefore": now_ms() + wait})
    finally:
        ended.set()
        with _lock:
            _mine.discard(doc_id)
        _wake.set()


def poke(pool: ThreadPoolExecutor | None = None) -> int:
    """Claim what's waiting, up to the number of free workers."""
    taken = 0
    for snap in db.collection(COLLECTION).order_by("queuedAt").limit(100).stream():
        with _lock:
            if len(_mine) >= WORKERS or _stop.is_set():
                break
            if snap.id in _mine or snap.to_dict().get("kind") not in HANDLERS:
                continue
            _mine.add(snap.id)
        job = None
        try:
            job = _claim(snap.reference)
        finally:
            if not job or job.get("gaveUp"):
                with _lock:
                    _mine.discard(snap.id)
        if not job:
            continue
        if job.get("gaveUp"):
            if job["kind"] in ON_GIVE_UP:
                ON_GIVE_UP[job["kind"]](job["payload"])
            continue
        taken += 1
        pool.submit(_work, snap.id, job) if pool else _work(snap.id, job)
    return taken


def start() -> None:
    """Run the worker in this process (once)."""
    global _started
    with _lock:
        if _started or settings.env("ENABLE_WORKER", "1") != "1":
            return
        _started = True
    pool = ThreadPoolExecutor(max_workers=WORKERS, thread_name_prefix="syncline-job")

    def loop() -> None:
        while not _stop.is_set():
            try:
                poke(pool)
            except Exception:
                traceback.print_exc()
            _wake.wait(POLL_SECONDS)
            _wake.clear()
    threading.Thread(target=loop, daemon=True, name="syncline-jobs").start()


def release() -> None:
    """On shutdown: hand back what's running, so the next process starts it at once and it doesn't count as a failure."""
    _stop.set()
    _wake.set()
    with _lock:
        held = list(_mine)
    for doc_id in held:
        try:
            _settle(db.collection(COLLECTION).document(doc_id),
                    lambda j: {"status": "queued", "owner": None, "leaseUntil": 0, "attempts": max(0, j["attempts"] - 1)})
        except Exception:
            traceback.print_exc()
