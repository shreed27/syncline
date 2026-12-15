"""GitHub App: app JWT, installation tokens, and the REST calls Syncline needs."""
import base64
import hashlib
import hmac
import threading
import time
from pathlib import Path

import httpx
import jwt
from fastapi import HTTPException

from .settings import env

API = "https://api.github.com"
TARBALL_MAX = 1_000_000_000  # compressed bytes
APP_ID = env("GITHUB_APP_ID")
CLIENT_ID = env("GITHUB_CLIENT_ID")
CLIENT_SECRET = env("GITHUB_CLIENT_SECRET")
WEBHOOK_SECRET = env("GITHUB_WEBHOOK_SECRET")


def _private_key() -> str:
    raw = env("GITHUB_APP_PRIVATE_KEY")
    if raw and not raw.startswith("-----"):
        raw = Path(raw).expanduser().read_text()  # a path to the .pem file
    return raw.replace("\\n", "\n")


def configured() -> bool:
    return bool(APP_ID and env("GITHUB_APP_PRIVATE_KEY"))


def _need_app():
    if not configured():
        raise HTTPException(503, "GitHub isn't set up on the server yet. Add GITHUB_APP_ID and GITHUB_APP_PRIVATE_KEY to the backend .env.")


def _app_jwt() -> str:
    now = int(time.time())
    return jwt.encode({"iat": now - 60, "exp": now + 540, "iss": APP_ID}, _private_key(), algorithm="RS256")


_tokens: dict[int, tuple[str, float]] = {}
_lock = threading.Lock()


def installation_token(installation_id: int) -> str:
    _need_app()
    with _lock:
        tok = _tokens.get(installation_id)
        if tok and tok[1] - time.time() > 300:
            return tok[0]
    r = httpx.post(f"{API}/app/installations/{installation_id}/access_tokens", headers={"Authorization": f"Bearer {_app_jwt()}", "Accept": "application/vnd.github+json"}, timeout=20)
    if r.status_code == 404:
        raise HTTPException(400, "Syncline's GitHub app is no longer installed on this account. Connect GitHub again.")
    r.raise_for_status()
    data = r.json()
    with _lock:
        _tokens[installation_id] = (data["token"], time.time() + 3300)
    return data["token"]


class Gh:
    """REST client acting as one installation."""

    def __init__(self, installation_id: int):
        self.c = httpx.Client(base_url=API, timeout=30, headers={
            "Authorization": f"Bearer {installation_token(installation_id)}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        })

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.c.close()

    def get(self, path: str, **params):
        r = self.c.get(path, params=params or None)
        if r.status_code in (404, 409):  # 409: the repo is empty (no commits yet)
            return None
        r.raise_for_status()
        return r.json()

    def paginate(self, path: str, key: str | None = None, limit: int = 1000, **params):
        out, page = [], 1
        while len(out) < limit:
            r = self.c.get(path, params={**params, "per_page": 100, "page": page})
            r.raise_for_status()
            data = r.json()
            items = data[key] if key else data
            out += items
            if len(items) < 100:
                break
            page += 1
        return out[:limit]

    def raw_file(self, repo: str, path: str, ref: str) -> str | None:
        r = self.c.get(f"/repos/{repo}/contents/{path}", params={"ref": ref}, headers={"Accept": "application/vnd.github.raw"})
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.content.decode("utf-8", errors="replace")

    def tarball(self, repo: str, ref: str, dest) -> bool:
        """The whole repo at `ref` as a .tar.gz on disk. False when it isn't there or is too large to download."""
        size = 0
        # The redirect to the download host drops our token by itself; the URL carries its own.
        with self.c.stream("GET", f"/repos/{repo}/tarball/{ref}", follow_redirects=True, timeout=120) as r:
            if r.status_code in (404, 409):
                return False
            r.raise_for_status()
            with open(dest, "wb") as out:
                for chunk in r.iter_bytes(1 << 20):
                    size += len(chunk)
                    if size > TARBALL_MAX:
                        return False
                    out.write(chunk)
        return True

    def file_with_sha(self, repo: str, path: str, ref: str) -> tuple[str, str] | None:
        data = self.get(f"/repos/{repo}/contents/{path}", ref=ref)
        if not data or data.get("type") != "file":
            return None
        return base64.b64decode(data["content"]).decode("utf-8"), data["sha"]

    def post(self, path: str, body: dict):
        r = self.c.post(path, json=body)
        r.raise_for_status()
        return r.json()

    def patch(self, path: str, body: dict):
        r = self.c.patch(path, json=body)
        r.raise_for_status()
        return r.json()

    def put(self, path: str, body: dict):
        r = self.c.put(path, json=body)
        r.raise_for_status()
        return r.json()


def user_installations(code: str) -> list[dict]:
    """Exchange the OAuth code GitHub sent back after install, and list the installations that user can access."""
    if not (CLIENT_ID and CLIENT_SECRET):
        raise HTTPException(503, "GitHub sign-in isn't set up on the server. Add GITHUB_CLIENT_ID and GITHUB_CLIENT_SECRET.")
    r = httpx.post("https://github.com/login/oauth/access_token", headers={"Accept": "application/json"},
                   data={"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET, "code": code}, timeout=20)
    token = r.json().get("access_token") if r.status_code == 200 else None
    if not token:
        raise HTTPException(400, "GitHub didn't confirm your account. Try connecting again.")
    r = httpx.get(f"{API}/user/installations", headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}, params={"per_page": 100}, timeout=20)
    r.raise_for_status()
    return r.json().get("installations", [])


def verify_webhook(body: bytes, signature: str | None) -> None:
    if not WEBHOOK_SECRET:
        raise HTTPException(503, "GITHUB_WEBHOOK_SECRET is not set.")
    expected = "sha256=" + hmac.new(WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    if not signature or not hmac.compare_digest(signature, expected):
        raise HTTPException(401, "Bad signature.")
