"""Shared helpers: plan features, health score, secrets."""
import time

from fastapi import HTTPException

from . import settings, vault
from .firebase import db


def now_ms() -> int:
    return int(time.time() * 1000)


def has(w: dict, feature: str) -> bool:
    plan = w.get("plan", "none")
    active = w.get("planStatus") == "active" or plan == "enterprise"
    return active and feature in settings.PLANS["plans"].get(plan, {}).get("features", [])


def need(w: dict, feature: str) -> None:
    if not has(w, feature):
        label = settings.PLANS["featureLabels"].get(feature, feature)
        raise HTTPException(403, f"{label} isn't on your plan. Upgrade in Billing to use it.")


def paid(w: dict) -> bool:
    return w.get("planStatus") == "active" or w.get("plan") == "enterprise"


def plan_limits(w: dict) -> tuple[float, float]:
    if not paid(w):
        return (0, 0)
    p = settings.PLANS["plans"].get(w.get("plan", "none"), {})
    repos = p.get("repos")
    sites = p.get("docsSites")
    return (float("inf") if repos is None else repos, float("inf") if sites is None else sites)


def ws_ref(ws_id: str):
    return db.collection("workspaces").document(ws_id)


def secrets_ref(ws_id: str):
    return ws_ref(ws_id).collection("private").document("secrets")


def get_secrets(ws_id: str) -> dict:
    snap = secrets_ref(ws_id).get()
    return vault.open_all(ws_id, snap.to_dict() or {}) if snap.exists else {}


def save_secrets(ws_id: str, data: dict) -> None:
    secrets_ref(ws_id).set(vault.seal_all(ws_id, data), merge=True)


WEIGHT = {"high": 6, "medium": 3, "low": 1}


def recompute_health(ws_id: str, pages_checked: int | None = None) -> None:
    """Score from open flags weighted by severity; also refreshes each repo's open-flag count."""
    ref = ws_ref(ws_id)
    w = ref.get().to_dict() or {}
    pages = pages_checked if pages_checked is not None else (w.get("health") or {}).get("pagesChecked", 0)
    open_flags = [f.to_dict() for f in ref.collection("flags").where("status", "in", ["open", "pr_open"]).stream()]
    penalty = sum(WEIGHT.get(f.get("severity"), 1) for f in open_flags)
    score = max(0, round(100 - penalty / max(pages, 20) * 40))
    ref.update({"health": {"score": score, "openFlags": len(open_flags), "pagesChecked": pages, "updatedAt": now_ms()}})
    counts: dict[str, int] = {}
    for f in open_flags:
        counts[f.get("repoId", "")] = counts.get(f.get("repoId", ""), 0) + 1
    for r in ref.collection("repos").stream():
        n = counts.get(r.id, 0)
        if (r.to_dict() or {}).get("openFlags") != n:
            r.reference.update({"openFlags": n})
