"""Syncline API. The dashboard reads Firestore directly; every write goes through here."""
import hmac
import re
import time
import traceback
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, Body, Depends, FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from google.cloud import firestore as gcf

from . import ai, ask, dodo, drift, github, integrations, jobs, providers, reports, settings, webdocs
from .core import get_secrets, has, need, paid, plan_limits, recompute_health, save_secrets, ws_ref
from .firebase import User, current_user, db, workspace_for

app = FastAPI(title="Syncline API")
app.include_router(ask.router)


@app.on_event("startup")
def _startup():
    if settings.env("ENABLE_SCHEDULER", "1") == "1":
        drift.start_scheduler()
    jobs.start()


@app.on_event("shutdown")
def _shutdown():
    jobs.release()


app.add_middleware(CORSMiddleware, allow_origins=settings.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(HTTPException)
async def http_error(_req, exc: HTTPException):
    # The dashboard shows `error` to the user.
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code, headers=exc.headers)


@app.exception_handler(RequestValidationError)
async def bad_input(_req, _exc):
    return JSONResponse({"error": "Some of those details aren't valid."}, status_code=422)


def now_ms() -> int:
    return int(time.time() * 1000)


@app.get("/health")
def health():
    return {"ok": True, "dodo": settings.DODO_ENV, "payments": bool(settings.DODO_API_KEY)}


# ---------- Accounts ----------

@app.post("/api/bootstrap")
def bootstrap(user: User = Depends(current_user)):
    """First sign-in creates the user and their workspace. Later sign-ins return the existing one."""
    user_ref = db.collection("users").document(user.uid)
    _accept_invite(user, user_ref)

    @gcf.transactional
    def run(tx):
        snap = user_ref.get(transaction=tx)
        ids = (snap.to_dict() or {}).get("workspaceIds", []) if snap.exists else []
        if ids:
            return ids[0]
        ws_ref = db.collection("workspaces").document()
        first = (user.name or user.email.split("@")[0] or "My").split()[0]
        tx.set(ws_ref, {
            "name": f"{first}'s workspace",
            "ownerUid": user.uid,
            "members": {user.uid: "owner"},
            "plan": "none",
            "planStatus": "none",
            "docsSites": [],
            "settings": {"checkHour": 7, "timeZone": "UTC", "digestEmails": [user.email] if user.email else [], "slackConnected": False, "ticketsAuto": False},
            "createdAt": now_ms(),
        })
        doc = {"email": user.email, "name": user.name, "workspaceIds": [ws_ref.id], "createdAt": now_ms()}
        if user.picture:
            doc["photoURL"] = user.picture
        tx.set(user_ref, doc)
        return ws_ref.id

    return {"workspaceId": run(db.transaction())}


def _accept_invite(user: User, user_ref) -> None:
    """Someone invited this email: join their workspace (it becomes the one the dashboard opens)."""
    if not user.email:
        return
    inv_ref = db.collection("invites").document(user.email.lower())
    inv = inv_ref.get()
    if not inv.exists:
        return
    data = inv.to_dict()
    ws = db.collection("workspaces").document(data["workspaceId"])
    if ws.get().exists:
        ws.update({f"members.{user.uid}": data.get("role", "member")})
        snap = user_ref.get()
        ids = [i for i in ((snap.to_dict() or {}).get("workspaceIds", []) if snap.exists else []) if i != ws.id]
        doc = {"email": user.email, "name": user.name, "workspaceIds": [ws.id] + ids}
        if not snap.exists:
            doc["createdAt"] = now_ms()
        user_ref.set(doc, merge=True)
    inv_ref.delete()


# ---------- Billing (Dodo Payments) ----------

def apply_subscription(sub: dict, workspace_id: str | None = None) -> str:
    """Copy a Dodo subscription's state onto its workspace. Returns the workspace id."""
    meta = sub.get("metadata") or {}
    ws_id = workspace_id or meta.get("workspaceId")
    if not ws_id:
        raise HTTPException(400, "Subscription isn't linked to a workspace.")
    if workspace_id and meta.get("workspaceId") and meta["workspaceId"] != workspace_id:
        raise HTTPException(403, "This payment belongs to another workspace.")
    plan = settings.PLAN_FOR_PRODUCT.get(sub.get("product_id", "")) or meta.get("plan")
    status = {
        "active": "active",
        "on_hold": "past_due", "past_due": "past_due", "failed": "past_due", "paused": "past_due",
        "cancelled": "cancelled", "expired": "cancelled",
    }.get(sub.get("status", ""))
    if not status:  # pending: payment not finished yet
        return ws_id
    update = {"planStatus": status, "subscriptionId": sub.get("subscription_id")}
    if plan in settings.PAID_PLANS:
        update["plan"] = plan
        ws_snap = db.collection("workspaces").document(ws_id).get()
        if ((ws_snap.to_dict() or {}).get("pendingPlan") or {}).get("plan") == plan:
            update["pendingPlan"] = gcf.DELETE_FIELD
    period_end = dodo.to_ms(sub.get("next_billing_date"))
    if period_end:
        update["periodEnd"] = period_end
    db.collection("workspaces").document(ws_id).update(update)
    return ws_id


@app.post("/api/startCheckout")
def start_checkout(body: dict = Body(...), user: User = Depends(current_user)):
    plan = body.get("plan")
    if plan not in settings.PAID_PLANS:
        raise HTTPException(400, "Pick Starter, Team or Business.")
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id, roles=("owner", "admin"))
    if w.get("planStatus") == "active" and w.get("subscriptionId"):
        return change_plan(body, user)
    url = dodo.create_checkout(plan=plan, workspace_id=ws_id, uid=user.uid, email=user.email, name=user.name)
    return {"checkoutUrl": url}


PLAN_ORDER = {"starter": 1, "team": 2, "business": 3}


@app.post("/api/changePlan")
def change_plan(body: dict = Body(...), user: User = Depends(current_user)):
    """Switch an active subscription. Upgrades apply now (difference for the rest of the cycle); downgrades at renewal."""
    plan = body.get("plan")
    if plan not in settings.PAID_PLANS:
        raise HTTPException(400, "Pick Starter, Team or Business.")
    ref, w = workspace_for(user, body.get("workspaceId", ""), roles=("owner", "admin"))
    if not (w.get("planStatus") == "active" and w.get("subscriptionId")):
        raise HTTPException(400, "Choose a plan first.")
    current = w.get("plan")
    pending = (w.get("pendingPlan") or {}).get("plan")
    if plan == current and not pending:
        raise HTTPException(400, "You're already on this plan.")
    product = settings.PRODUCT_FOR_PLAN.get(plan)
    if not product:
        raise HTTPException(503, f"No Dodo product is set for the {plan} plan.")
    upgrade = PLAN_ORDER.get(plan, 0) > PLAN_ORDER.get(current, 0)
    if plan == current:  # undo a scheduled downgrade by "changing" back to the current plan at renewal
        upgrade = False
    dodo.change_plan(w["subscriptionId"], product, upgrade, cancel_scheduled=bool(pending))
    if upgrade:
        # Off-session charge settles within seconds; read the subscription back to confirm the switch.
        for _ in range(5):
            sub = dodo.get_subscription(w["subscriptionId"])
            if settings.PLAN_FOR_PRODUCT.get(sub.get("product_id", "")) == plan:
                apply_subscription(sub, ref.id)
                ref.update({"pendingPlan": gcf.DELETE_FIELD})
                return {"changed": True, "plan": plan}
            time.sleep(2)
        return {"changed": False, "processing": True, "plan": plan}
    if plan == current:
        ref.update({"pendingPlan": gcf.DELETE_FIELD})
        return {"changed": True, "plan": plan}
    ref.update({"pendingPlan": {"plan": plan, "at": w.get("periodEnd")}})
    return {"scheduled": True, "plan": plan, "at": w.get("periodEnd")}


@app.post("/api/confirmCheckout")
def confirm_checkout(body: dict = Body(...), user: User = Depends(current_user)):
    """Called when Dodo sends the buyer back, so the plan switches on even before the webhook lands."""
    ws_id = body.get("workspaceId", "")
    workspace_for(user, ws_id)
    sub_id = body.get("subscriptionId")
    if not sub_id:
        raise HTTPException(400, "Missing subscription.")
    sub = dodo.get_subscription(sub_id)
    apply_subscription(sub, ws_id)
    return {"status": sub.get("status")}


@app.post("/api/cancelPlan")
def cancel_plan(body: dict = Body(...), user: User = Depends(current_user)):
    ref, w = workspace_for(user, body.get("workspaceId", ""), roles=("owner", "admin"))
    sub_id = w.get("subscriptionId")
    if not sub_id:
        raise HTTPException(400, "There's no active plan to cancel.")
    sub = dodo.cancel_at_period_end(sub_id)
    until = dodo.to_ms(sub.get("next_billing_date")) or w.get("periodEnd")
    return {"ok": True, "until": until}


@app.post("/webhooks/dodo")
async def dodo_webhook(request: Request):
    raw = await request.body()
    dodo.verify_webhook(raw, request.headers)
    event = await request.json()
    kind: str = event.get("type", "")
    data = event.get("data") or {}
    if kind.startswith("subscription.") and data.get("subscription_id"):
        # Re-read from Dodo so we always store the current state, whatever order events arrive in.
        sub = dodo.get_subscription(data["subscription_id"])
        try:
            apply_subscription(sub)
        except HTTPException as e:
            print("webhook skipped:", kind, e.detail)
    return {"received": True}


# ---------- GitHub ----------

def _admin(user: User, body: dict):
    return workspace_for(user, body.get("workspaceId", ""), roles=("owner", "admin"))


def _active(w: dict):
    if not (w.get("planStatus") == "active" or w.get("plan") == "enterprise"):
        raise HTTPException(402, "Choose a plan first.")


@app.post("/api/linkGithub")
def link_github(body: dict = Body(...), user: User = Depends(current_user)):
    ref, w = _admin(user, body)
    installation_id = int(body.get("installationId") or 0)
    installs = github.user_installations(str(body.get("code", "")))
    match = next((i for i in installs if i["id"] == installation_id), None)
    if not match:
        raise HTTPException(403, "Your GitHub account can't access that installation.")
    ref.update({"githubInstallationId": installation_id, "githubAccount": match["account"]["login"]})
    return {"ok": True}


def _installation_repos(w: dict) -> list[dict]:
    if not w.get("githubInstallationId"):
        raise HTTPException(400, "Connect GitHub first.")
    with github.Gh(w["githubInstallationId"]) as gh:
        items = gh.paginate("/installation/repositories", key="repositories")
    return [{"id": str(r["id"]), "fullName": r["full_name"], "defaultBranch": r["default_branch"], "private": r["private"]} for r in items]


@app.post("/api/previewDocs")
def preview_docs(body: dict = Body(...), user: User = Depends(current_user)):
    """Which docs pages Syncline would read in a repo: {pages, sample, folder}. Without `path`, it suggests the folder."""
    _ref, w = _admin(user, body)
    repo = str(body.get("repo") or "")
    if repo not in {r["fullName"] for r in _installation_repos(w)}:
        raise HTTPException(400, f"Syncline can't see {repo}. Give the GitHub app access to it.")
    with github.Gh(w["githubInstallationId"]) as gh:
        info = gh.get(f"/repos/{repo}") or {}
        tree = (gh.get(f"/repos/{repo}/git/trees/{info.get('default_branch', 'main')}", recursive=1) or {}).get("tree", [])
    folder = str(body["path"]).strip().strip("/") if body.get("path") is not None else drift.suggest_docs_folder(tree)
    pages = drift.doc_pages(tree, folder)
    return {"folder": folder, "pages": len(pages), "sample": sorted(pages, key=lambda p: (p.count("/"), p))[:6]}


@app.post("/api/listRepos")
def list_repos(body: dict = Body(...), user: User = Depends(current_user)):
    _ref, w = workspace_for(user, body.get("workspaceId", ""))
    return {"repos": sorted(_installation_repos(w), key=lambda r: r["fullName"].lower())}


@app.post("/api/saveSetup")
def save_setup(body: dict = Body(...), user: User = Depends(current_user)):
    ref, w = _admin(user, body)
    if not paid(w):
        raise HTTPException(402, "Choose a plan first.")
    max_repos, max_sites = plan_limits(w)
    plan_name = settings.PLANS["plans"][w["plan"]]["name"]
    chosen, sites = body.get("repos") or [], body.get("docsSites") or []
    if not sites:
        raise HTTPException(400, "Tell Syncline where your docs are.")
    # Docs kept inside a watched code repo aren't a separate docs site, so they don't count toward the plan's sites.
    chosen_names = {str(r.get("fullName")) for r in chosen}
    if len([s for s in sites if s.get("repo") not in chosen_names]) > max_sites:
        raise HTTPException(400, f"{plan_name} includes {int(max_sites)} docs {'site' if max_sites == 1 else 'sites'}.")
    if len(chosen) > max_repos:
        raise HTTPException(400, f"{plan_name} includes {int(max_repos)} product repos. Upgrade to add more.")
    available = {r["id"]: r for r in _installation_repos(w)}
    by_name = {r["fullName"]: r for r in available.values()}
    clean_sites = []
    for s in sites:
        if not s.get("repo"):  # a published docs site, read by URL
            base = webdocs.normalize(str(s.get("baseUrl") or ""))
            clean_sites.append({"id": str(s.get("id") or f"site-{len(clean_sites) + 1}")[:40], "repo": "", "branch": "", "path": "", "baseUrl": base})
            continue
        repo = by_name.get(s.get("repo"))
        if not repo:
            raise HTTPException(400, f"Syncline can't see {s.get('repo')}. Give the GitHub app access to it.")
        path = str(s.get("path") or "").strip().strip("/")
        if ".." in path:
            raise HTTPException(400, "The docs folder can't contain '..'.")
        base = str(s.get("baseUrl") or "").strip()
        if base and not re.match(r"^https?://", base):
            raise HTTPException(400, "The public URL should start with https://")
        clean_sites.append({"id": str(s.get("id") or f"site-{len(clean_sites) + 1}")[:40], "repo": repo["fullName"], "branch": str(s.get("branch") or repo["defaultBranch"]), "path": path, "baseUrl": base})
    site_ids = {s["id"] for s in clean_sites}
    # A repo whose docs moved is re-read from scratch: commits already "checked" against the wrong docs weren't really checked.
    old_sites = {s["id"]: (s.get("repo"), s.get("branch"), s.get("path"), "" if s.get("repo") else s.get("baseUrl")) for s in w.get("docsSites") or []}
    new_sites = {s["id"]: (s["repo"], s["branch"], s["path"], "" if s["repo"] else s["baseUrl"]) for s in clean_sites}
    keep = set()
    batch = db.batch()
    for r in chosen:
        info = available.get(str(r.get("id")))
        if not info:
            raise HTTPException(400, f"Syncline can't see {r.get('fullName')}. Give the GitHub app access to it.")
        keep.add(info["id"])
        site_id = r.get("docsSiteId") if r.get("docsSiteId") in site_ids else clean_sites[0]["id"]
        repo_ref = ref.collection("repos").document(info["id"])
        prev = (repo_ref.get().to_dict() or {})
        moved = old_sites.get(prev.get("docsSiteId")) != new_sites[site_id]
        batch.set(repo_ref, {
            "fullName": info["fullName"], "defaultBranch": info["defaultBranch"], "enabled": True, "docsSiteId": site_id,
            **({"lastCheckedSha": gcf.DELETE_FIELD} if moved else {}),
        }, merge=True)
    for d in ref.collection("repos").where("enabled", "==", True).stream():
        if d.id not in keep:
            batch.update(d.reference, {"enabled": False})
    batch.update(ref, {"docsSites": clean_sites})
    batch.commit()
    for d in ref.collection("repos").where("enabled", "==", True).stream():
        if "openFlags" not in (d.to_dict() or {}):
            d.reference.update({"openFlags": 0})
    return {"ok": True}


@app.post("/api/saveProducts")
def save_products(body: dict = Body(...), user: User = Depends(current_user)):
    """Configure product boundaries over already connected repos and docs sites.

    This is separate from repo connection so one product can own several repos and one docs
    repository can expose country-specific surfaces without duplicating the product itself.
    """
    ref, _w = _admin(user, body)
    products = body.get("products")
    if not isinstance(products, list) or len(products) > 100:
        raise HTTPException(400, "Send up to 100 products.")
    repos = {d.id: d.to_dict() or {} for d in ref.collection("repos").where("enabled", "==", True).stream()}
    sites = {s.get("id") for s in (ref.get().to_dict() or {}).get("docsSites", [])}
    seen: set[str] = set()
    assigned_repos: set[str] = set()
    cleaned = []
    for raw in products:
        if not isinstance(raw, dict):
            raise HTTPException(400, "Each product needs a name and repository mapping.")
        pid = re.sub(r"[^a-z0-9-]", "-", str(raw.get("id") or "").lower()).strip("-")[:60]
        name = str(raw.get("name") or "").strip()[:100]
        if not pid or not name or pid in seen:
            raise HTTPException(400, "Product ids must be unique, and every product needs a name.")
        seen.add(pid)
        raw_repo_ids = raw.get("repoIds") or []
        if not isinstance(raw_repo_ids, list):
            raise HTTPException(400, f"{name} repository ids must be a list.")
        repo_ids = list(dict.fromkeys(str(x) for x in raw_repo_ids))
        if not repo_ids or any(rid not in repos for rid in repo_ids):
            raise HTTPException(400, f"{name} must map to at least one enabled product repository.")
        if assigned_repos.intersection(repo_ids):
            raise HTTPException(400, "Each repository can belong to only one product.")
        assigned_repos.update(repo_ids)
        surfaces = raw.get("docSurfaces") or []
        if not isinstance(surfaces, list) or not surfaces or len(surfaces) > 10:
            raise HTTPException(400, f"{name} must map to between 1 and 10 documentation surfaces.")
        clean_surfaces = []
        for surface in surfaces:
            if not isinstance(surface, dict) or str(surface.get("docsSiteId") or "") not in sites:
                raise HTTPException(400, f"{name} references a docs site that is not configured.")
            country = str(surface.get("country") or "shared").strip().lower()
            if country != "shared" and not re.fullmatch(r"[a-z]{2}(-[a-z0-9]{2,8})?", country):
                raise HTTPException(400, f"{country} is not a valid country or locale key.")
            path_prefix = str(surface.get("pathPrefix") or "").strip().strip("/")
            if ".." in path_prefix.split("/") or len(path_prefix) > 300:
                raise HTTPException(400, "A docs country path must be a safe folder path under the configured docs site.")
            if country != "shared" and not path_prefix:
                raise HTTPException(400, f"{name} needs a docs path prefix for the {country} surface.")
            content_scope = surface.get("contentScope", "all")
            if content_scope not in ("all", "guides", "api_reference", "generated_api"):
                raise HTTPException(400, "Pick a supported docs content scope.")
            content_paths = surface.get("contentPaths") or []
            if not isinstance(content_paths, list):
                raise HTTPException(400, "Documentation content paths must be a list.")
            content_paths = list(dict.fromkeys(str(x).strip().strip("/") for x in content_paths if str(x).strip()))[:30]
            if any(".." in x.split("/") or len(x) > 300 for x in content_paths):
                raise HTTPException(400, "A content path must be a safe folder path.")
            if content_scope != "all" and not content_paths:
                raise HTTPException(400, f"{name} needs explicit content paths for the {content_scope} scope.")
            visibility = surface.get("apiVisibility", {}) or {}
            if not isinstance(visibility, dict):
                raise HTTPException(400, "API visibility settings must be an object.")
            mode = visibility.get("mode", "review_required")
            if mode not in ("allowlist", "denylist", "review_required"):
                raise HTTPException(400, "API visibility mode must be allowlist, denylist, or review_required.")
            def values(field: str, limit: int, count: int) -> list[str]:
                value = visibility.get(field) or []
                if not isinstance(value, list):
                    raise HTTPException(400, f"{field} must be a list.")
                return list(dict.fromkeys(str(x).strip()[:limit] for x in value if str(x).strip()))[:count]
            clean_surfaces.append({
                "docsSiteId": str(surface["docsSiteId"]), "country": country,
                "pathPrefix": path_prefix, "contentPaths": content_paths,
                "contentScope": content_scope,
                "apiVisibility": {"mode": mode,
                                  "includeTags": values("includeTags", 80, 50),
                                  "excludeTags": values("excludeTags", 80, 50),
                                  "includePaths": values("includePaths", 200, 100),
                                  "excludePaths": values("excludePaths", 200, 100)},
            })
        scoped_surfaces = clean_surfaces
        for i, left in enumerate(scoped_surfaces):
            for right in scoped_surfaces[i + 1:]:
                if left["docsSiteId"] != right["docsSiteId"]:
                    continue
                a, b = left["pathPrefix"], right["pathPrefix"]
                overlap = not a or not b or a == b or a.startswith(b + "/") or b.startswith(a + "/")
                same_country = left["country"] == right["country"]
                shared_fallback = ((left["country"] == "shared" and not a and left["contentScope"] == "all" and not left["contentPaths"])
                                   or (right["country"] == "shared" and not b and right["contentScope"] == "all" and not right["contentPaths"]))
                same_content = left["contentScope"] == "all" or right["contentScope"] == "all" or any(
                    x == y or x.startswith(y + "/") or y.startswith(x + "/")
                    for x in left["contentPaths"] for y in right["contentPaths"]
                )
                if overlap and not (shared_fallback and not same_country) and (not same_country or same_content):
                    raise HTTPException(400, f"{name} has overlapping country docs folders: {a} and {b}.")
        cleaned.append({"id": pid, "name": name, "repoIds": repo_ids, "docSurfaces": clean_surfaces,
                        "enabled": bool(raw.get("enabled", True)), "updatedAt": now_ms()})

    batch = db.batch()
    collection = ref.collection("products")
    for item in cleaned:
        batch.set(collection.document(item["id"]), item)
    for old in collection.stream():
        if old.id not in seen:
            batch.update(old.reference, {"enabled": False, "updatedAt": now_ms()})
    batch.commit()
    return {"ok": True, "products": len(cleaned)}


# ---------- Checks and flags ----------

@app.post("/api/runNow")
def run_now(body: dict = Body(...), user: User = Depends(current_user)):
    _ref, w = workspace_for(user, body.get("workspaceId", ""))
    need(w, "dailyCheck")
    if not w.get("githubInstallationId") or not w.get("docsSites"):
        raise HTTPException(400, "Finish setup first: connect GitHub and pick your repos.")
    if not drift.queue_check(body["workspaceId"], "audit" if body.get("mode") == "audit" else "manual"):
        raise HTTPException(409, "A check is already running.")
    return {"queued": True}


def _flag(ws_id: str, flag_id: str):
    ref = ws_ref(ws_id).collection("flags").document(str(flag_id or "x"))
    snap = ref.get()
    if not snap.exists:
        raise HTTPException(404, "That flag doesn't exist anymore.")
    return ref, snap.to_dict()


@app.post("/api/openPr")
def open_pr(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    need(w, "fixPrs")
    ref, f = _flag(ws_id, body.get("flagId"))
    if f.get("status") != "open":
        raise HTTPException(400, "This flag already has a pull request or was closed.")
    pr = drift.open_fix_pr(w, ws_id, ref.id, f)
    ref.update({**pr, "status": "pr_open", "updatedAt": now_ms()})
    recompute_health(ws_id)
    return {"ok": True, **pr}


@app.post("/api/setFlagStatus")
def set_flag_status(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    workspace_for(user, ws_id)
    status = body.get("status")
    if status not in ("open", "dismissed"):
        raise HTTPException(400, "A flag can be dismissed or reopened.")
    ref, _f = _flag(ws_id, body.get("flagId"))
    cur = _f.get("status")
    if status == "dismissed" and cur not in ("open", "pr_open"):
        raise HTTPException(400, "Only a flag that's still open can be dismissed.")
    if status == "open" and cur != "dismissed":
        raise HTTPException(400, "Only a dismissed flag can be reopened.")
    upd = {"status": status, "updatedAt": now_ms()}
    if status == "dismissed":
        reason = body.get("reason")
        if reason not in (None, "not_wrong", "intentional", "internal", "other"):
            raise HTTPException(400, "Pick why: the docs are right, it's on purpose, it's internal, or something else.")
        if reason:
            upd["dismissReason"] = reason
        note = str(body.get("note") or "").strip()[:200]
        if note:
            upd["dismissNote"] = note
    else:
        upd.update({"dismissReason": gcf.DELETE_FIELD, "dismissNote": gcf.DELETE_FIELD})
    ref.update(upd)
    recompute_health(ws_id)
    return {"ok": True}


@app.post("/api/openPrBatch")
def open_pr_batch(body: dict = Body(...), user: User = Depends(current_user)):
    """One fix PR per docs repo for the given open flags (all open flags when none are given)."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    need(w, "fixPrs")
    ids = [str(i) for i in body.get("flagIds") or []][:200]
    col = ws_ref(ws_id).collection("flags")
    snaps = [col.document(i).get() for i in ids] if ids else list(col.where("status", "==", "open").stream())
    flags = [(d.id, d.to_dict()) for d in snaps if d.exists and d.to_dict().get("status") == "open"]
    if not flags:
        raise HTTPException(400, "There are no open flags to fix.")
    res = drift.open_prs(w, ws_id, flags)
    prs = [r for r in res if r.get("prUrl")]
    url_only = sum(1 for _i, f in flags if not next((s for s in w.get("docsSites", []) if s["id"] == f.get("docsSiteId") and s.get("repo")), None))
    if not prs:
        raise HTTPException(409, "None of those fixes apply anymore: the pages already changed." if not url_only else "Those flags are on a published docs site, which Syncline can't edit. Copy the fixes instead.")
    return {"prs": prs, "skipped": sum(len(r.get("skipped", [])) for r in res), "notEditable": url_only}


def _repo(ws_id: str, repo_id) -> tuple:
    snap = ws_ref(ws_id).collection("repos").document(str(repo_id or "x")).get()
    if not snap.exists or not snap.to_dict().get("enabled"):
        raise HTTPException(404, "That repo isn't watched.")
    return snap.reference, snap.to_dict()


@app.post("/api/syncPrs")
def sync_prs(body: dict = Body(...), user: User = Depends(current_user)):
    """Ask GitHub now whether open fix PRs were merged or closed (the webhook does this instantly once hosted)."""
    ws_id = body.get("workspaceId", "")
    workspace_for(user, ws_id)
    return {"changed": drift.sync_workspace_prs(ws_id)}


@app.post("/api/editFix")
def edit_fix(body: dict = Body(...), user: User = Depends(current_user)):
    """Change the suggested replacement text before opening the PR."""
    ws_id = body.get("workspaceId", "")
    workspace_for(user, ws_id)
    ref, f = _flag(ws_id, body.get("flagId"))
    if f.get("status") != "open":
        raise HTTPException(400, "Only a flag that's still to fix can be edited.")
    after = str(body.get("after") if body.get("after") is not None else "").replace("\r\n", "\n")
    if not after.strip():
        raise HTTPException(400, "The fix can't be empty. Dismiss the flag if nothing should change.")
    if len(after) > 20000:
        raise HTTPException(400, "That fix is too long (20,000 characters at most).")
    if f.get("kind") != "undocumented" and after == f.get("before"):
        raise HTTPException(400, "That's the same as the text on the page now.")
    upd = {"after": after, "updatedAt": now_ms(), "editedBy": user.name or user.email or "you"}
    if "originalAfter" not in f:
        upd["originalAfter"] = f.get("after", "")
    ref.update(upd)
    return {"ok": True}


@app.post("/api/recheckFlag")
def recheck_flag(body: dict = Body(...), user: User = Depends(current_user)):
    """Look at the docs page again: closes the flag when its wrong text is gone."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    ref, f = _flag(ws_id, body.get("flagId"))
    if f.get("status") != "open":
        raise HTTPException(400, "Only a flag that's still to fix can be checked again.")
    if not w.get("githubInstallationId"):
        raise HTTPException(400, "Connect GitHub first.")
    return drift.recheck_flag(w, ws_id, ref.id, f)


@app.post("/api/askFlag")
def ask_flag(body: dict = Body(...), user: User = Depends(current_user)):
    """Answer a question about one flag, reading its docs page and the code that proves it."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    _fref, f = _flag(ws_id, body.get("flagId"))
    question = str(body.get("question") or "").strip()[:2000]
    if not question:
        raise HTTPException(400, "Ask a question about this flag.")
    history = [m for m in (body.get("history") or []) if isinstance(m, dict)][-8:]
    key = ai.stored_conn(get_secrets(ws_id))
    if not key:
        raise HTTPException(400, "Add your AI key in Settings → AI to ask Syncline about flags.")
    page_text = code_text = None
    site = next((s for s in w.get("docsSites", []) if s["id"] == f.get("docsSiteId")), None)
    if w.get("githubInstallationId"):
        with github.Gh(w["githubInstallationId"]) as gh:
            if site:
                try:
                    page_text = drift.Docs(gh, site).text(f.get("docsPath", ""))
                except Exception:
                    page_text = None
            m = re.search(r"/commit/([0-9a-f]{7,40})", f.get("commitUrl") or "")
            if f.get("codeFile") and m:
                try:
                    code_text = gh.raw_file(f["repo"], f["codeFile"], m.group(1))
                except HTTPException:
                    code_text = None
    with ai.using_key(key, ws_id):
        try:
            text = ai.answer_flag(question, f, page_text, f.get("codeFile"), code_text, history)
        except ai.AiError as e:
            raise HTTPException(400, str(e))
    return {"answer": text}


@app.post("/api/agentTest")
def agent_test(body: dict = Body(...), user: User = Depends(current_user)):
    """Have an agent do a small task from this flag's page, before and after the fix."""
    ws_id = body.get("workspaceId", "")
    workspace_for(user, ws_id)
    ref, _f = _flag(ws_id, body.get("flagId"))
    if not ai.stored_conn(get_secrets(ws_id)):
        raise HTTPException(400, "Add your AI key in Settings → AI to test this fix with an agent.")
    try:
        return {"agentTest": drift.agent_test(ws_id, ref.id)}
    except ai.AiError as e:
        raise HTTPException(400, str(e))


@app.post("/api/coverage")
def repo_coverage(body: dict = Body(...), user: User = Depends(current_user)):
    """Which folders of a repo the docs mention. Cached for 6 hours."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    rref, repo = _repo(ws_id, body.get("repoId"))
    cached = rref.collection("cache").document("coverage").get()
    if cached.exists and not body.get("refresh") and now_ms() - cached.to_dict().get("computedAt", 0) < 6 * 3600 * 1000:
        return cached.to_dict()
    site = next((s for s in w.get("docsSites", []) if s["id"] == repo.get("docsSiteId")), None) or (w.get("docsSites") or [None])[0]
    if not site:
        raise HTTPException(400, "Tell Syncline where your docs are first.")
    data = drift.coverage(w, repo["fullName"], repo.get("defaultBranch", "main"), site)
    rref.collection("cache").document("coverage").set(data)
    return data


@app.post("/api/impact")
def impact(body: dict = Body(...), user: User = Depends(current_user)):
    """What Syncline caught and fixed: this month and all time."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    start, _end = reports._month_bounds(*_ym(w), reports._tz(w))
    return {"month": drift.impact(ws_id, start), "allTime": drift.impact(ws_id, 0)}


def _ym(w: dict) -> tuple[int, int]:
    from datetime import datetime
    n = datetime.now(reports._tz(w))
    return n.year, n.month


@app.post("/api/draftChangelog")
def draft_changelog(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    need(w, "changelog")
    _rref, repo = _repo(ws_id, body.get("repoId"))
    days = body.get("days") if isinstance(body.get("days"), int) and 1 <= body.get("days") <= 365 else 30
    return drift.draft_changelog(w, ws_id, repo["fullName"], repo.get("defaultBranch", "main"), days)


@app.post("/api/reviewPr")
def review_pr(body: dict = Body(...), user: User = Depends(current_user)):
    """Run the pull-request docs warning now, for one open PR (the webhook does this on its own when hosted)."""
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    need(w, "prComments")
    _rref, repo = _repo(ws_id, body.get("repoId"))
    n = body.get("number")
    if not isinstance(n, int) or n < 1:
        raise HTTPException(400, "Give the pull request number.")
    with ai.using_key(ai.stored_conn(get_secrets(ws_id)), ws_id):
        if not ai.has_key():
            raise HTTPException(400, "Add your AI key in Settings → AI first.")
        try:
            return drift.review_pull_request(ws_id, body["repoId"], repo["fullName"], n)
        except ai.AiError as e:
            raise HTTPException(400, str(e))


@app.post("/api/previewSite")
def preview_site(body: dict = Body(...), user: User = Depends(current_user)):
    """Pages Syncline finds on a published docs site: {pages, sample}."""
    _admin(user, body)
    base = webdocs.normalize(str(body.get("url") or ""))
    pages = webdocs.list_pages(base)
    if not pages:
        raise HTTPException(400, "Couldn't find any pages there. Check the URL, or that the site has a sitemap.xml.")
    sample = pages[:6]
    text = webdocs.page_text(pages[0]) or ""
    return {"pages": len(pages), "sample": [webdocs.page_id(u, base) for u in sample], "readable": len(text) > 200}


@app.post("/api/ticketForFlag")
def ticket_for_flag(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    _ref, w = workspace_for(user, ws_id)
    need(w, "tickets")
    ref, f = _flag(ws_id, body.get("flagId"))
    if f.get("ticketUrl"):
        return {"ok": True, "ticketUrl": f["ticketUrl"]}
    url = drift.create_ticket(w, get_secrets(ws_id), f)
    ref.update({"ticketUrl": url, "updatedAt": now_ms()})
    return {"ok": True, "ticketUrl": url}


@app.post("/api/setRepoOwner")
def set_repo_owner(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    ref, w = _admin(user, body)
    need(w, "ownerRouting")
    repo = ref.collection("repos").document(str(body.get("repoId") or "x"))
    if not repo.get().exists:
        raise HTTPException(404, "That repo isn't watched.")
    o = body.get("owner")
    if o:
        name = str(o.get("name") or "").strip()[:80]
        if not name:
            raise HTTPException(400, "Give the owner a name.")
        owner = {"name": name}
        if o.get("email"):
            owner["email"] = str(o["email"]).strip()[:200]
        if o.get("slackId"):
            if not re.fullmatch(r"[UW][A-Z0-9]{6,}", str(o["slackId"]).strip()):
                raise HTTPException(400, "A Slack member ID looks like U012AB3CD (Profile → ⋯ → Copy member ID).")
            owner["slackId"] = str(o["slackId"]).strip()
        repo.update({"owner": owner})
    else:
        repo.update({"owner": gcf.DELETE_FIELD})
    return {"ok": True}


# ---------- Settings and integrations ----------

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@app.post("/api/integrationStatus")
def integration_status(body: dict = Body(...), user: User = Depends(current_user)):
    workspace_for(user, body.get("workspaceId", ""))
    sec = get_secrets(body["workspaceId"])
    return {"slack": bool(sec.get("slackWebhookUrl")), "linear": bool(sec.get("linear")), "jira": bool(sec.get("jira")), "askKey": bool(sec.get("askKeyHash")), "slackSigning": bool(sec.get("slackSigningSecret")),
            "aiKey": _ai_key_hint(sec)}


def _ai_key_hint(sec: dict) -> str | None:
    key = (sec.get("ai") or {}).get("key") or sec.get("anthropicKey")
    return f"…{key[-4:]}" if key else None


def _ai_conn(ws_id: str, data) -> providers.Conn:
    """The connection the user entered. With no key, the saved one is reused, but only for the provider it was saved
    with, so nobody can point a teammate's key at another address."""
    data = dict(data) if isinstance(data, dict) else {}
    if not str(data.get("key") or "").strip():
        saved = get_secrets(ws_id).get("ai") or {}
        if not saved.get("key") or data.get("provider") != saved["provider"]:
            raise HTTPException(400, "Enter your API key.")
        return providers.Conn(saved["provider"], saved["label"], str(data.get("model") or "").strip()[:200] or saved["model"],
                              saved["format"], saved.get("baseUrl"), saved["key"])
    return providers.connection(data)


@app.post("/api/aiModels")
def ai_models(body: dict = Body(...), user: User = Depends(current_user)):
    """The models an AI key can use, straight from its provider."""
    _admin(user, body)
    return {"models": providers.list_models(_ai_conn(body.get("workspaceId", ""), body.get("ai")))}


@app.post("/api/saveSettings")
def save_settings(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    ref, w = _admin(user, body)
    upd: dict = {}
    sec_upd: dict = {}
    if "name" in body:
        name = str(body["name"] or "").strip()[:80]
        if not name:
            raise HTTPException(400, "The workspace needs a name.")
        upd["name"] = name
    if "checkHour" in body:
        h = body["checkHour"]
        if not isinstance(h, int) or not 0 <= h <= 23:
            raise HTTPException(400, "Pick an hour between 0 and 23.")
        upd["settings.checkHour"] = h
    if "timeZone" in body:
        try:
            ZoneInfo(str(body["timeZone"]))
        except Exception:
            raise HTTPException(400, "That time zone isn't recognised.")
        upd["settings.timeZone"] = str(body["timeZone"])
    if "digestEmails" in body:
        need(w, "emailDigest")
        emails = [str(e).strip() for e in body["digestEmails"] or [] if str(e).strip()]
        bad = [e for e in emails if not EMAIL_RE.match(e)]
        if bad:
            raise HTTPException(400, f"{bad[0]} isn't a valid email address.")
        upd["settings.digestEmails"] = emails[:20]
    if "slackWebhookUrl" in body:
        url = body["slackWebhookUrl"]
        if url:
            need(w, "slackDigest")
            integrations.check_slack_url(url)
            integrations.slack_post(url, f"Syncline is connected. Docs drift for *{w.get('name')}* will be posted here.")
            sec_upd["slackWebhookUrl"] = url
        else:
            sec_upd["slackWebhookUrl"] = gcf.DELETE_FIELD
        upd["settings.slackConnected"] = bool(url)
    if "anthropicKey" in body:
        raise HTTPException(400, "Reload the page: AI keys are now added with a provider and a model.")
    if "ai" in body:
        if body["ai"]:
            c = _ai_conn(ws_id, body["ai"])
            if not c.model:
                raise HTTPException(400, "Pick a model.")
            problem = ai.check_key(c)
            if problem:
                raise HTTPException(400, problem)
            sec_upd["ai"] = {"provider": c.provider, "label": c.label, "model": c.model, "format": c.format, "baseUrl": c.base_url, "key": c.key}
            upd["settings.ai"] = {"provider": c.provider, "label": c.label, "model": c.model}
        else:
            sec_upd["ai"] = gcf.DELETE_FIELD
            upd["settings.ai"] = gcf.DELETE_FIELD
        sec_upd["anthropicKey"] = gcf.DELETE_FIELD
        upd["settings.ownAiKey"] = bool(body["ai"])
    if "slackSigningSecret" in body:
        val = str(body["slackSigningSecret"] or "").strip()
        if val:
            need(w, "ask")
            if not re.fullmatch(r"[0-9a-f]{32}", val):
                raise HTTPException(400, "A Slack signing secret is 32 letters and numbers (Slack app → Basic Information → App Credentials).")
            sec_upd["slackSigningSecret"] = val
        else:
            sec_upd["slackSigningSecret"] = gcf.DELETE_FIELD
    if "linear" in body:
        cfg = body["linear"]
        if cfg:
            need(w, "tickets")
            cfg = {"apiKey": str(cfg.get("apiKey", "")).strip(), "teamId": str(cfg.get("teamId", "")).strip()}
            integrations.check_linear(cfg["apiKey"], cfg["teamId"])
            sec_upd["linear"] = cfg
        else:
            sec_upd["linear"] = gcf.DELETE_FIELD
    if "jira" in body:
        cfg = body["jira"]
        if cfg:
            need(w, "tickets")
            cfg = {k: str(cfg.get(k, "")).strip() for k in ("site", "email", "apiToken", "projectKey")}
            sec_upd["jira"] = integrations.check_jira(cfg)
        else:
            sec_upd["jira"] = gcf.DELETE_FIELD
    if "ticketsProvider" in body:
        p = body["ticketsProvider"]
        if p not in (None, "linear", "jira"):
            raise HTTPException(400, "Pick Linear or Jira.")
        if p:
            need(w, "tickets")
        upd["settings.ticketsProvider"] = p if p else gcf.DELETE_FIELD
    if "ticketsAuto" in body:
        need(w, "tickets")
        upd["settings.ticketsAuto"] = bool(body["ticketsAuto"])
    if "styleRules" in body:
        need(w, "styleRules")
        upd["settings.styleRules"] = str(body["styleRules"] or "")[:5000]
    if "apiSpec" in body:
        need(w, "apiSpecChecks")
        spec = str(body["apiSpec"] or "").strip()
        if spec and not re.fullmatch(r"[\w.-]+/[\w.-]+:[^\s]+", spec):
            raise HTTPException(400, "Write it as owner/repo:path/to/openapi.yaml")
        upd["settings.apiSpec"] = spec
    if "ignorePaths" in body:
        pats = body["ignorePaths"] or []
        if not isinstance(pats, list):
            raise HTTPException(400, "Send ignore rules as a list of paths or patterns.")
        clean = []
        for p in pats:
            p = str(p or "").strip()
            if not p:
                continue
            if len(p) > 200 or ".." in p or p in ("*", "**", "**/*", "/"):
                raise HTTPException(400, f"“{p[:60]}” would skip everything or isn't a path. Use something like docs/internal/** or *.generated.ts")
            clean.append(p)
        if len(clean) > 50:
            raise HTTPException(400, "Up to 50 ignore rules.")
        upd["settings.ignorePaths"] = list(dict.fromkeys(clean))
    if "autoPr" in body:
        need(w, "fixPrs")
        upd["settings.autoPr"] = bool(body["autoPr"])
    if "prComments" in body:
        need(w, "prComments")
        upd["settings.prComments"] = bool(body["prComments"])
    if "aiMonthlyCapUsd" in body:
        cap = body["aiMonthlyCapUsd"]
        if cap in (None, 0, ""):
            upd["settings.aiMonthlyCapUsd"] = gcf.DELETE_FIELD
        elif isinstance(cap, (int, float)) and 1 <= cap <= 100000:
            upd["settings.aiMonthlyCapUsd"] = round(float(cap), 2)
        else:
            raise HTTPException(400, "Set a monthly cap between $1 and $100,000, or leave it empty for no cap.")
    if sec_upd:
        save_secrets(ws_id, sec_upd)
    if upd:
        ref.update(upd)
    return {"ok": True}


@app.post("/api/createAskKey")
def create_ask_key(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    _ref, w = _admin(user, body)
    need(w, "ask")
    key, digest = ask.new_key()
    old = get_secrets(ws_id).get("askKeyHash")
    if old:
        db.collection("askKeys").document(old).delete()
    db.collection("askKeys").document(digest).set({"workspaceId": ws_id, "createdAt": now_ms()})
    save_secrets(ws_id, {"askKeyHash": digest})
    return {"key": key}


@app.post("/api/inviteMember")
def invite_member(body: dict = Body(...), user: User = Depends(current_user)):
    ws_id = body.get("workspaceId", "")
    _ref, w = _admin(user, body)
    email = str(body.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(400, "Enter a valid email address.")
    db.collection("invites").document(email).set({"workspaceId": ws_id, "role": "member", "invitedBy": user.uid, "createdAt": now_ms()})
    integrations.send_email([email], f"{user.name or user.email} invited you to {w.get('name')} on Syncline",
                            f"<p>You've been invited to <b>{w.get('name')}</b> on Syncline, which keeps your docs in step with your code.</p>"
                            f'<p><a href="{settings.APP_URL}">Sign in with Google as {email}</a> to join.</p>')
    return {"ok": True, "emailed": integrations.email_enabled()}


@app.post("/api/sendMonthlyReport")
def send_monthly_report(body: dict = Body(...), user: User = Depends(current_user)):
    """Send this month's report so far, now (the scheduled one goes out on the 1st)."""
    ref, w = _admin(user, body)
    need(w, "monthlyReports")
    r = reports.month_to_date(ref.id, w)
    sent = reports.send_report(ref.id, w, r)
    if not (sent["email"] or sent["slack"]):
        raise HTTPException(400, "Nowhere to send it: connect Slack, or ask us to turn on email.")
    return {"ok": True, **sent, "report": r}


# ---------- Webhooks and schedule ----------

def _workspaces_for_installation(installation_id) -> list:
    return list(db.collection("workspaces").where("githubInstallationId", "==", installation_id).stream()) if installation_id else []


@app.post("/webhooks/github")
async def github_webhook(request: Request):
    raw = await request.body()
    github.verify_webhook(raw, request.headers.get("x-hub-signature-256"))
    event = request.headers.get("x-github-event", "")
    p = await request.json()
    inst = (p.get("installation") or {}).get("id")
    try:
        if event == "push":
            repo = p.get("repository") or {}
            if p.get("ref") == f"refs/heads/{repo.get('default_branch')}":
                for ws in _workspaces_for_installation(inst):
                    w = ws.to_dict()
                    r = ws.reference.collection("repos").document(str(repo["id"])).get()
                    if r.exists and r.to_dict().get("enabled") and has(w, "mergeChecks"):
                        drift.queue_check(ws.id, "merge", [str(repo["id"])])
        elif event == "pull_request" and p.get("action") in ("opened", "synchronize", "reopened", "ready_for_review"):
            pr, repo = p["pull_request"], p.get("repository") or {}
            if not pr.get("draft") and not pr["head"]["ref"].startswith("syncline/"):
                for ws in _workspaces_for_installation(inst):
                    w = ws.to_dict()
                    r = ws.reference.collection("repos").document(str(repo.get("id"))).get()
                    if r.exists and r.to_dict().get("enabled") and has(w, "prComments") and (w.get("settings") or {}).get("prComments", True):
                        drift.queue_pr_review(ws.id, str(repo["id"]), repo["full_name"], pr["number"])
        elif event == "pull_request" and p.get("action") == "closed":
            pr = p["pull_request"]
            if pr["head"]["ref"].startswith("syncline/fix-"):
                for ws in _workspaces_for_installation(inst):
                    for f in ws.reference.collection("flags").where("prUrl", "==", pr["html_url"]).stream():
                        f.reference.update({"status": "merged" if pr.get("merged") else "open", "updatedAt": now_ms(),
                                            **({"mergedAt": now_ms()} if pr.get("merged") else {}),
                                            **({} if pr.get("merged") else {"prUrl": gcf.DELETE_FIELD, "prNumber": gcf.DELETE_FIELD,
                                                                            "prClosedCount": gcf.Increment(1)})})
                    recompute_health(ws.id)
        elif event == "installation" and p.get("action") in ("deleted", "suspend"):
            for ws in _workspaces_for_installation(inst):
                ws.reference.update({"githubInstallationId": gcf.DELETE_FIELD, "githubAccount": gcf.DELETE_FIELD})
    except Exception:
        traceback.print_exc()
    return {"ok": True}


@app.post("/cron/hourly")
def cron_hourly(request: Request):
    """For hosting without a long-running process: call this every hour (e.g. Cloud Scheduler) with X-Cron-Secret."""
    secret = settings.env("CRON_SECRET")
    if not secret or not hmac.compare_digest(request.headers.get("x-cron-secret", ""), secret):
        raise HTTPException(401, "Bad cron secret.")
    return {"started": drift.run_due_checks(), "prsSynced": drift.sync_all_prs(), "reports": reports.run_due_reports()}


@app.post("/api/{action}")
def unknown_action(action: str, _user: User = Depends(current_user)):
    raise HTTPException(404, f"Unknown action {action}.")
