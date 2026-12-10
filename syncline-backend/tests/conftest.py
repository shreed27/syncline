"""Test setup.

Unit tests need nothing. Integration tests (marked `live`) use the real Firestore project and read from the real GitHub
installation in .env, inside a throwaway workspace that is deleted afterwards. Nothing is ever written to GitHub: every
GitHub write (branches, commits, PRs, comments) is recorded instead of sent, and Claude is stubbed.

    .venv/bin/python -m pytest tests            # everything
    .venv/bin/python -m pytest tests -m "not live"   # unit tests only, offline
"""
import os
import uuid
from datetime import datetime, timezone

import pytest

INSTALLATION = int(os.environ.get("SYNCLINE_TEST_INSTALLATION", "191016702"))
DOCS_REPO = os.environ.get("SYNCLINE_TEST_REPO", "shreed27/acme")
DOCS_BRANCH = os.environ.get("SYNCLINE_TEST_BRANCH", "master")
DOCS_PATH = os.environ.get("SYNCLINE_TEST_DOCS", "docs")
REPO_ID = os.environ.get("SYNCLINE_TEST_REPO_ID", "1161423818")
SITE_ID = "site-test"
UID = "test-owner-uid"


def pytest_configure(config):
    config.addinivalue_line("markers", "live: uses real Firestore and reads from real GitHub")


@pytest.fixture(scope="session")
def gh_reader():
    from app.github import Gh
    with Gh(INSTALLATION) as gh:
        yield gh


@pytest.fixture(scope="session")
def docs_pages(gh_reader):
    """{path: text} of the real docs pages the tests quote from."""
    from app.drift import Docs
    d = Docs(gh_reader, {"id": SITE_ID, "repo": DOCS_REPO, "branch": DOCS_BRANCH, "path": DOCS_PATH})
    return {p: d.text(p) for p in d.pages()}


def unique_line(text: str) -> str:
    return next(ln for ln in text.splitlines() if len(ln.strip()) > 30 and text.count(ln) == 1 and not ln.startswith("#"))


@pytest.fixture()
def gh_writes(monkeypatch):
    """Record GitHub writes instead of sending them. Returns the list of (method, path, body)."""
    from app.github import Gh
    calls: list[tuple[str, str, dict]] = []

    def post(self, path, body):
        calls.append(("POST", path, body))
        if path.endswith("/pulls"):
            return {"html_url": f"https://github.com/{DOCS_REPO}/pull/99999", "number": 99999}
        if "/comments" in path:
            return {"id": 4242}
        return {}

    def put(self, path, body):
        calls.append(("PUT", path, body))
        return {}

    def patch(self, path, body):
        calls.append(("PATCH", path, body))
        return {}

    monkeypatch.setattr(Gh, "post", post)
    monkeypatch.setattr(Gh, "put", put)
    monkeypatch.setattr(Gh, "patch", patch)
    return calls


@pytest.fixture()
def ws():
    """A throwaway Business workspace wired to the test docs repo. Yields its id; deleted afterwards."""
    from app.firebase import db
    ws_id = f"test-{uuid.uuid4().hex[:12]}"
    ref = db.collection("workspaces").document(ws_id)
    off_hour = (datetime.now(timezone.utc).hour + 12) % 24  # never picked up by the daily scheduler mid-test
    ref.set({
        "name": "Syncline test", "ownerUid": UID, "members": {UID: "owner"}, "plan": "business", "planStatus": "active",
        "githubInstallationId": INSTALLATION, "githubAccount": DOCS_REPO.split("/")[0],
        "docsSites": [{"id": SITE_ID, "repo": DOCS_REPO, "branch": DOCS_BRANCH, "path": DOCS_PATH, "baseUrl": ""}],
        "settings": {"checkHour": off_hour, "timeZone": "UTC", "digestEmails": [], "slackConnected": False, "ticketsAuto": False},
        "createdAt": 0, "test": True,
    })
    ref.collection("repos").document(REPO_ID).set({"fullName": DOCS_REPO, "defaultBranch": DOCS_BRANCH, "enabled": True, "docsSiteId": SITE_ID, "openFlags": 0})
    yield ws_id
    _delete(ref)


def _delete(ref):
    for col in ref.collections():
        for d in col.stream():
            _delete(d.reference)
    ref.delete()


@pytest.fixture()
def api(ws):
    """Call the API as the test workspace's owner: api("editFix", flagId=...) -> (status, json)."""
    from fastapi.testclient import TestClient
    from app.firebase import User, current_user
    from app.main import app
    app.dependency_overrides[current_user] = lambda: User({"uid": UID, "email": "owner@example.test", "name": "Test Owner"})
    c = TestClient(app)

    def call(action, **body):
        r = c.post(f"/api/{action}", json={"workspaceId": ws, **body})
        try:
            return r.status_code, r.json()
        except Exception:
            return r.status_code, r.text
    yield call
    app.dependency_overrides.clear()


@pytest.fixture()
def add_flag(ws):
    """Store a flag in the test workspace. Returns its id."""
    from app.core import now_ms, ws_ref

    def make(**over):
        f = {"kind": "statement", "repoId": REPO_ID, "repo": DOCS_REPO, "commitSha": "abc1234",
             "commitUrl": f"https://github.com/{DOCS_REPO}/commit/{'0' * 40}", "docsSiteId": SITE_ID, "docsRepo": DOCS_REPO,
             "docsPath": "", "title": "Test flag", "reason": "test", "severity": "medium", "before": "", "after": "",
             "status": "open", "createdAt": now_ms(), "updatedAt": now_ms()}
        f.update(over)
        doc = ws_ref(ws).collection("flags").document()
        doc.set(f)
        return doc.id
    return make


@pytest.fixture()
def flag_doc(ws):
    from app.core import ws_ref
    return lambda fid: ws_ref(ws).collection("flags").document(fid).get().to_dict()
