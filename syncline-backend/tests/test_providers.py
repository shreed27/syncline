"""Any provider, any key, any model: connecting one, and calling it whatever options it takes."""
import httpx
import pytest
from fastapi import HTTPException

from app import ai, providers


def conn(model="some-model", fmt="openai", base="https://api.example.com/v1"):
    return providers.Conn("openai", "OpenAI", model, fmt, base, "sk-secret-value")


def ok(text='{"ok": true}', finish="stop", headers=None):
    return httpx.Response(200, headers=headers, json={"choices": [{"finish_reason": finish, "message": {"content": text}}], "usage": {}})


@pytest.fixture
def replies(monkeypatch):
    """Queue HTTP replies; returns (queue, bodies sent)."""
    queue, sent = [], []
    monkeypatch.setattr(ai, "_rejects", {})
    monkeypatch.setattr(ai, "_tpm", {})
    monkeypatch.setattr(ai.time, "sleep", lambda s: None)
    monkeypatch.setattr(ai.httpx, "post", lambda url, **kw: (sent.append(kw["json"]), queue.pop(0))[1])
    return queue, sent


def test_every_known_provider_connects_with_any_model():
    for pid in providers.PROVIDERS:
        c = providers.connection({"provider": pid, "key": " k-123 ", "model": "a/brand-new:model"})
        assert (c.key, c.model) == ("k-123", "a/brand-new:model")


def test_key_never_shows_in_repr():
    assert "sk-secret-value" not in repr(conn())


@pytest.mark.parametrize("url", ["http://api.example.com/v1", "https://localhost/v1", "https://127.0.0.1/v1", "https://169.254.169.254/latest",
                                 "https://user:pw@example.com/v1", "https://example.com/v1?x=1", "ftp://example.com", ""])
def test_custom_urls_must_be_public_https(url):
    with pytest.raises(HTTPException):
        providers.connection({"provider": "custom", "key": "k", "model": "m", "baseUrl": url})


def test_options_a_model_refuses_are_dropped_and_remembered(replies):
    queue, sent = replies
    queue += [httpx.Response(400, json={"error": {"message": "Unsupported parameter: 'temperature'"}}),
              httpx.Response(400, json={"error": {"message": "unknown field max_completion_tokens"}}), ok(), ok()]
    with ai.using_key(conn()):
        for _ in range(2):
            assert ai._call("s", "c", effort="low", schema={"type": "object"}) == '{"ok": true}'
    assert "temperature" not in sent[2] and sent[2]["max_tokens"] and "max_completion_tokens" not in sent[2]
    assert sent[3].keys() == sent[2].keys() and len(sent) == 4


def test_too_big_shrinks_the_next_request(replies):
    queue, _ = replies
    queue += [httpx.Response(413, json={"error": {"message": "Request too large: Limit 8000, Requested 90000"}}), ok()]
    budgets = []

    def call(budget):
        budgets.append(budget)
        return ai._call("s", "x" * budget, effort="low", schema={"type": "object"})
    with ai.using_key(conn()):
        assert ai.fit(call) == '{"ok": true}'
    assert budgets[0] == 200_000 and budgets[1] < 20_000


def test_cut_off_reply_gets_more_room_once(replies):
    queue, sent = replies
    queue += [ok("{", "length"), ok()]
    with ai.using_key(conn()):
        ai._call("s", "c", effort="high", schema={"type": "object"})
    assert sent[1]["max_completion_tokens"] == 2 * sent[0]["max_completion_tokens"]


def test_bad_json_is_asked_again_then_explained(replies):
    queue, _ = replies
    queue += [ok("not json"), ok('<think>{"no": 1}</think> {"ok": true}')]
    with ai.using_key(conn()):
        assert ai._call_json("s", "c", effort="low", schema={"type": "object"}) == {"ok": True}
        queue += [ok("nope"), ok("nope")]
        with pytest.raises(ai.AiError, match="format"):
            ai._call_json("s", "c", effort="low", schema={"type": "object"})


@pytest.mark.parametrize("status,body,words", [(401, {}, "rejected"), (404, {}, "no model called"), (402, {}, "credits"),
                                               (429, {"error": {"code": "insufficient_quota"}}, "credits")])
def test_problems_are_explained_without_the_key(replies, status, body, words):
    replies[0].append(httpx.Response(status, json=body))
    err = ai.check_key(conn())
    assert words in err and "sk-secret-value" not in err


def test_incomplete_rows_from_loose_models_are_safe():
    rows = ai._rows({"flags": [{"before": "a", "severity": "urgent"}, "junk", None]}, "flags", ai._FLAG_ITEM)
    assert len(rows) == 1 and rows[0]["after"] == "" and rows[0]["severity"] == "low"


def test_list_models_hides_models_that_cannot_review(monkeypatch):
    data = {"data": [{"id": "big-chat"}, {"id": "text-embedding-3"}, {"id": "whisper-1"}, {"id": "models/gem"}]}
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: httpx.Response(200, json=data))
    assert providers.list_models(conn()) == ["big-chat", "gem"]
    monkeypatch.setattr(providers.httpx, "get", lambda *a, **k: httpx.Response(404))
    assert providers.list_models(conn()) == []


def test_a_daily_limit_is_reported_not_waited_out(replies):
    queue, sent = replies
    queue.append(httpx.Response(429, headers={"retry-after": "2790"}, json={"error": {"message": "tokens per day"}}))
    with ai.using_key(conn()), pytest.raises(ai.AiLimit, match="46 minutes"):
        ai._call("s", "c", effort="low")
    assert len(sent) == 1
