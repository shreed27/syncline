"""Agent tests: scored by text, and never with a task that gives the answer away."""
import pytest

from app import agenttest, ai

PAGE = "# Config\n\nThe timeout is 30 seconds.\n\nCall `client.refund(id)`.\n"
VALUE = {"kind": "statement", "docsPath": "a.md", "before": "The timeout is 30 seconds.", "after": "The timeout is 10 seconds."}
NAME = {"kind": "example", "docsPath": "a.md", "before": "Call `client.refund(id)`.", "after": "Call `client.refund_payment(id)`."}


def test_only_the_fix_s_own_names_and_values_count():
    assert agenttest.passed("client.refund_payment(id)", NAME) and not agenttest.passed("client.refund(id)", NAME)
    assert agenttest.passed("timeout=10", VALUE) and not agenttest.passed("timeout=100", VALUE) and not agenttest.passed("10 # was 30", VALUE)


@pytest.mark.parametrize("flag", [{**VALUE, "kind": "undocumented"}, {**VALUE, "after": ""}, {**VALUE, "before": "It is fast.", "after": "It is quick."}])
def test_what_cannot_be_scored_is_not_tested(flag, monkeypatch):
    monkeypatch.setattr(ai, "agent_task", lambda **k: pytest.fail("no AI call needed"))
    assert agenttest.run(flag, PAGE)["skipped"]


@pytest.mark.parametrize("page", [PAGE, PAGE.replace("30 seconds", "10 seconds")])  # before or after the fix merged
def test_the_agent_sees_each_version_once(monkeypatch, page):
    monkeypatch.setattr(ai, "agent_task", lambda **k: "What is the timeout, in seconds?")
    monkeypatch.setattr(ai, "agent_answer", lambda task, page_text: "30" if "30 seconds" in page_text else "10")
    r = agenttest.run(VALUE, page)
    assert not r["before"]["ok"] and r["after"]["ok"]


def test_a_task_that_gives_the_answer_away_is_not_used(monkeypatch):
    monkeypatch.setattr(ai, "agent_task", lambda **k: "Set the timeout to 10")
    monkeypatch.setattr(ai, "agent_answer", lambda **k: pytest.fail("unfair task used"))
    assert "skipped" in agenttest.run(VALUE, PAGE)
