"""How often one person, key or address may call the API. Counted in memory: the API runs as one process."""
import threading
import time

from fastapi import HTTPException

# Calls per minute. Anything that starts AI work or contacts another service gets the lower limit.
NORMAL, COSTLY, KEY, BAD_KEYS = 240, 20, 60, 20
COSTLY_ACTIONS = {"runNow", "askFlag", "reviewPr", "draftChangelog", "aiModels", "saveSettings", "coverage", "previewSite", "previewDocs",
                  "openPr", "openPrBatch", "agentTest", "inviteMember", "sendMonthlyReport", "startCheckout", "changePlan", "ticketForFlag"}

_buckets: dict[str, tuple[float, float]] = {}  # who: (calls left, when that was true)
_lock = threading.Lock()


def hit(who: str, per_minute: int) -> None:
    """Count one call. Allows a burst of `per_minute`, refilled steadily; raises 429 past that."""
    now = time.monotonic()
    with _lock:
        left, at = _buckets.get(who, (float(per_minute), now))
        left = min(float(per_minute), left + (now - at) * per_minute / 60)
        if left < 1:
            wait = int((1 - left) * 60 / per_minute) + 1
            raise HTTPException(429, f"Too many requests. Try again in {wait} {'second' if wait == 1 else 'seconds'}.", headers={"Retry-After": str(wait)})
        _buckets[who] = (left - 1, now)
        if len(_buckets) > 20_000:  # anyone idle for a minute is back to a full bucket anyway
            for k in [k for k, (_, t) in _buckets.items() if now - t > 60]:
                del _buckets[k]


def action(uid: str, path: str) -> None:
    name = path.rsplit("/", 1)[-1]
    if name in COSTLY_ACTIONS:
        hit(f"{uid}:{name}", COSTLY)
    hit(uid, NORMAL)
