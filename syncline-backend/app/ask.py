"""Ask Syncline from anywhere.

One URL, two callers, both authenticated with the workspace key:
- MCP clients (Claude, ChatGPT, Cursor): JSON-RPC over HTTP POST, `Authorization: Bearer <key>`.
- Slack slash command: form POST to `/ask?key=<key>`; answered through Slack's response_url.
"""
import hashlib
import hmac
import json
import secrets
import time
from urllib.parse import parse_qs

import httpx
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import JSONResponse, Response

from . import ai, limits
from .core import get_secrets, has, ws_ref
from .firebase import db

router = APIRouter()


def new_key() -> tuple[str, str]:
    key = "syn_" + secrets.token_urlsafe(24)
    return key, hashlib.sha256(key.encode()).hexdigest()


def _workspace_for_key(key: str, ip: str = "") -> tuple[str, dict]:
    if not key:
        raise HTTPException(401, "Add your Syncline workspace key.")
    snap = db.collection("askKeys").document(hashlib.sha256(key.encode()).hexdigest()).get()
    if not snap.exists:
        limits.hit(f"bad-key:{ip}", limits.BAD_KEYS)
        raise HTTPException(401, "That Syncline key isn't valid. Make a new one in Settings.")
    ws_id = snap.to_dict()["workspaceId"]
    limits.hit(f"ask:{ws_id}", limits.KEY)
    w = ws_ref(ws_id).get().to_dict() or {}
    if not has(w, "ask"):
        raise HTTPException(403, "Asking Syncline isn't on this workspace's plan.")
    return ws_id, w


def _flags(ws_id: str, status: str | None = None, repo: str | None = None) -> list[dict]:
    q = ws_ref(ws_id).collection("flags")
    q = q.where("status", "==", status) if status else q.where("status", "in", ["open", "pr_open"])
    out = []
    for d in q.limit(200).stream():
        f = d.to_dict()
        if repo and repo.lower() not in f.get("repo", "").lower():
            continue
        out.append({"id": d.id, **{k: f.get(k) for k in ("title", "severity", "status", "repo", "docsPath", "docsUrl", "before", "after", "reason", "prUrl", "ticketUrl")}, "owner": (f.get("owner") or {}).get("name")})
    return out


def _health(w: dict) -> dict:
    return {"workspace": w.get("name"), "health": w.get("health"), "lastRun": w.get("lastRun")}


# ---------- MCP ----------

TOOLS = [
    {
        "name": "list_doc_flags",
        "description": "List places in the team's published docs that recent code changes made wrong. Each flag quotes the wrong text and the fix, with its page, repo, severity, owner and any fix PR.",
        "inputSchema": {"type": "object", "properties": {
            "status": {"type": "string", "enum": ["open", "pr_open", "merged", "dismissed"], "description": "Defaults to open flags and flags with a fix PR open."},
            "repo": {"type": "string", "description": "Only flags from product repos whose name contains this."},
        }},
    },
    {
        "name": "docs_health",
        "description": "The docs health score (0-100), number of open flags, pages checked, and when the last drift check ran.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _rpc(ws_id: str, w: dict, msg: dict) -> dict | None:
    method, mid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    if mid is None:  # notification
        return None
    if method == "initialize":
        result = {"protocolVersion": params.get("protocolVersion", "2025-06-18"), "capabilities": {"tools": {}},
                  "serverInfo": {"name": "syncline", "version": "1.0.0"},
                  "instructions": "Syncline knows which statements in this team's docs are now wrong because of code changes. Use it to answer questions about docs accuracy, broken pages and fix PRs."}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name, args = params.get("name"), params.get("arguments") or {}
        if name == "list_doc_flags":
            data = _flags(ws_id, args.get("status"), args.get("repo"))
        elif name == "docs_health":
            data = _health(w)
        else:
            return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32602, "message": f"Unknown tool {name}"}}
        result = {"content": [{"type": "text", "text": json.dumps(data, indent=1)}]}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


# ---------- Slack ----------

def slack_signature_ok(signing_secret: str, body: bytes, timestamp: str | None, signature: str | None) -> bool:
    """Slack's scheme: v0=hex(HMAC-SHA256(secret, "v0:{timestamp}:{raw body}")), timestamp within 5 minutes."""
    if not signing_secret or not timestamp or not signature or not timestamp.isdigit():
        return False
    if abs(time.time() - int(timestamp)) > 300:
        return False
    expected = "v0=" + hmac.new(signing_secret.encode(), f"v0:{timestamp}:".encode() + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def _slack_answer(ws_id: str, w: dict, question: str, response_url: str):
    try:
        context = json.dumps({**_health(w), "flags": _flags(ws_id)}, indent=1)
        with ai.using_key(ai.stored_conn(get_secrets(ws_id)), ws_id):
            text = ai.answer(question, context)
    except ai.AiError as e:
        text = f"Sorry, I couldn't answer that: {e}"
    httpx.post(response_url, json={"response_type": "ephemeral", "text": text}, timeout=15)


@router.post("/ask")
async def ask(request: Request, background: BackgroundTasks):
    ctype = request.headers.get("content-type", "")
    ip = request.client.host if request.client else ""
    if ctype.startswith("application/x-www-form-urlencoded"):
        raw = await request.body()
        form = {k: v[0] for k, v in parse_qs(raw.decode()).items()}
        try:
            ws_id, w = _workspace_for_key(request.query_params.get("key", ""), ip)
        except HTTPException as e:
            return JSONResponse({"response_type": "ephemeral", "text": e.detail})
        # The key says which workspace; Slack's signature proves the request really came from that workspace's Slack app.
        signing_secret = get_secrets(ws_id).get("slackSigningSecret", "")
        if not signing_secret:
            return JSONResponse({"response_type": "ephemeral", "text": "Add your Slack app's signing secret in Syncline → Settings → Ask from anywhere."})
        if not slack_signature_ok(signing_secret, raw, request.headers.get("x-slack-request-timestamp"), request.headers.get("x-slack-signature")):
            return JSONResponse({"error": "Bad Slack signature."}, status_code=401)
        question = form.get("text", "").strip()
        if not question:
            return JSONResponse({"response_type": "ephemeral", "text": "Ask me something, like `/syncline what's broken in the payments docs?`"})
        if form.get("response_url", "").startswith("https://hooks.slack.com/"):
            background.add_task(_slack_answer, ws_id, w, question, form["response_url"])
        return JSONResponse({"response_type": "ephemeral", "text": f"Looking into: _{question}_ …"})

    auth = request.headers.get("authorization", "")
    ws_id, w = _workspace_for_key(auth.removeprefix("Bearer ").strip() or request.query_params.get("key", ""), ip)
    body = await request.json()
    if isinstance(body, list):
        replies = [r for r in (_rpc(ws_id, w, m) for m in body) if r]
        return JSONResponse(replies) if replies else Response(status_code=202)
    reply = _rpc(ws_id, w, body)
    return JSONResponse(reply) if reply else Response(status_code=202)


@router.get("/ask")
def ask_get():
    return Response(status_code=405, headers={"Allow": "POST"})
