"""The full audit: a claim that something isn't in the code must be certain, and every finding must survive attempts to disprove it."""
import io
import tarfile

import pytest

from app import ai, audit
from app.analyze import StaticDocs, trim_page
from app.codeindex import CodeIndex, Snapshot

CODE = {
    "src/chat/config.ts": 'export const chatTimeoutMs = 10000;\nexport const maxRetryCount = 5;\nexport const baseUrl = "https://api.acme.test/v1";\n',
    "src/video/config.ts": 'export const videoTimeoutMs = 90000;\nexport const videoBaseUrl = "https://api.acme.test/v2";\n',
    "src/env.py": 'prefix = "ACME_PLUGIN_"\nos.environ[prefix + name]\nretry_window_days = 3\n',
}
PAGE = """# Chat

Set `chatTimeoutMs`, `maxRetryCount` and `baseUrl`. The default timeout is 30000 ms.

## Options

| Option | Use |
| --- | --- |
| `legacyRetryMode` | Retries the old way |

`retryWindowDays` keeps failures. `ACME_PLUGIN_COLOR` sets a colour.

`oldChatMode` was removed in 2.0.
"""


@pytest.fixture
def index(tmp_path):
    for p, t in CODE.items():
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text(t)
    (tmp_path / "CHANGELOG.md").write_text("legacyRetryMode is gone")
    return CodeIndex([Snapshot("acme/app", tmp_path)])


def auditor(index, page=PAGE):
    return audit.Auditor(repo="acme/app", docs=StaticDocs({"docs/chat.md": page}), index=index)


def flag(**kw):
    return {"kind": "statement", "title": "t", "reason": "r", "severity": "medium", "before": "The default timeout is 30000 ms.",
            "after": "The default timeout is 10000 ms.", "codeFile": "src/chat/config.ts", "codeQuote": "export const chatTimeoutMs = 10000;", **kw}


def run_page(monkeypatch, index, f, verdict="correct", after="", page=PAGE, blind=True):
    seen = []
    monkeypatch.setattr(ai, "audit_page", lambda **k: [dict(f)])
    monkeypatch.setattr(ai, "disprove", lambda **k: (seen.append(k), {"verdict": verdict, "after": after, "why": "w"})[1])
    monkeypatch.setattr(ai, "blind_check", lambda **k: blind)
    a = auditor(index, page)
    return list(a.check_page("docs/chat.md")), a, seen


def test_only_names_found_nowhere_are_missing(index):
    (p,) = audit.missing_passages(PAGE, index)
    # Not the snake_case spelling of a real option, a name built from a prefix in the code, or one the page says is gone.
    assert p["names"] == ["legacyRetryMode"]


def test_names_the_page_defines_itself_are_not_missing(index):
    """From a real audit: `run_batch` was defined in one sample and used in the next, and got flagged."""
    page = PAGE + """
```python
async def run_batch(prompts, batch_label):
    worker_result, other_result = go(prompts)
```

```python
run_batch([prompt])
```

Then call `run_batch(prompts)` with a `batch_label` and read `worker_result`.
"""
    assert [p["names"] for p in audit.missing_passages(page, index)] == [["legacyRetryMode"]]


def test_long_sample_lines_are_read_in_linear_time():
    import time
    t = time.time()
    audit.own_names("```\n" + "word " * 20_000 + "\n" + "a, " * 20_000 + "\n```\n")
    assert time.time() - t < 3


def test_a_fix_does_not_repeat_the_line_next_to_it(monkeypatch, index):
    page = PAGE + "\n```ts\nfunction go() {\n  set(30000);\n}\n```\n"
    f = flag(before="  set(30000);", after="function go() {\n  set(10000);\n}")
    (out,), *_ = run_page(monkeypatch, index, f, page=page)
    assert out["after"] == "  set(10000);"


def test_nothing_is_called_missing_from_an_incomplete_index(index):
    index.complete = False
    assert not index.missing("legacyRetryMode") and audit.missing_passages(PAGE, index) == []


def test_pages_about_another_product_are_left_alone(index):
    other = "Use `awsAccessKey`, `awsRegionName`, `awsBucketName`, `awsRoleArn` and `chatTimeoutMs`."
    assert audit.missing_passages(other, index) == []


def test_a_proven_finding_is_kept(monkeypatch, index):
    out, a, seen = run_page(monkeypatch, index, flag())
    assert [f["confidence"] for f in out] == ["high"] and out[0]["verified"] and out[0]["docsPath"] == "docs/chat.md"
    assert "30000" in seen[0]["searches"] and "chatTimeoutMs" in seen[0]["code_context"]


@pytest.mark.parametrize("change,stat", [
    ({"before": "The default timeout is 30 s."}, "unproven"),                 # not on the page
    ({"codeQuote": "export const chatTimeoutMs = 12000;"}, "unproven"),       # not in the code
    ({"codeFile": "src/nope.ts"}, "unproven"),
    ({"codeFile": "../../etc/passwd"}, "unproven"),
    ({"after": "The default timeout is 90000 ms."}, "ungrounded"),            # a real value, from another file
    ({"after": "The default timeout is `chatTimeoutSeconds`."}, "ungrounded"),  # a made-up name
])
def test_unprovable_findings_are_dropped_without_a_review(monkeypatch, index, change, stat):
    out, a, seen = run_page(monkeypatch, index, flag(**change))
    assert out == [] and seen == [] and a.stats[stat] == 1


def test_claiming_a_real_name_does_not_exist_is_dropped(monkeypatch, index):
    out, a, seen = run_page(monkeypatch, index, flag(before="Set `chatTimeoutMs`, `maxRetryCount` and `baseUrl`.", after="Set `chatTimeoutMs` and `baseUrl`."))
    assert out == [] and seen == [] and a.stats["disproved"] == 1


def test_the_review_can_reject_or_correct_but_not_invent(monkeypatch, index):
    assert run_page(monkeypatch, index, flag(), "wrong")[0] == []
    out, *_ = run_page(monkeypatch, index, flag(), "fix", "The default timeout is 10000 ms (10 seconds).".replace(" (10 seconds)", ""))
    assert out[0]["after"] == "The default timeout is 10000 ms."
    assert run_page(monkeypatch, index, flag(), "fix", "The default timeout is 45000 ms.")[0] == []


def test_missing_name_must_be_gone_from_the_fix(monkeypatch, index):
    row = "| `legacyRetryMode` | Retries the old way |"
    monkeypatch.setattr(ai, "disprove", lambda **k: {"verdict": "correct", "after": "", "why": "w"})
    for after, kept in (("", 1), (row.replace("old", "legacy"), 0)):
        monkeypatch.setattr(ai, "judge_names", lambda **k: [flag(before=row, after=after, codeFile="", codeQuote="")])
        a = auditor(index)
        assert len(list(a.check_names("docs/chat.md", audit.missing_passages(PAGE, index)))) == kept


def test_one_bad_page_does_not_end_the_audit(monkeypatch, index):
    a = auditor(index)

    def down(**k):
        raise ai.AiError("slow")
    monkeypatch.setattr(ai, "judge_names", down)
    monkeypatch.setattr(ai, "audit_page", down)
    assert list(a.run(5)) == [] and a.stats["failedPages"] == 2


def test_tarball_never_writes_outside_its_folder(tmp_path):
    path = tmp_path / "r.tgz"
    with tarfile.open(path, "w:gz") as t:
        for name in ("repo-1/src/a.ts", "repo-1/../../evil.ts", "repo-1/logo.png"):
            m = tarfile.TarInfo(name)
            m.size = 12
            t.addfile(m, io.BytesIO(b"const abc=1;"))
        link = tarfile.TarInfo("repo-1/passwd")
        link.type, link.linkname = tarfile.SYMTYPE, "/etc/passwd"
        t.addfile(link)
    s = Snapshot.from_tarball("a/b", path)
    try:
        assert s.files == ["src/a.ts"] and s.read("passwd") is None and s.read("../x") is None
        assert not (s.root.parent / "evil.ts").exists()
    finally:
        s.close()
    assert not s.root.exists()


def test_trim_page_keeps_the_sections_that_matter():
    text = "# A\n" + "filler words\n" * 200 + "## B\nThe max_retries default is 5.\n## C\n" + "other\n" * 200
    out = trim_page(text, {"max_retries"}, 800)
    assert "The max_retries default is 5." in out and len(out) < 1000 and "left out" in out
    assert trim_page("short", set(), 800) == "short"


def test_a_used_up_plan_stops_at_once_and_the_next_run_carries_on(monkeypatch, index):
    pages = {f"docs/{n}.md": PAGE for n in "abc"}
    calls = []

    monkeypatch.setattr(ai, "parallel", lambda: 1)

    def judge(**k):
        calls.append(k["page_path"])
        if len(calls) == 2:
            raise ai.AiLimit("used up")
        return []
    monkeypatch.setattr(ai, "judge_names", judge)
    monkeypatch.setattr(ai, "audit_page", lambda **k: [])
    a = audit.Auditor(repo="acme/app", docs=StaticDocs(pages), index=index)
    with pytest.raises(ai.AiLimit):
        list(a.run(5))
    assert set(a.checked) == {"names:docs/a.md"}
    b = audit.Auditor(repo="acme/app", docs=StaticDocs(pages), index=index, checked=a.checked)
    list(b.run(5))
    assert calls == ["docs/a.md", "docs/b.md", "docs/b.md", "docs/c.md"] and len(b.checked) == 6


def test_only_what_changed_is_read_again_and_every_page_gets_its_turn(monkeypatch, index):
    pages = {f"docs/{n}.md": PAGE + n for n in "abcd"}
    read = []
    monkeypatch.setattr(ai, "judge_names", lambda **k: [])
    monkeypatch.setattr(ai, "audit_page", lambda **k: (read.append(k["page_path"]), [])[1])
    memory = {}

    def run(limit):
        read.clear()
        a = audit.Auditor(repo="acme/app", docs=StaticDocs(pages), index=index, checked=memory)
        list(a.run(limit))
        return sorted(read), a.stats
    first, stats = run(3)
    assert len(first) == 3 and stats["waiting"] == 1
    second, stats = run(3)
    assert len(second) == 1 and not set(first) & set(second) and stats["upToDate"] == 3
    assert run(3)[0] == []
    pages["docs/b.md"] += " Now `baseUrl` too."
    assert run(3)[0] == ["docs/b.md"]
    (index.snaps["acme/app"].root / "src/chat/config.ts").write_text(CODE["src/chat/config.ts"].replace("10000", "20000"))
    index._text.clear()
    assert run(None)[0] == sorted(pages)  # the code behind all of them changed


def test_pages_run_at_once_with_the_workspace_s_own_key(monkeypatch, index):
    import threading
    pages = {f"docs/{n}.md": PAGE for n in "abc"}
    together = threading.Barrier(3, timeout=10)

    def page(**k):
        together.wait()  # only passes when three pages are being read at the same time
        assert ai.model_id().endswith("|m")
        return []
    monkeypatch.setattr(ai, "judge_names", lambda **k: [])
    monkeypatch.setattr(ai, "audit_page", page)
    monkeypatch.setattr(ai, "parallel", lambda: 3)
    from app.providers import Conn
    with ai.using_key(Conn("groq", "Groq", "m", "openai", "https://x.test/v1", "k")):
        a = audit.Auditor(repo="acme/app", docs=StaticDocs(pages), index=index)
        list(a.run())
    assert a.stats["aiPages"] == 3 and a.stats["failedPages"] == 0


def test_a_mistake_the_parser_proves_is_fixed_and_kept(monkeypatch, tmp_path):
    (tmp_path / "acme").mkdir()
    (tmp_path / "acme/__init__.py").write_text("from .client import Client\n")
    (tmp_path / "acme/client.py").write_text("class Client:\n    def __init__(self, api_key, *, retries=3):\n        pass\n")
    ix = CodeIndex([Snapshot("acme/app", tmp_path)])
    page = "# Start\n\n```python\nfrom acme import Client\nc = Client(api_key=key, max_attempts=3)\n```\n"
    line = "c = Client(api_key=key, max_attempts=3)"
    reviews = []
    monkeypatch.setattr(ai, "disprove", lambda **k: (reviews.append(k["searches"]), {"verdict": "correct", "after": "", "why": "w"})[1])
    monkeypatch.setattr(ai, "blind_check", lambda **k: True)
    for after, kept in (("c = Client(api_key=key, retries=3)", 1), ("c = Client(api_key=key, max_attempts=5)", 0), ("c = Client(api_key=key, tries=3)", 0)):
        monkeypatch.setattr(ai, "fix_proven", lambda **k: [{"id": 0, **flag(before=line, after=after, codeFile="acme/client.py", codeQuote="def __init__(self, api_key, *, retries=3):")}])
        a = audit.Auditor(repo="acme/app", docs=StaticDocs({"docs/start.md": page}), index=ix)
        out = list(a.check_proven("docs/start.md", a.checker.page(page)))
        assert len(out) == kept, after
    assert "takes no argument called `max_attempts`" in reviews[0] and len(reviews) == 1


def test_quotes_with_lookalike_characters_are_matched_to_the_page(monkeypatch, index):
    page = PAGE + "\nThe re-try  window default is 9 days.\n"
    f = flag(before="The re\u2011try window\u00a0default is 9 days.", after="The re\u2011try window default is 3 days.",
             codeFile="src/env.py", codeQuote="retry_window_days = 3")
    (out,), *_ = run_page(monkeypatch, index, f, page=page)
    assert out["before"] == "The re-try  window default is 9 days." and out["after"] == "The re-try window default is 3 days."


def test_the_ai_is_shown_where_a_value_is_set(tmp_path):
    """The page names an option; its value sits in a constant, in a file that never mentions the page's other words."""
    files = {
        "plugins/acme/schema.ts": "maxBatchSize: z.number().optional(),\n" + "const filler = other(thing);\n" * 300,
        "plugins/acme/limits.ts": "// limits\nexport const DEFAULT_MAX_BATCH_SIZE = 250;\n" + "const pad = other(thing);\n" * 300,
        "plugins/zeta/limits.ts": "export const ZETA_MAX_BATCH_SIZE = 7;\n" + "const pad = other(thing);\n" * 300,
        ".github/workflows/acme.yml": "maxBatchSize: 1\n" * 300,
    }
    for p, t in files.items():
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text(t)
    ix = CodeIndex([Snapshot("acme/app", tmp_path)])
    ev = ix.evidence("acme/app", {"maxBatchSize"}, 1500, page="docs/plugins/acme.md", text="`maxBatchSize` (default 100)")
    assert "DEFAULT_MAX_BATCH_SIZE = 250" in ev["plugins/acme/limits.ts"] and sum(map(len, ev.values())) < 2500
    assert ".github/workflows/acme.yml" not in ev


def test_a_fix_the_blind_check_does_not_pick_is_dropped(monkeypatch, index):
    out, a, _ = run_page(monkeypatch, index, flag(), blind=False)
    assert out == [] and a.stats["disproved"] == 1


def test_blind_check_hides_which_version_is_the_docs(monkeypatch):
    sent = []
    monkeypatch.setattr(ai, "_call_json", lambda s, c, **k: (sent.append(c), {"pick": "A", "why": ""})[1])
    kw = dict(repo="r", page_path="p", heading="", code_context="c", searches="s")
    assert ai.blind_check(before="even", after="fixed", **kw) and not ai.blind_check(before="odd", after="fixed", **kw)
    assert "before" not in sent[0] and "fix>" not in sent[0]


def test_a_review_in_the_wrong_shape_is_asked_again(monkeypatch):
    replies = [{"oops": 1}, {"verdicts": [{"verdict": "correct", "why": "w"}]}]
    monkeypatch.setattr(ai, "_call_json", lambda *a, **k: replies.pop(0))
    assert ai.disprove(repo="r", page_path="p", context="", finding={}, code_context="", searches="")["verdict"] == "correct"


def test_what_was_proven_survives_a_dropped_connection(monkeypatch, index):
    replies = [[flag()], ai.AiError("Couldn't reach the AI.")]

    def page(**k):
        r = replies.pop(0)
        if isinstance(r, Exception):
            raise r
        return r
    monkeypatch.setattr(ai, "audit_page", page)
    monkeypatch.setattr(ai, "judge_names", lambda **k: [])
    monkeypatch.setattr(ai, "disprove", lambda **k: {"verdict": "correct", "after": "", "why": "w"})
    monkeypatch.setattr(ai, "blind_check", lambda **k: True)
    monkeypatch.setattr(audit.Auditor, "_sections", lambda self, t: [PAGE, PAGE])
    a = auditor(index)
    assert len(list(a.run(5))) == 1 and "page:docs/chat.md" not in a.checked and "names:docs/chat.md" in a.checked


def test_names_from_a_linked_site_are_not_missing(index):
    """From a real audit: fields of an upstream API, on a line linking to that API's guide, got flagged as gone from the code."""
    page = PAGE + "\nResults can include `image_url`, `thumbnail_url` and `caption`. See the [upstream guide](https://platform.example.com/docs/search).\n"
    assert [p["names"] for p in audit.missing_passages(page, index)] == [["legacyRetryMode"]]
    # A link back to this repo's own code doesn't hand the names to anyone else.
    own = PAGE + "\nCall `legacyRetryMode` ([source](https://github.com/acme/sdk/blob/main/x.py)).\n"
    assert "legacyRetryMode" in sum((p["names"] for p in audit.missing_passages(own, index, repo="acme/sdk")), [])
