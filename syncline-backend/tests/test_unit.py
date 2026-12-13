"""Pure logic: no network, no database."""
import pytest
from fastapi import HTTPException

from app import ai, drift, webdocs


# ---------- Ignore rules ----------

@pytest.mark.parametrize("path,patterns,expected", [
    ("docs/internal/setup.md", ["docs/internal/**"], True),
    ("docs/internal/deep/a.md", ["docs/internal/**"], True),
    ("docs/internal/a.md", ["docs/internal/"], True),
    ("docs/internals.md", ["docs/internal/**"], False),
    ("src/api.generated.ts", ["*.generated.ts"], True),
    ("src/deep/x.generated.ts", ["**/*.generated.ts"], True),
    ("docs/guide.md", ["docs/internal/**", "*.gen.md"], False),
    ("docs/guide.md", [], False),
    ("docs/guide.md", None, False),
    ("docs/guide.md", ["  ", ""], False),
    ("scripts/release.py", ["/scripts/**"], True),
])
def test_ignored(path, patterns, expected):
    assert drift.ignored(path, patterns) is expected


# ---------- Proof matching ----------

def test_quote_in_needs_every_line():
    text = "a = 1\nb = 2\nc = 3\n"
    assert drift._quote_in("a = 1\n  b = 2", text)
    assert not drift._quote_in("a = 1\nz = 9", text)
    assert not drift._quote_in("   \n", text)


def test_line_of():
    text = "one\ntwo\nthree\n"
    assert drift._line_of(text, "three") == 3
    assert drift._line_of(text, "  two\nmissing") == 2
    assert drift._line_of(text, "nope") is None


def test_patch_line_counts_new_file_lines():
    patch = "@@ -10,3 +20,4 @@ def f():\n context\n-removed\n+added line\n more\n@@ -50 +61,2 @@\n+late = True\n"
    assert drift._patch_line(patch, "context") == 20
    assert drift._patch_line(patch, "added line") == 21
    assert drift._patch_line(patch, "late = True") == 61
    assert drift._patch_line(patch, "removed") is None


def test_evidence_only_when_quote_is_real():
    patches = {"app/x.py": "@@ -1 +1,2 @@\n+TIMEOUT = 10\n"}
    good = drift._evidence({"codeFile": "app/x.py", "codeQuote": "TIMEOUT = 10"}, "o/r", "sha1", patches=patches)
    assert good["codeUrl"] == "https://github.com/o/r/blob/sha1/app/x.py#L1"
    assert drift._evidence({"codeFile": "app/x.py", "codeQuote": "TIMEOUT = 30"}, "o/r", "sha1", patches=patches) == {}
    assert drift._evidence({"codeFile": "other.py", "codeQuote": "TIMEOUT = 10"}, "o/r", "sha1", patches=patches) == {}
    assert drift._evidence({"codeFile": "", "codeQuote": ""}, "o/r", "sha1") == {}


# ---------- Applying fixes ----------

def test_apply_statement_and_missing_text():
    f = {"kind": "statement", "before": "timeout is 30s", "after": "timeout is 10s", "docsPath": "a.md"}
    assert drift._apply("The timeout is 30s here. timeout is 30s", f, "a.md") == "The timeout is 10s here. timeout is 30s"
    assert drift._apply("already fixed", f, "a.md") is None
    assert drift._apply(None, f, "a.md") is None


def test_apply_undocumented_appends_or_creates():
    f = {"kind": "undocumented", "before": "", "after": "## New thing\nIt works.\n\n", "docsPath": "docs/new.md"}
    assert drift._apply(None, f, "docs/new.md") == "## New thing\nIt works.\n"
    assert drift._apply("# Page\n\n", f, "docs/new.md") == "# Page\n\n## New thing\nIt works.\n"
    assert drift._apply("# Other", f, "docs/other.md") is None  # only on its own page


def test_pr_body_lists_every_page():
    body = drift._pr_body([("1", {"title": "T", "reason": "R", "docsPath": "a.md", "alsoOn": ["b.md"], "before": "x", "after": "y",
                                  "codeFile": "c.py", "codeUrl": "https://u"})])
    assert "`a.md`, `b.md`" in body and "- x\n+ y" in body and "[c.py](https://u)" in body


# ---------- Diffs ----------

def test_diff_text_skips_lockfiles_and_ignored():
    files = [
        {"filename": "package-lock.json", "status": "modified", "patch": "+x"},
        {"filename": "src/gen/api.generated.ts", "status": "modified", "patch": "+y"},
        {"filename": "src/app.ts", "status": "modified", "patch": "+z"},
        {"filename": "logo.png", "status": "added"},
    ]
    diff, patches = drift._diff_text(files, 4, ["*.generated.ts"])
    assert list(patches) == ["src/app.ts"] and "src/app.ts" in diff


def test_diff_text_stops_at_limit(monkeypatch):
    monkeypatch.setattr(drift, "MAX_DIFF_CHARS", 50)
    files = [{"filename": f"f{i}.py", "status": "modified", "patch": "+" + "x" * 30} for i in range(5)]
    diff, _ = drift._diff_text(files, 5)
    assert "diff stops here" in diff and "5 files changed" in diff


def test_doc_pages_filter():
    tree = [{"type": "blob", "path": p} for p in ["docs/a.md", "docs/CHANGELOG.md", "docs/node_modules/x.md", "README.md", "docs/b.mdx", "docsextra/c.md"]]
    assert drift.doc_pages(tree, "docs") == ["docs/a.md", "docs/b.mdx"]
    assert drift.suggest_docs_folder(tree) == "docs"


def test_docs_url():
    site = {"baseUrl": "https://docs.acme.dev/", "path": "docs"}
    assert drift._docs_url(site, "docs/guides/setup.md") == "https://docs.acme.dev/guides/setup"
    assert drift._docs_url(site, "docs/index.mdx") == "https://docs.acme.dev"
    assert drift._docs_url({"baseUrl": ""}, "docs/a.md") is None


# ---------- Fixed by hand ----------

class FakeDocs:
    def __init__(self, pages):
        self._p = pages

    def pages(self):
        return list(self._p)  # a page mapped to None is listed but can't be read right now

    def text(self, p):
        return self._p.get(p)


def test_still_wrong():
    d = FakeDocs({"a.md": "the limit is 5", "b.md": "the limit is 5 too", "listed-but-unreadable.md": None})
    st = lambda **f: drift.still_wrong(d, {"kind": "statement", **f})  # noqa: E731
    assert st(docsPath="a.md", before="the limit is 5") is True
    assert st(docsPath="a.md", before="the limit is 9") is False
    # gone from its page but still repeated on another page: not fixed yet
    assert st(docsPath="a.md", before="limit is 5 too", alsoOn=["b.md"]) is True
    # page listed but unreadable right now: don't guess
    assert st(docsPath="listed-but-unreadable.md", before="x") is None
    # page deleted from the docs entirely: the wrong text is gone
    assert st(docsPath="deleted.md", before="x") is False


def test_still_wrong_undocumented():
    d = FakeDocs({"docs/feature.md": "# Feature\n\n## Webhooks\nSend events."})
    f = {"kind": "undocumented", "docsPath": "docs/feature.md", "after": "\n## Webhooks\nAll about webhooks."}
    assert drift.still_wrong(d, f) is False  # someone added the section
    assert drift.still_wrong(d, {**f, "after": "## Retries\n..."}) is True
    assert drift.still_wrong(d, {**f, "docsPath": "docs/new.md"}) is True


# ---------- Published sites: SSRF guard ----------

@pytest.mark.parametrize("url", ["http://example.com", "ftp://x", "javascript:alert(1)", "example.com"])
def test_webdocs_needs_https(url):
    with pytest.raises(HTTPException):
        webdocs.normalize(url)


@pytest.mark.parametrize("url", ["https://localhost/", "https://127.0.0.1/", "https://10.0.0.5/", "https://169.254.169.254/latest/meta-data", "https://[::1]/"])
def test_webdocs_refuses_private_hosts(url):
    with pytest.raises(HTTPException) as e:
        webdocs.fetch(url)
    assert e.value.status_code == 400


# ---------- AI metering ----------

class Usage:
    input_tokens = 1_000_000
    output_tokens = 100_000
    cache_read_input_tokens = 0
    cache_creation_input_tokens = 0


def test_cost_estimate(monkeypatch):
    monkeypatch.setattr(ai, "MODEL", "claude-opus-5-5")
    monkeypatch.setattr(ai, "GATEWAY", False)
    assert ai.cost_usd(Usage()) == pytest.approx(4.0 + 2.0)


def test_gateway_json_is_unwrapped():
    assert ai._json_only('Here you go:\n```json\n{"paths": ["a.md"]}\n```') == '{"paths": ["a.md"]}'


def test_no_key_means_no_client():
    with ai.using_key(None):
        assert not ai.has_key()
        with pytest.raises(ai.AiError):
            ai.client()
    with ai.using_key("sk-ant-test"):
        assert ai.has_key()
    assert not ai.has_key()


def test_client_builds_with_a_key():
    with ai.using_key("sk-ant-test-key-for-construction-only-0000000000", None):
        assert ai.client() is not None
