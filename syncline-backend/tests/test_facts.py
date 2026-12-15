"""The rule layer and the analysis pipeline, offline: no AI, no network."""
import pytest

from app import ai, analyze as an, facts
from evals.cases import CASES, DOCS

DOCS_ = an.StaticDocs(DOCS)
POSITIVE = [c for c in CASES if c.get("expect")]
NEGATIVE = [c for c in CASES if not c.get("expect")]


@pytest.mark.parametrize("case", POSITIVE, ids=lambda c: c["id"])
def test_rules_find_the_broken_page(case):
    """Whatever the AI's page picker does, every page a change breaks is read."""
    pages = facts.pages_mentioning(facts.extract(case["diff"]), DOCS_)
    for exp in case["expect"]:
        if not exp.get("undocumented"):
            assert exp["page"] in pages


@pytest.mark.parametrize("case", NEGATIVE, ids=lambda c: c["id"])
def test_rules_stay_quiet_on_harmless_changes(case):
    fx = facts.extract(case["diff"])
    assert facts.pages_mentioning(fx, DOCS_) == []
    assert facts.rule_flags(fx, DOCS_) == []


def test_rule_flags_are_exact_and_fixable():
    """Every rule flag quotes a real line, matches an expected breakage, and its fix applies."""
    total = 0
    for c in POSITIVE:
        for r in facts.rule_flags(facts.extract(c["diff"]), DOCS_):
            total += 1
            assert r["before"] in DOCS[r["docsPath"]]
            assert any(e.get("before") and e["before"] in r["before"] and e["page"] == r["docsPath"] for e in c["expect"]), (c["id"], r)
            assert r["after"] != r["before"]
    assert total >= 5


def test_rules_ignore_plain_words():
    """`refund` was renamed, but the word "refund" in a sentence is left alone: only code is rewritten."""
    case = next(c for c in CASES if c["id"] == "method-renamed")
    (r,) = facts.rule_flags(facts.extract(case["diff"]), DOCS_)
    assert r["after"] == "To refund a payment, call `client.refund_payment(payment_id)`."


def test_rename_still_in_use_is_not_flagged_by_rules():
    case = next(c for c in CASES if c["id"] == "query-param-renamed")
    fx = facts.extract(case["diff"])
    assert fx and not fx[0]["gone"]  # `limit` is still used in the new code
    assert facts.rule_flags(fx, DOCS_) == []


def test_test_files_are_ignored():
    diff = "--- tests/test_x.py (modified)\n@@ -1 +1 @@\n-ACME_TOKEN = 'a'\n+ACME_API_KEY = 'a'\n"
    assert facts.extract(diff) == []


def test_grounded():
    diff = "--- a.py (modified)\n@@ -1 +1 @@\n-DEFAULT_TIMEOUT = 30\n+DEFAULT_TIMEOUT = 10\n"
    ok = {"before": "| Timeout | 30 seconds |", "after": "| Timeout | 10 seconds |"}
    made_up = {"before": "| Timeout | 30 seconds |", "after": "| Timeout | 15 seconds |"}
    assert facts.grounded(ok, diff)
    assert not facts.grounded(made_up, diff)
    assert facts.grounded({"before": "Call `a()`.", "after": "Call `a()` first."}, diff)  # prose-only edits are fine


def test_split_diff_keeps_files_whole():
    files = [f"--- f{i}.py (modified)\n@@ -1 +1 @@\n-x = {i}\n+x = {i + 1}\n" + ("# pad\n" * 50) for i in range(10)]
    parts = an.split_diff("".join(files), size=800)
    assert len(parts) > 1
    assert "".join(parts) == "".join(files)
    assert all(p.startswith("--- ") for p in parts)


def _stub(monkeypatch, flags, missing=(), verdicts=None):
    monkeypatch.setattr(ai, "pick_pages", lambda *a, **k: [])
    monkeypatch.setattr(ai, "find_flags", lambda **k: (list(flags), list(missing)))
    monkeypatch.setattr(ai, "verify_flags", lambda **k: verdicts if verdicts is not None else {})


def _run(case_id):
    c = next(c for c in CASES if c["id"] == case_id)
    return an.analyze(repo=c["repo"], diff=c["diff"], messages=c["messages"], docs=DOCS_)


def test_rule_net_catches_what_the_ai_missed(monkeypatch):
    _stub(monkeypatch, [], verdicts={0: {"verdict": "correct", "after": "", "why": ""}})
    res = _run("cli-flag-renamed")
    (f,) = res["flags"]
    assert f["source"] == "rule" and "--plan" in f["after"] and f["confidence"] == "high"


def test_review_rejects_a_wrong_ai_flag(monkeypatch):
    wrong = {"kind": "statement", "docsPath": "docs/limits.md", "before": "Each API key can make 60 requests per minute.",
             "after": "Each API key can make 60 requests per second.", "title": "t", "reason": "r", "severity": "medium",
             "codeFile": "api/limits.py", "codeQuote": "REQUESTS_PER_MINUTE = 60"}
    _stub(monkeypatch, [wrong], verdicts={0: {"verdict": "wrong", "after": "", "why": "docs already say 60"}})
    res = _run("docs-already-right")
    assert res["flags"] == [] and res["stats"]["rejected"] == 1


def test_review_completes_a_partial_fix(monkeypatch):
    """The rule renames refund -> refund_payment; the review adds the new required reason."""
    fixed = "To refund a payment, call `client.refund_payment(payment_id, reason)`."
    _stub(monkeypatch, [], verdicts={0: {"verdict": "fix", "after": fixed, "why": "reason is required"}})
    res = _run("method-renamed")
    (f,) = res["flags"]
    assert f["after"] == fixed and f["confidence"] == "high" and res["stats"]["corrected"] == 1


def test_review_cant_smuggle_in_made_up_values(monkeypatch):
    ai_flag = {"kind": "statement", "docsPath": "docs/configuration.md", "before": "| Timeout | 30 seconds | Pass `timeout=` to `Client` to change it. |",
               "after": "| Timeout | 10 seconds | Pass `timeout=` to `Client` to change it. |", "title": "t", "reason": "r",
               "severity": "medium", "codeFile": "acme/config.py", "codeQuote": "DEFAULT_TIMEOUT = 10  # seconds"}
    _stub(monkeypatch, [ai_flag], verdicts={0: {"verdict": "fix", "after": ai_flag["after"].replace("10", "15"), "why": ""}})
    (f,) = _run("default-value")["flags"]
    assert "10 seconds" in f["after"]  # the ungrounded "correction" was refused


def test_unproven_quotes_are_dropped(monkeypatch):
    ghost = {"kind": "statement", "docsPath": "docs/configuration.md", "before": "Timeout is 30s", "after": "Timeout is 10s",
             "title": "t", "reason": "r", "severity": "low", "codeFile": "x", "codeQuote": "x"}
    _stub(monkeypatch, [ghost])
    res = _run("default-value")
    assert res["stats"]["unproven"] == 1
    assert all(f["before"] != "Timeout is 30s" for f in res["flags"])


def test_review_outage_keeps_findings(monkeypatch):
    _stub(monkeypatch, [])

    def down(**k):
        raise ai.AiError("rate limit")
    monkeypatch.setattr(ai, "verify_flags", down)
    (f,) = _run("env-var-renamed")["flags"]
    assert f["confidence"] == "high" and f["verified"] is None if "verified" in f else True


def test_value_rule_changes_only_the_default():
    case = next(c for c in CASES if c["id"] == "sdk-default-and-new-option")
    (r,) = facts.value_flags(facts.extract(case["diff"]), DOCS_)
    assert r["after"] == '| `region` | `"eu"` | `"us"` or `"eu"`. |'


def test_value_rule_flag_needs_the_review(monkeypatch):
    """A value flag the second review rejects is dropped; one it confirms is high confidence."""
    _stub(monkeypatch, [], verdicts={0: {"verdict": "wrong", "after": "", "why": "internal"}})
    assert _run("default-value")["flags"] == []
    _stub(monkeypatch, [], verdicts={0: {"verdict": "correct", "after": "", "why": ""}})
    (f,) = _run("default-value")["flags"]
    assert f["source"] == "rule-value" and f["confidence"] == "high"


def test_stray_backticks_in_a_fix_do_not_crash_grounding():
    """A model's fix with unmatched or doubled backticks once sent grounding into endless recursion."""
    from app import facts
    diff = "+++ b/app/x.py\n-TIMEOUT = 30\n+TIMEOUT = 45\n"
    for after in ["Timeout is ` 45", "Set `` `TIMEOUT` `` to 45", "`", "``", "use `TIMEOUT = 45"]:
        facts.grounded({"before": "Timeout is 30", "after": after}, diff)


def test_one_change_is_reported_once(monkeypatch):
    """A "missing" item citing the same code as a fix on the same page is the same change: it is dropped."""
    quote = "def refund_payment(self, payment_id: str, reason: str) -> dict:"
    fix = {"kind": "statement", "docsPath": "docs/payments.md", "before": "To refund a payment, call `client.refund(payment_id)`.",
           "after": "To refund a payment, call `client.refund_payment(payment_id, reason)`.", "title": "t", "reason": "r",
           "severity": "high", "codeFile": "acme/client.py", "codeQuote": quote}
    dup = {"docsPath": "docs/payments.md", "title": "New reason argument", "reason": "r", "severity": "medium",
           "after": "Pass a `reason`.", "codeFile": "acme/client.py", "codeQuote": quote}
    other_page = {**dup, "docsPath": "docs/new.md"}
    _stub(monkeypatch, [fix], [dup, other_page])
    res = _run("method-renamed")
    assert len(res["flags"]) == 1 and [m["docsPath"] for m in res["missing"]] == ["docs/new.md"]
    assert res["stats"]["duplicates"] == 1


def test_a_fix_cannot_swap_in_a_value_the_code_never_had(monkeypatch):
    """TypeScript gained maxRetries=2; the Python page's "Retries | 3" was never the code's old value: dropped."""
    wrong = {"kind": "statement", "docsPath": "docs/configuration.md",
             "before": "| Retries | 3 | Failed requests are retried with backoff. |",
             "after": "| Retries | 2 | Failed requests are retried with backoff. |", "title": "t", "reason": "r",
             "severity": "high", "codeFile": "src/client.ts", "codeQuote": "this.maxRetries = opts.maxRetries ?? 2;"}
    _stub(monkeypatch, [wrong], verdicts={0: {"verdict": "correct", "after": "", "why": ""}})
    res = _run("sdk-default-and-new-option")
    assert all(f["docsPath"] != "docs/configuration.md" for f in res["flags"]) and res["stats"]["valueUnproven"] == 1


def test_a_real_value_change_still_passes(monkeypatch):
    ok = {"kind": "statement", "docsPath": "docs/configuration.md",
          "before": "| Timeout | 30 seconds | Pass `timeout=` to `Client` to change it. |",
          "after": "| Timeout | 10 seconds | Pass `timeout=` to `Client` to change it. |", "title": "t", "reason": "r",
          "severity": "high", "codeFile": "acme/config.py", "codeQuote": "DEFAULT_TIMEOUT = 10  # seconds"}
    _stub(monkeypatch, [ok], verdicts={0: {"verdict": "correct", "after": "", "why": ""}})
    res = _run("default-value")
    assert [f["after"] for f in res["flags"]] == [ok["after"]]


def test_reworded_duplicate_of_a_fix_is_dropped(monkeypatch):
    fix = {"kind": "statement", "docsPath": "docs/payments.md", "before": "To refund a payment, call `client.refund(payment_id)`.",
           "after": "To refund a payment, call `client.refund_payment(payment_id, reason)`.", "title": "t", "reason": "r",
           "severity": "high", "codeFile": "acme/client.py", "codeQuote": "return self._post(...)"}
    dup = {"docsPath": "docs/payments.md", "title": "New refund_payment method", "reason": "r", "severity": "medium",
           "after": "Use `client.refund_payment(...)`.", "codeFile": "acme/client.py",
           "codeQuote": "def refund_payment(self, payment_id: str, reason: str) -> dict:"}
    _stub(monkeypatch, [fix], [dup])
    assert _run("method-renamed")["missing"] == []


def test_new_text_with_backslashes_is_inserted_literally():
    """A renamed value like a Windows path or regex once crashed the rules ("bad escape")."""
    from app import facts
    from app.analyze import StaticDocs
    diff = '--- src/paths.ts (modified)\n@@ -1 +1 @@\n-export const DATA_DIR = "data_dir_old";\n+export const DATA_DIR = "C:\\\\data\\\\new";\n'
    docs = StaticDocs({"docs/paths.md": 'Files go in `"data_dir_old"`.\n'})
    fx = facts.extract(diff)
    for f in facts.rule_flags(fx, docs) + facts.value_flags(fx, docs):
        assert "\\" in f["after"]
