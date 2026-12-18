"""End to end through the API, on a throwaway workspace: real Firestore, real GitHub reads, recorded GitHub writes,
stubbed Claude."""
import base64

import pytest

from app import ai, drift
from app.core import secrets_ref, ws_ref
from conftest import DOCS_REPO, REPO_ID, SITE_ID, unique_line

pytestmark = pytest.mark.live


@pytest.fixture()
def page(docs_pages):
    """A real docs page and a line that appears on it exactly once."""
    path = next(p for p, t in docs_pages.items() if t and any(len(ln.strip()) > 30 and t.count(ln) == 1 and not ln.startswith("#") for ln in t.splitlines()))
    return path, unique_line(docs_pages[path])


@pytest.fixture()
def with_key(ws):
    """A (fake) Anthropic key on the workspace. Claude itself is stubbed in every test that uses this."""
    secrets_ref(ws).set({"anthropicKey": "sk-ant-test-" + "x" * 40}, merge=True)  # as older versions stored it
    ws_ref(ws).update({"settings.ownAiKey": True})


# ---------- Editing the fix ----------

def test_edit_fix(api, add_flag, flag_doc, page):
    path, line = page
    fid = add_flag(docsPath=path, before=line, after=line + " (AI)")
    assert api("editFix", flagId=fid, after="  ")[0] == 400
    assert api("editFix", flagId=fid, after=line)[0] == 400  # same as the page
    assert api("editFix", flagId=fid, after="x" * 20001)[0] == 400
    assert api("editFix", flagId=fid, after="Edited once")[0] == 200
    assert api("editFix", flagId=fid, after="Edited\r\ntwice")[0] == 200
    f = flag_doc(fid)
    assert f["after"] == "Edited\ntwice" and f["originalAfter"] == line + " (AI)" and f["editedBy"] == "Test Owner"
    done = add_flag(docsPath=path, before=line, after="y", status="merged")
    assert api("editFix", flagId=done, after="z")[0] == 400


def test_edited_fix_is_what_the_pr_commits(api, add_flag, flag_doc, page, gh_writes):
    path, line = page
    fid = add_flag(docsPath=path, before=line, after="AI suggestion")
    api("editFix", flagId=fid, after="Human-reviewed wording")
    code, res = api("openPr", flagId=fid)
    assert code == 200, res
    puts = [b for m, p, b in gh_writes if m == "PUT"]
    assert len(puts) == 1
    committed = base64.b64decode(puts[0]["content"]).decode()
    assert "Human-reviewed wording" in committed and "AI suggestion" not in committed and line not in committed
    pr = next(b for m, p, b in gh_writes if p.endswith("/pulls"))
    assert "Human-reviewed wording" in pr["body"]
    assert flag_doc(fid)["status"] == "pr_open" and flag_doc(fid)["prNumber"] == 99999


def test_batch_pr_puts_two_fixes_on_one_page_in_one_commit(api, add_flag, flag_doc, docs_pages, gh_writes):
    path = next(p for p, t in docs_pages.items() if t and sum(1 for ln in t.splitlines() if len(ln.strip()) > 30 and t.count(ln) == 1 and not ln.startswith("#")) >= 2)
    text = docs_pages[path]
    l1, l2 = [ln for ln in text.splitlines() if len(ln.strip()) > 30 and text.count(ln) == 1 and not ln.startswith("#")][:2]
    a = add_flag(docsPath=path, before=l1, after="FIRST FIX")
    b = add_flag(docsPath=path, before=l2, after="SECOND FIX")
    stale = add_flag(docsPath=path, before="text that is not on the page at all", after="nope")
    code, res = api("openPrBatch", flagIds=[a, b, stale])
    assert code == 200, res
    assert len(res["prs"]) == 1 and sorted(res["prs"][0]["flagIds"]) == sorted([a, b]) and res["skipped"] == 1
    puts = [b_ for m, p, b_ in gh_writes if m == "PUT"]
    assert len(puts) == 1
    body = base64.b64decode(puts[0]["content"]).decode()
    assert "FIRST FIX" in body and "SECOND FIX" in body
    assert flag_doc(stale)["status"] == "open"
    refs = [b_ for m, p, b_ in gh_writes if p.endswith("/git/refs")]
    assert refs and refs[0]["ref"].startswith("refs/heads/syncline/fix-") and len(refs[0]["sha"]) == 40


def test_pr_for_a_vanished_branch_says_so(api, add_flag, page, gh_writes, ws):
    path, line = page
    sites = [{"id": SITE_ID, "repo": DOCS_REPO, "branch": "no-such-branch-xyz", "path": "docs", "baseUrl": ""}]
    ws_ref(ws).update({"docsSites": sites})
    fid = add_flag(docsPath=path, before=line, after="x")
    code, res = api("openPr", flagId=fid)
    assert code in (400, 409) and not gh_writes


# ---------- Check again / fixed by hand ----------

def test_recheck_flag(api, add_flag, flag_doc, page, ws):
    path, line = page
    still = add_flag(docsPath=path, before=line, after="x")
    code, res = api("recheckFlag", flagId=still)
    assert code == 200 and res["stillWrong"] is True and flag_doc(still)["status"] == "open" and flag_doc(still)["recheckedAt"]
    gone = add_flag(docsPath=path, before="This sentence was already fixed by hand.", after="x", severity="high")
    code, res = api("recheckFlag", flagId=gone)
    assert code == 200 and res["stillWrong"] is False
    f = flag_doc(gone)
    assert f["status"] == "merged" and f["fixedBy"] == "manual" and f["mergedAt"]
    assert api("recheckFlag", flagId=gone)[0] == 400  # already closed


def test_check_closes_flags_fixed_by_hand_and_counts_repos(add_flag, flag_doc, page, with_key, ws, monkeypatch):
    path, line = page
    still = add_flag(docsPath=path, before=line, after="x")
    gone = add_flag(docsPath=path, before="Old sentence someone already corrected.", after="x")
    monkeypatch.setattr(ai, "pick_pages", lambda *a, **k: [])
    monkeypatch.setattr(ai, "find_flags", lambda **k: ([], []))
    ws_ref(ws).collection("repos").document(REPO_ID).update({"lastCheckedSha": None})
    drift.run_check(ws, "manual")
    assert flag_doc(still)["status"] == "open"
    assert flag_doc(gone)["status"] == "merged" and flag_doc(gone)["fixedBy"] == "manual"
    w = ws_ref(ws).get().to_dict()
    assert w["lastRun"]["reposChecked"] == 1 and w["health"]["openFlags"] == 1
    run = next(iter(ws_ref(ws).collection("runs").stream())).to_dict()
    assert run["finishedAt"] and not run.get("error"), run


def test_check_never_closes_flags_when_docs_cant_be_listed(add_flag, flag_doc, with_key, ws, monkeypatch):
    ws_ref(ws).update({"docsSites": [{"id": SITE_ID, "repo": DOCS_REPO, "branch": "no-such-branch-xyz", "path": "docs", "baseUrl": ""}]})
    fid = add_flag(docsPath="docs/whatever.md", before="anything", after="x")
    drift.run_check(ws, "manual")
    assert flag_doc(fid)["status"] == "open"
    run = next(iter(ws_ref(ws).collection("runs").stream())).to_dict()
    assert "No docs pages found" in run["error"]
    assert ws_ref(ws).get().to_dict()["lastRun"]["reposChecked"] == 0


# ---------- Flag status rules ----------

def test_status_transitions(api, add_flag, flag_doc):
    fid = add_flag(docsPath="docs/a.md", before="b", after="a")
    assert api("setFlagStatus", flagId=fid, status="open")[0] == 400  # already open
    assert api("setFlagStatus", flagId=fid, status="dismissed", reason="bogus")[0] == 400
    assert api("setFlagStatus", flagId=fid, status="dismissed", reason="internal", note="  only staff see it ")[0] == 200
    f = flag_doc(fid)
    assert f["status"] == "dismissed" and f["dismissReason"] == "internal" and f["dismissNote"] == "only staff see it"
    assert api("setFlagStatus", flagId=fid, status="open")[0] == 200
    f = flag_doc(fid)
    assert f["status"] == "open" and "dismissReason" not in f and "dismissNote" not in f
    merged = add_flag(docsPath="docs/a.md", before="b", after="a", status="merged")
    assert api("setFlagStatus", flagId=merged, status="dismissed")[0] == 400
    assert api("setFlagStatus", flagId=merged, status="open")[0] == 400
    assert api("setFlagStatus", flagId=fid, status="merged")[0] == 400


def test_other_people_cant_touch_the_workspace(ws, add_flag):
    from fastapi.testclient import TestClient
    from app.firebase import User, current_user
    from app.main import app
    fid = add_flag(docsPath="docs/a.md", before="b", after="a")
    app.dependency_overrides[current_user] = lambda: User({"uid": "stranger", "email": "x@example.test"})
    try:
        c = TestClient(app)
        for action, extra in [("editFix", {"after": "z"}), ("recheckFlag", {}), ("askFlag", {"question": "?"}), ("setFlagStatus", {"status": "dismissed"}),
                              ("openPr", {}), ("saveSettings", {"ignorePaths": ["x/**"]}), ("syncPrs", {})]:
            r = c.post(f"/api/{action}", json={"workspaceId": ws, "flagId": fid, **extra})
            assert r.status_code == 403, (action, r.status_code)
    finally:
        app.dependency_overrides.clear()


# ---------- Ignore rules ----------

def test_ignore_rules_validation(api, ws):
    assert api("saveSettings", ignorePaths="docs/**")[0] == 400
    for bad in ["**", "*", "../secrets/**", "x" * 201]:
        assert api("saveSettings", ignorePaths=[bad])[0] == 400, bad
    assert api("saveSettings", ignorePaths=[f"p{i}/**" for i in range(51)])[0] == 400
    assert api("saveSettings", ignorePaths=[" docs/internal/** ", "", "docs/internal/**", "*.generated.ts"])[0] == 200
    assert ws_ref(ws).get().to_dict()["settings"]["ignorePaths"] == ["docs/internal/**", "*.generated.ts"]
    assert api("saveSettings", ignorePaths=[])[0] == 200
    assert ws_ref(ws).get().to_dict()["settings"]["ignorePaths"] == []


def test_ignored_pages_are_never_read(api, docs_pages, with_key, ws, monkeypatch):
    folder = sorted({p.rsplit("/", 1)[0] for p in docs_pages if p.count("/") >= 2})[0]
    api("saveSettings", ignorePaths=[folder + "/**"])
    seen = {}

    def pick(diff, msgs, pages, **_k):
        seen["pages"] = pages
        return []
    monkeypatch.setattr(ai, "pick_pages", pick)
    monkeypatch.setattr(ai, "find_flags", lambda **k: ([], []))
    # A fixed code change, so the check always reaches page picking whatever the repo's recent commits touched.
    monkeypatch.setattr(drift, "_diff_for", lambda *a, **k: {"head": "0" * 40, "diff": "--- acme/core.py (modified)\n+TIMEOUT = 10\n",
                                                             "messages": "- change timeout", "patches": {}, "headAt": None})
    drift.run_check(ws, "manual")
    assert seen.get("pages"), "the check never reached page picking"
    assert not [p for p in seen["pages"] if p.startswith(folder + "/")]
    assert len(seen["pages"]) < len(docs_pages)


def test_new_page_must_be_inside_the_docs_folder(ws, gh_reader):
    d = drift.Docs(gh_reader, {"id": SITE_ID, "repo": DOCS_REPO, "branch": "master", "path": "docs"})
    ctx = {"ref": ws_ref(ws), "w": {"plan": "business"}, "repo_id": REPO_ID, "repo": {"fullName": DOCS_REPO}, "docs": d, "seen": set(), "ignore": ["docs/internal/**"]}
    save = lambda page: drift._save_flag(ctx, {"docsPath": page, "title": f"t {page}", "after": "## New"}, kind="undocumented", sha="0" * 40, commit_at=None, evidence={})  # noqa: E731
    assert save("docsextra/new.md") is None
    assert save("docs/../x.md") is None
    assert save("docs/new.txt") is None
    assert save("docs/internal/new.md") is None
    assert save("docs/brand-new-page.md") is not None


# ---------- Full audit ----------

def test_full_audit_downloads_indexes_and_keeps_progress(ws, with_key, page, monkeypatch):
    """The real path: the repo's tarball from GitHub, the index, a proven finding saved as a flag, and a resume point when the plan runs out."""
    path, line = page
    ref = ws_ref(ws)
    from app import audit
    from app.codeindex import CodeIndex
    opened = []
    monkeypatch.setattr(audit.Auditor, "pages", lambda self: (opened.append(self.index), [path])[1])
    monkeypatch.setattr(audit, "missing_passages", lambda t, ix, **kwargs: [])

    def check_page(self, p):
        yield {"kind": "statement", "docsPath": p, "title": "t", "reason": "r", "severity": "low", "before": line, "after": line + "!", "codeFile": "",
               "codeQuote": "", "source": "ai", "grounded": True, "verified": True, "confidence": "high"}
        raise ai.AiLimit("Plan used up.")
    monkeypatch.setattr(audit.Auditor, "check_page", check_page)
    drift.run_check(ws, "audit", [REPO_ID])
    assert isinstance(opened[0], CodeIndex) and opened[0].complete and opened[0].snaps[DOCS_REPO].docs
    assert not opened[0].snaps[DOCS_REPO].root.exists()  # the download is deleted afterwards
    flags = [f.to_dict() for f in ref.collection("flags").stream()]
    assert [f["before"] for f in flags] == [line]
    run = next(iter(ref.collection("runs").stream())).to_dict()
    assert run["flagsFound"] == 1 and "Plan used up" in run["error"]
    repo = ref.collection("repos").document(REPO_ID).get().to_dict()
    done = drift._unpack(ref.collection("private").document(f"audit-{REPO_ID}").get().to_dict()["checked"])
    assert done == {} and "auditedAt" not in repo  # this page wasn't finished, so the next audit starts with it


# ---------- Connecting an AI ----------

def test_connect_switch_and_remove_any_ai(api, ws, monkeypatch):
    """Any provider and model can be saved and removed; the key is never sent back, and never reused for another address."""
    key = "gsk_test_" + "y" * 30
    monkeypatch.setattr(ai, "check_key", lambda c: None)
    code, _ = api("saveSettings", ai={"provider": "groq", "key": key, "model": "any/model-at-all"})
    w = ws_ref(ws).get().to_dict()
    assert code == 200 and w["settings"]["ai"] == {"provider": "groq", "label": "Groq", "model": "any/model-at-all"}
    assert key not in str(w) and api("integrationStatus")[1]["aiKey"] == "…yyyy"
    assert ai.stored_conn(drift.get_secrets(ws)).model == "any/model-at-all"
    assert api("saveSettings", ai={"provider": "groq", "model": "another"})[0] == 200  # same key, new model
    assert api("aiModels", ai={"provider": "custom", "baseUrl": "https://example.com/v1"})[0] == 400  # won't send it elsewhere
    monkeypatch.setattr(ai, "check_key", lambda c: "Groq rejected the AI key.")
    assert api("saveSettings", ai={"provider": "groq", "key": "bad", "model": "m"})[0] == 400
    assert ai.stored_conn(drift.get_secrets(ws)).model == "another"  # a failed change leaves the working one in place
    assert api("saveSettings", ai=None)[0] == 200 and api("integrationStatus")[1]["aiKey"] is None


def test_agent_test_is_stored_and_counted(api, add_flag, flag_doc, page, with_key, monkeypatch):
    path, line = page
    monkeypatch.setattr(ai, "agent_task", lambda **k: "Name the option.")
    monkeypatch.setattr(ai, "agent_answer", lambda task, page_text: "new_option_name" if "new_option_name" in page_text else "old_option_name")
    fid = add_flag(docsPath=path, before=line, after="Use `new_option_name`.")
    monkeypatch.setattr(drift.agenttest, "_pieces", lambda f: ({"old_option_name"}, {"new_option_name"}))
    code, res = api("agentTest", flagId=fid)
    assert code == 200 and not res["agentTest"]["before"]["ok"] and res["agentTest"]["after"]["ok"], res
    assert flag_doc(fid)["agentTest"]["task"] == "Name the option."
    nums = api("impact")[1]["allTime"]
    assert (nums["agentTasks"], nums["agentBefore"], nums["agentAfter"]) == (1, 0.0, 1.0)


# ---------- Asking about a flag ----------

def test_ask_flag_needs_a_key(api, add_flag, page):
    path, line = page
    fid = add_flag(docsPath=path, before=line, after="x")
    code, res = api("askFlag", flagId=fid, question="Why?")
    assert code == 400 and "Add your AI key" in res["error"]


def test_ask_flag_reads_the_page_and_code(api, add_flag, page, with_key, gh_reader, monkeypatch):
    path, line = page
    head = gh_reader.get(f"/repos/{DOCS_REPO}/commits/master")["sha"]
    tree = gh_reader.get(f"/repos/{DOCS_REPO}/git/trees/{head}", recursive=1)["tree"]
    code_file = drift.source_files(tree)[0]
    fid = add_flag(docsPath=path, before=line, after="x", codeFile=code_file, commitUrl=f"https://github.com/{DOCS_REPO}/commit/{head}")
    got = {}

    def fake(question, flag, page_text, cf, code_text, history):
        got.update(question=question, page_text=page_text, code_file=cf, code_text=code_text, history=history, key=ai._conn.get().key)
        return "Because the code changed."
    monkeypatch.setattr(ai, "answer_flag", fake)
    history = [{"role": "user", "text": "hi"}, {"role": "assistant", "text": "hello"}, "junk"]
    code, res = api("askFlag", flagId=fid, question="  Is this right?  ", history=history)
    assert code == 200 and res["answer"] == "Because the code changed."
    assert got["question"] == "Is this right?" and line in got["page_text"] and got["code_text"] and got["code_file"] == code_file
    assert got["history"] == history[:2] and got["key"].startswith("sk-ant-test-")
    assert api("askFlag", flagId=fid, question="   ")[0] == 400


def test_ask_flag_surfaces_ai_errors(api, add_flag, page, with_key, monkeypatch):
    path, line = page
    fid = add_flag(docsPath=path, before=line, after="x")

    def boom(*a, **k):
        raise ai.AiError("Your Anthropic account is out of credits.")
    monkeypatch.setattr(ai, "answer_flag", boom)
    code, res = api("askFlag", flagId=fid, question="Why?")
    assert code == 400 and "out of credits" in res["error"]


# ---------- AI spend cap ----------

def test_monthly_cap_blocks_ai(api, ws):
    assert api("saveSettings", aiMonthlyCapUsd=0.5)[0] == 400
    assert api("saveSettings", aiMonthlyCapUsd=5)[0] == 200
    ws_ref(ws).update({f"aiUsage.{ai.month_key()}.costUsd": 5.01})
    with ai.using_key("sk-ant-test", ws):
        with pytest.raises(ai.AiError, match="cap"):
            ai._check_cap()
    assert api("saveSettings", aiMonthlyCapUsd=None)[0] == 200
    with ai.using_key("sk-ant-test", ws):
        ai._check_cap()  # no cap: no error


# ---------- PR status from GitHub ----------

def test_sync_prs_against_real_pull_requests(api, add_flag, flag_doc, gh_reader):
    pulls = gh_reader.get(f"/repos/{DOCS_REPO}/pulls", state="all", per_page=30) or []
    merged = next((p for p in pulls if p.get("merged_at")), None)
    closed = next((p for p in pulls if p["state"] == "closed" and not p.get("merged_at")), None)
    open_ = next((p for p in pulls if p["state"] == "open"), None)
    if not (merged and open_):
        pytest.skip("the test repo needs one merged and one open PR")
    a = add_flag(docsPath="docs/a.md", before="b", after="a", status="pr_open", prUrl=merged["html_url"], prNumber=merged["number"])
    b = add_flag(docsPath="docs/a.md", before="b", after="a", status="pr_open", prUrl=open_["html_url"], prNumber=open_["number"])
    c = add_flag(docsPath="docs/a.md", before="b", after="a", status="pr_open", prUrl=closed["html_url"], prNumber=closed["number"]) if closed else None
    code, res = api("syncPrs")
    assert code == 200 and res["changed"] == (2 if closed else 1)
    assert flag_doc(a)["status"] == "merged" and flag_doc(a)["mergedAt"]
    assert flag_doc(b)["status"] == "pr_open"
    if c:
        assert flag_doc(c)["status"] == "open" and "prUrl" not in flag_doc(c)
