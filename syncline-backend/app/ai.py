"""AI calls: which docs pages a change touches, what on them is now wrong, baseline audits, changelogs, and answers.

Every workspace runs on its own key, with the provider and model it picked (Settings → AI, providers.py). Syncline
never runs on a key of its own. Each call is metered against the workspace's monthly AI cap.
"""
import contextvars
import json
import re
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import anthropic
import httpx
from fastapi import HTTPException

from . import netsafe
from .providers import Conn, check_custom_url
from .settings import env

# Defaults for keys saved before workspaces could pick a provider and model.
MODEL = env("ANTHROPIC_MODEL") or "claude-opus-5-5"
BASE_URL = env("ANTHROPIC_BASE_URL") or None
GATEWAY = bool(BASE_URL)
AI_FORMAT = (env("AI_FORMAT", "anthropic") or "anthropic").strip().lower()
OPENAI_FORMAT = GATEWAY and AI_FORMAT == "openai"

# USD per million tokens: (input, output, cache read, cache write). Used for the in-app estimate only; the provider
# has the real bill. Cache writes assume the 5-minute rate (1.25x input). Other models: no estimate, unless the
# provider reports the cost itself (OpenRouter does).
PRICES = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0),
}

_conn: contextvars.ContextVar[Conn | None] = contextvars.ContextVar("ai_conn", default=None)
_workspace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("ai_workspace", default=None)
_clients: dict[tuple, anthropic.Anthropic] = {}
# Learned while running, per (base URL, model): request options the model rejects, and its tokens-per-minute limit.
_rejects: dict[tuple, set[str]] = {}
_tpm: dict[tuple, int] = {}


class AiError(Exception):
    pass


class AiTooBig(AiError):
    """The request is larger than the model or the key's plan allows: the caller can retry with less."""


class AiLimit(AiError):
    """The plan's daily (or longer) limit is used up: nothing more will work for a while, so stop instead of waiting."""


def stored_conn(secrets: dict) -> Conn | str | None:
    """The workspace's AI connection from its secrets (older workspaces only stored a key)."""
    a = secrets.get("ai")
    if a and a.get("key"):
        return Conn(a["provider"], a["label"], a["model"], a["format"], a.get("baseUrl"), a["key"])
    return secrets.get("anthropicKey")


@contextmanager
def using_key(key: "Conn | str | None", ws_id: str | None = None):
    """Calls inside this block run on this connection (a bare key uses the server's default model) and are metered to `ws_id`."""
    if isinstance(key, str) and key:
        key = Conn("default", "Your AI service" if GATEWAY else "Anthropic", MODEL, "openai" if OPENAI_FORMAT else "anthropic", BASE_URL, key)
    t1 = _conn.set(key or None)
    t2 = _workspace_id.set(ws_id)
    try:
        yield
    finally:
        _conn.reset(t1)
        _workspace_id.reset(t2)


def has_key() -> bool:
    """True when this workspace has connected an AI key."""
    return _conn.get() is not None


def _need_conn() -> Conn:
    c = _conn.get()
    if not c:
        raise AiError("No AI key yet. Add your AI key in Settings → AI.")
    return c


def client() -> anthropic.Anthropic:
    c = _need_conn()
    k = (c.key, c.base_url)
    if k not in _clients:
        # A stalled provider must not freeze a check: give up when no data arrives for 5 minutes (streams send
        # data continuously, so long answers are unaffected), and the next check tries again.
        _clients[k] = anthropic.Anthropic(api_key=c.key, base_url=c.base_url, timeout=300.0, max_retries=2,
                                           **({"http_client": netsafe.client()} if c.provider == "custom" else {}))
    return _clients[k]


def check_key(key: "Conn | str") -> str | None:
    """None when one small real request works with this key and model; otherwise what's wrong, in plain words."""
    schema = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"], "additionalProperties": False}
    token = _retries.set(1)
    with using_key(key):
        try:
            _call_json("You are testing a connection.", 'Reply with {"ok": true}.', effort="low", schema=schema, max_tokens=2000)
        except AiError as e:
            return str(e)
        finally:
            _retries.reset(token)
    return None


def input_budget() -> int:
    """Characters of input one request can hold: a safe default, or what the key's per-minute limit leaves."""
    c = _conn.get()
    tpm = _tpm.get((c.base_url, c.model)) if c else None
    if not tpm or tpm >= 100_000:
        return 200_000
    return max(6_000, int((tpm - _max_output(c, 32000)) * 2.8))


def parallel() -> int:
    """How many pages to work on at once: one or two when a small per-minute limit would only make them queue."""
    c = _conn.get()
    tpm = _tpm.get((c.base_url, c.model)) if c else None
    most = int(env("AI_PARALLEL", "6") or 6)
    if tpm is None:
        return min(most, 6 if c and c.format == "anthropic" and not c.base_url else 3)
    return min(most, 1 if tpm < 30_000 else 2 if tpm < 100_000 else most)


def model_id() -> str:
    c = _conn.get()
    return f"{c.base_url or ''}|{c.model}" if c else ""


def fit(call):
    """Run `call(budget)`, again with a smaller budget each time the model says the request was too big."""
    for _ in range(4):
        budget = input_budget()
        try:
            return call(budget)
        except AiTooBig:
            if input_budget() >= budget:
                raise
    raise AiTooBig("This is too big for the AI model. Pick a model with a larger limit.")


# ---------- Metering ----------

def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def cost_usd(usage) -> float:
    reported = getattr(usage, "cost", None)
    if reported is not None:
        return float(reported)
    c = _conn.get()
    model = c.model if c else MODEL
    # An unlisted Claude model is estimated at Opus rates, so the monthly cap still holds.
    default = PRICES["claude-opus-5-5"] if c and c.provider in ("anthropic", "default") and not c.base_url else (0.0, 0.0, 0.0, 0.0)
    p_in, p_out, p_read, p_write = PRICES.get(model, default)
    get = lambda n: getattr(usage, n, 0) or 0  # noqa: E731
    return (get("input_tokens") * p_in + get("output_tokens") * p_out
            + get("cache_read_input_tokens") * p_read + get("cache_creation_input_tokens") * p_write) / 1_000_000


def _ws_doc():
    ws_id = _workspace_id.get()
    if not ws_id:
        return None
    from .firebase import db
    return db.collection("workspaces").document(ws_id)


def _check_cap() -> None:
    ref = _ws_doc()
    if ref is None:
        return
    w = ref.get().to_dict() or {}
    cap = (w.get("settings") or {}).get("aiMonthlyCapUsd")
    spent = ((w.get("aiUsage") or {}).get(month_key()) or {}).get("costUsd", 0)
    if cap and spent >= cap:
        raise AiError(f"This month's AI cap of ${cap:g} is used up. Raise it in Settings → AI to keep checking.")


def _record(usage) -> None:
    ref = _ws_doc()
    if ref is None or usage is None:
        return
    from google.cloud import firestore
    m = month_key()
    get = lambda n: getattr(usage, n, 0) or 0  # noqa: E731
    try:
        ref.update({
            f"aiUsage.{m}.calls": firestore.Increment(1),
            f"aiUsage.{m}.inputTokens": firestore.Increment(get("input_tokens") + get("cache_read_input_tokens") + get("cache_creation_input_tokens")),
            f"aiUsage.{m}.outputTokens": firestore.Increment(get("output_tokens")),
            f"aiUsage.{m}.costUsd": firestore.Increment(round(cost_usd(usage), 6)),
        })
    except Exception:
        pass  # metering must never break a check


# ---------- Calling a model ----------

def _json_only(text: str) -> str:
    """Models may think out loud, or wrap JSON in prose or code fences: keep just the object."""
    text = re.sub(r"<think(?:ing)?>.*?</think(?:ing)?>", "", text, flags=re.S)
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1] if a != -1 and b > a else text


def _with_schema(system: str, schema: dict | None) -> str:
    if not schema:
        return system
    return (system + "\n\nReply with only one JSON object, no prose and no code fences, matching this JSON schema:\n"
            + json.dumps(schema))


TOO_BIG = re.compile(r"too (long|large|big)|maximum context|context.{0,20}(length|window|limit)|exceeds? the (maximum|limit)|reduce (the|your)", re.I)


def _call_plain(system: str, content: str, schema: dict | None, max_tokens: int) -> str:
    """Messages API with only the options every model and gateway accepts."""
    with client().messages.stream(
        model=_need_conn().model,
        max_tokens=min(max_tokens, 16000),
        system=_with_schema(system, schema),
        messages=[{"role": "user", "content": content}],
    ) as stream:
        resp = stream.get_final_message()
    _record(resp.usage)
    if resp.stop_reason == "max_tokens":
        raise AiError("The AI response was cut off.")
    text = "".join(b.text for b in resp.content if b.type == "text")
    return _json_only(text) if schema else text


class _Usage:
    """OpenAI-format usage, shaped like Anthropic's so metering works unchanged."""
    def __init__(self, u: dict):
        self.input_tokens = u.get("prompt_tokens", 0) or 0
        self.output_tokens = u.get("completion_tokens", 0) or 0
        self.cost = u.get("cost") if isinstance(u.get("cost"), (int, float)) else None


OPENAI_MAX_OUTPUT = int(env("AI_MAX_OUTPUT_TOKENS", "8000") or 8000)
OPENAI_RETRIES = 6
_retries: contextvars.ContextVar[int] = contextvars.ContextVar("ai_retries", default=OPENAI_RETRIES)  # fewer while someone is waiting on a form


def _max_output(c: Conn, want: int) -> int:
    """Output tokens to ask for. They count toward per-minute limits, so small plans get a smaller share."""
    tpm = _tpm.get((c.base_url, c.model))
    return min(want, OPENAI_MAX_OUTPUT, max(1500, int(tpm * 0.45)) if tpm else OPENAI_MAX_OUTPUT)


def _your(c: Conn) -> str:
    return c.label if c.label.startswith("Your ") else f"Your {c.label}"


def _the(c: Conn) -> str:
    """The label mid-sentence: "Couldn't reach your AI service", not "…reach Your AI service"."""
    return "your " + c.label[5:] if c.label.startswith("Your ") else c.label


def _wait_seconds(r: httpx.Response, attempt: int) -> float:
    try:
        return min(max(float(r.headers.get("retry-after", "")), 1.0), 90.0)
    except ValueError:
        return min(5.0 * 2 ** attempt, 60.0)


def _learn_limit(c: Conn, r: httpx.Response) -> None:
    """Groq and OpenAI report the plan's tokens-per-minute limit on every response."""
    v = r.headers.get("x-ratelimit-limit-tokens", "")
    if v.isdigit() and int(v) > 0:
        _tpm[(c.base_url, c.model)] = int(v)


def _learn_too_big(c: Conn, chars: int, message: str = "") -> None:
    """After a "too big" answer: note the limit it names, or assume half of what was sent, so the retry is smaller."""
    m = re.search(r"limit:?\s*(\d{3,7})", message, re.I)
    known = _tpm.get((c.base_url, c.model))
    guess = int(m.group(1)) if m else int(chars / 2.8 / 2) + OPENAI_MAX_OUTPUT
    _tpm[(c.base_url, c.model)] = min(guess, known) if known else guess


def _call_openai(system: str, content: str, schema: dict | None, max_tokens: int, effort: str) -> str:
    """One chat-completions call. Waits out per-minute limits, and drops any option this model doesn't accept."""
    c = _need_conn()
    rejected = _rejects.setdefault((c.base_url, c.model), set())
    out_tokens = _max_output(c, max_tokens)
    level = {"low": "low", "medium": "medium"}.get(effort, "high")
    reasoning = bool(re.search(r"gpt-oss|gpt-[5-9]|(^|/)o\d", c.model))
    url = f"{(c.base_url or '').rstrip('/')}/chat/completions"
    widened = False
    attempt = stalls = 0
    while True:
        body: dict = {
            "model": c.model,
            "messages": [{"role": "system", "content": _with_schema(system, schema)}, {"role": "user", "content": content}],
            "temperature": 0,
            "max_completion_tokens": out_tokens,
        }
        if schema:
            body["response_format"] = {"type": "json_object"}
        if reasoning:
            body["reasoning_effort"] = level  # reasoning counts toward the output budget, so keep it in step with the task
        for opt in rejected:
            body.pop(opt, None)
        if "max_completion_tokens" in rejected and "max_tokens" not in rejected:
            body["max_tokens"] = out_tokens
        try:
            r = (netsafe.client() if c.provider == "custom" else httpx).post(url, json=body, headers={"Authorization": f"Bearer {c.key}"}, timeout=httpx.Timeout(180.0, connect=15.0))
        except httpx.HTTPError:
            if stalls < min(2, _retries.get()):  # a stalled connection, not a busy one: don't hold up the check for long
                stalls += 1
                time.sleep(5)
                continue
            raise AiError(f"Couldn't reach {_the(c)}.")
        _learn_limit(c, r)
        wait = r.headers.get("retry-after", "")
        if r.status_code == 429 and wait.replace(".", "", 1).isdigit() and float(wait) > 180:
            mins = float(wait) / 60
            raise AiLimit(f"{_your(c)} plan's limit for {c.model} is used up. Try again in about "
                          + (f"{mins:.0f} minutes" if mins < 90 else f"{mins / 60:.0f} hours") + ", or pick another model in Settings → AI.")
        if r.status_code in (429, 500, 502, 503, 529) and attempt < _retries.get() and "insufficient_quota" not in r.text:
            time.sleep(_wait_seconds(r, attempt))
            attempt += 1
            continue
        if r.status_code in (400, 422):
            opts = [o for o in ("max_completion_tokens", "max_tokens", "temperature", "reasoning_effort", "response_format") if o in body]
            named = next((o for o in opts if o in r.text), None)
            if not named and schema and "response_format" in body and "json" in r.text.lower():
                named = "response_format"  # the model's JSON came out malformed in strict mode
            if named:
                rejected.add(named)
                continue
        if r.status_code < 400:
            try:
                data = r.json()
            except ValueError:
                raise AiError(f"{c.label} sent a reply Syncline couldn't read. Check the API URL.")
            _record(_Usage(data.get("usage") or {}))
            choice = (data.get("choices") or [{}])[0]
            text = (choice.get("message") or {}).get("content") or ""
            if choice.get("finish_reason") == "length":
                if widened:
                    raise AiError("The AI response was cut off.")
                widened = True  # once more with more room, and less of it spent on reasoning
                tpm = _tpm.get((c.base_url, c.model))
                out_tokens = min(out_tokens * 2, int(tpm * 0.55)) if tpm and tpm < 100_000 else out_tokens * 2
                level = "low"
                continue
            return _json_only(text) if schema else text
        break
    if r.status_code in (401, 403):
        raise AiError(f"{c.label} rejected the AI key. Update it in Settings → AI.")
    if r.status_code == 413 or (r.status_code == 400 and TOO_BIG.search(r.text)):
        _learn_too_big(c, len(system) + len(content), r.text)
        raise AiTooBig("This is too big for the AI model or your plan's per-minute limit. Pick a model with a larger limit.")
    if r.status_code == 402 or "insufficient_quota" in r.text:
        raise AiError(f"{_your(c)} account is out of credits.")
    if r.status_code == 429:
        raise AiError(f"{_your(c)} account hit its rate limit. The next check will try again.")
    if r.status_code == 404:
        raise AiError(f"{c.label} has no model called {c.model} for this key. Pick another one in Settings → AI.")
    raise AiError(f"{c.label} couldn't run {c.model} (error {r.status_code}).")


def _call_anthropic(system: str, content: str, schema: dict | None, max_tokens: int, effort: str) -> str:
    c = _need_conn()
    rejected = _rejects.setdefault((c.base_url, c.model), set())
    if c.base_url or "options" in rejected:
        return _call_plain(system, content, schema, max_tokens)
    output_config: dict = {"effort": effort}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        # Streamed so long reviews never hit a request timeout; thinking tokens count toward max_tokens.
        with client().beta.messages.stream(
            model=c.model,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # a declined request is re-run on Anthropic's recommended fallback model
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config=output_config,
            messages=[{"role": "user", "content": content}],
        ) as stream:
            resp = stream.get_final_message()
    except anthropic.BadRequestError as e:
        if "credit balance" in str(e).lower() or TOO_BIG.search(str(e)):
            raise
        # Some Claude models don't take effort, structured output or fallbacks: use the plain form from now on.
        rejected.add("options")
        return _call_plain(system, content, schema, max_tokens)
    _record(resp.usage)
    if resp.stop_reason == "refusal":
        raise AiError("The AI declined to review this change.")
    if resp.stop_reason == "max_tokens":
        raise AiError("The AI response was cut off.")
    return next((b.text for b in resp.content if b.type == "text"), "")


def _call(system: str, content: str, *, effort: str, schema: dict | None = None, max_tokens: int = 32000) -> str:
    _check_cap()
    c = _need_conn()
    if not c.model:
        raise AiError("Pick an AI model in Settings → AI.")
    if c.provider == "custom":
        try:
            check_custom_url(c.base_url)  # again at call time: the address behind a name can change after it was saved
        except HTTPException as e:
            raise AiError(str(e.detail))
    if c.format == "openai":
        return _call_openai(system, content, schema, max_tokens, effort)
    try:
        return _call_anthropic(system, content, schema, max_tokens, effort)
    except anthropic.AuthenticationError:
        raise AiError(f"{c.label} rejected the AI key. Update it in Settings → AI.")
    except anthropic.PermissionDeniedError:
        raise AiError(f"{c.label} won't let this key be used right now. Check its billing and limits.")
    except anthropic.NotFoundError:
        raise AiError(f"{c.label} has no model called {c.model} for this key. Pick another one in Settings → AI.")
    except anthropic.RateLimitError:
        raise AiError(f"{_your(c)} account hit its rate limit. The next check will try again.")
    except anthropic.APIStatusError as e:
        if e.status_code == 402 or "credit balance" in str(e).lower():
            raise AiError(f"{_your(c)} account is out of credits.")
        if e.status_code == 413 or (e.status_code == 400 and TOO_BIG.search(str(e))):
            _learn_too_big(c, len(system) + len(content))
            raise AiTooBig("This is too big for the AI model. Pick a model with a larger limit.")
        raise AiError(f"AI request failed ({e.status_code}).")
    except anthropic.APIConnectionError:
        raise AiError(f"Couldn't reach {_the(c)}.")


def _call_json(system: str, content: str, *, effort: str, schema: dict, max_tokens: int = 32000) -> dict:
    """A call whose reply is one JSON object. Asks again once when a model sends something else."""
    for again in (False, True):
        extra = "\n\nYour last reply was not valid JSON. Send only the JSON object." if again else ""
        try:
            data = json.loads(_call(system, content + extra, effort=effort, schema=schema, max_tokens=max_tokens))
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass
    raise AiError("This model didn't reply in the format Syncline needs. Try a more capable model in Settings → AI.")


def _rows(data: dict, key: str, item: dict) -> list[dict]:
    """The list at `key`, keeping only items with every text field: models without strict JSON can leave some out."""
    out = []
    for x in data.get(key) or []:
        if not isinstance(x, dict):
            continue
        row = dict(x)
        for name, spec in item["properties"].items():
            v = row.get(name)
            if spec.get("type") == "string":
                row[name] = v if isinstance(v, str) else "" if v is None else str(v)
                if spec.get("enum") and row[name] not in spec["enum"]:
                    row[name] = spec["enum"][-1 if name == "severity" else 0]
        out.append(row)
    return out


# ---------- Which pages a change touches ----------

PICK_SYSTEM = """You help keep developer documentation accurate. You get a code change from a product repository and the list of pages on its documentation site.
Pick the pages whose content could now be wrong because of this change: pages that document the changed endpoints, parameters, defaults, limits, flags, function names, versions, error codes or behaviour, and pages whose code examples use what changed. Prefer precision: leave out pages that are only loosely related. Return at most 10 paths, copied exactly from the list. Return an empty list when the change can't affect any documented behaviour (refactors, tests, internal tooling)."""

PICK_SCHEMA = {
    "type": "object",
    "properties": {"paths": {"type": "array", "items": {"type": "string"}}},
    "required": ["paths"],
    "additionalProperties": False,
}


def pick_pages(diff: str, commit_messages: str, page_paths: list[str], *, repo: str = "", heads: dict[str, str] | None = None,
               facts: str = "") -> list[str]:
    """`heads`: the opening lines of each page, when the site is small enough to read them all. Without them the model
    only has file names, and a change to e.g. `limits.py` in a CLI repo gets matched to an API page called limits.md."""
    heads = heads or {}
    listing = "\n".join(f"{p}\n  {heads[p]}" if heads.get(p) else p for p in page_paths)
    content = (f"<repo>{repo}</repo>\n\n" if repo else "") + (f"<detected_changes>\n{facts}\n</detected_changes>\n\n" if facts else "") + \
        f"<commits>\n{commit_messages}\n</commits>\n\n<diff>\n{diff}\n</diff>\n\n<docs_pages>\n{listing}\n</docs_pages>"
    data = _call_json(PICK_SYSTEM, content, effort="medium", schema=PICK_SCHEMA, max_tokens=16000)
    known = set(page_paths)
    return [p for p in data.get("paths", []) if p in known][:10]


# ---------- What on those pages is now wrong ----------

_FLAG_RULES = """For each problem:
- kind: "statement" for prose, tables or reference text that is now wrong; "example" for a code example on the page that would now fail or mislead (a renamed function, removed parameter, changed import, wrong default in a snippet).
- docsPath: the page path exactly as given.
- before: text copied character for character from the page (keep its markdown, spacing and quotes). Keep it short: the line, table row or code line that is wrong, enough to be unique on the page.
- after: the corrected replacement for exactly that text, changing only what the code requires.
- title: one short sentence naming the change, e.g. "Default checkout timeout is now 10 seconds, docs say 30".
- reason: one or two sentences pointing at the evidence (file and what changed).
- codeFile: the path of the code file that proves it.
- codeQuote: one line copied exactly from that code (from the diff's added or context lines, or the given file), without the leading +, - or space of a diff.
- severity: high when following the docs now fails (removed or renamed APIs, wrong required values, examples that error); medium for wrong defaults, limits or behaviour; low for minor inaccuracies."""

FLAGS_SYSTEM = f"""You review documentation against code changes. You get a code change (commits and diff) from a product repository, the current text of some documentation pages, and the list of every page on the docs site.
Report statements and code examples in the docs that this change has made wrong, and that you can prove from the diff: changed defaults, limits, renamed or removed parameters, endpoints, methods, flags or enum values, changed version requirements, changed behaviour, and code examples that would no longer work. Do not report style issues or anything you'd have to guess.
A change only affects pages about the same product, SDK or language as the changed code. A docs site often covers several SDKs: read each page's code samples and wording to see which one it documents (e.g. `timeout=` keyword arguments and `Client(...)` are Python), and never carry a change from one SDK onto another SDK's page or a page about a different client. Put a new item on the page for the SDK it was added to.

{_FLAG_RULES}

Separately, under "missing", list public, user-facing additions in this change that no docs page covers at all: a new endpoint, option, parameter, CLI flag, config key or public function. Skip internal code, tests and refactors, and skip anything a finding above already fixes: one change is reported once. For each:
- title: e.g. "New retry_limit option isn't documented".
- reason: where it was added in the diff.
- docsPath: the existing page it belongs on (from the page list), or a new path next to similar pages ending in .md.
- after: a short markdown section documenting it, in the style of the existing pages, using only facts from the diff.
- codeFile and codeQuote as above.
- severity: medium if users will look for it, otherwise low.
Return empty lists when nothing is wrong or missing."""

_FLAG_ITEM = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["statement", "example"]},
        "docsPath": {"type": "string"},
        "title": {"type": "string"},
        "reason": {"type": "string"},
        "severity": {"type": "string", "enum": ["high", "medium", "low"]},
        "before": {"type": "string"},
        "after": {"type": "string"},
        "codeFile": {"type": "string"},
        "codeQuote": {"type": "string"},
    },
    "required": ["kind", "docsPath", "title", "reason", "severity", "before", "after", "codeFile", "codeQuote"],
    "additionalProperties": False,
}
_MISSING_ITEM = {
    "type": "object",
    "properties": {
        "docsPath": {"type": "string"},
        "title": {"type": "string"},
        "reason": {"type": "string"},
        "severity": {"type": "string", "enum": ["medium", "low"]},
        "after": {"type": "string"},
        "codeFile": {"type": "string"},
        "codeQuote": {"type": "string"},
    },
    "required": ["docsPath", "title", "reason", "severity", "after", "codeFile", "codeQuote"],
    "additionalProperties": False,
}
FLAGS_SCHEMA = {
    "type": "object",
    "properties": {"flags": {"type": "array", "items": _FLAG_ITEM}, "missing": {"type": "array", "items": _MISSING_ITEM}},
    "required": ["flags", "missing"],
    "additionalProperties": False,
}


VERIFY_SYSTEM = """You double-check findings from another reviewer who compared documentation with a code change. Each finding says a passage of a docs page is now wrong ("before") and proposes a replacement ("after"), or that something new in the change is undocumented.
For each finding, decide from the diff and the page alone:
- "correct": the quoted docs text really is wrong after this change (or the new thing really is public and undocumented), and the replacement is right: every value, name and path in it comes from the diff, and it changes only what the code requires.
- "fix": the docs text really is wrong, but the replacement is wrong or incomplete (a missed new required argument, a wrong value, a wrong name). Give the corrected replacement in "after": it must still replace exactly the quoted text, so keep the rest of that text as it is.
- "wrong": the docs text is still true after this change, the change is internal and users never see it, it can't be proven from the diff, or the page documents a different product, SDK or language than the changed file (the repository name and the page's code samples tell you which: a TypeScript SDK change does not change a Python client's documented defaults). For an undocumented item, "wrong" also covers a page that belongs to a different SDK.
Be strict and literal. Leave "after" empty unless the verdict is "fix". Give a short reason in "why"."""

VERIFY_SCHEMA = {
    "type": "object",
    "properties": {"verdicts": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "integer"}, "verdict": {"type": "string", "enum": ["correct", "fix", "wrong"]},
                       "after": {"type": "string"}, "why": {"type": "string"}},
        "required": ["id", "verdict", "after", "why"], "additionalProperties": False}}},
    "required": ["verdicts"],
    "additionalProperties": False,
}


def verify_flags(*, repo: str, diff: str, findings: list[dict], pages: dict[str, str]) -> dict[int, dict]:
    """{finding index: {verdict, after, why}} from an independent second review of every finding."""
    parts = [f"<repository>{repo}</repository>", f"<diff>\n{diff}\n</diff>"]
    for path, text in pages.items():
        parts.append(f'<page path="{path}">\n{text}\n</page>')
    for i, f in enumerate(findings):
        kind = "undocumented" if f.get("kind") == "undocumented" else "wrong text"
        parts.append(f'<finding id="{i}" kind="{kind}" page="{f.get("docsPath")}">\n<before>{f.get("before") or ""}</before>\n'
                     f'<after>{f.get("after") or ""}</after>\n<reason>{f.get("reason") or ""}</reason>\n</finding>')
    data = _call_json(VERIFY_SYSTEM, "\n\n".join(parts), effort="high", schema=VERIFY_SCHEMA)
    return {v["id"]: v for v in data.get("verdicts") or []
            if isinstance(v, dict) and isinstance(v.get("id"), int) and v.get("verdict") in ("correct", "fix", "wrong")}


def _extras(style_rules: str, api_spec: str, feedback: list[str]) -> list[str]:
    parts = []
    if api_spec:
        parts.append(f"<api_spec>\nThe current API specification, also a source of truth:\n{api_spec}\n</api_spec>")
    if style_rules:
        parts.append(f"<style_rules>\nWrite every `after` text following these house rules:\n{style_rules}\n</style_rules>")
    if feedback:
        parts.append("<team_feedback>\nThe team dismissed these earlier reports as not real problems. Don't report the same thing again, or anything of the same kind:\n"
                     + "\n".join(f"- {x}" for x in feedback[:40]) + "\n</team_feedback>")
    return parts


def find_flags(*, repo: str, diff: str, commit_messages: str, pages: dict[str, str], all_pages: list[str] | None = None,
               style_rules: str = "", api_spec: str = "", feedback: list[str] | None = None, facts: str = "",
               knowledge_context: str = "", api_change_context: str = "") -> tuple[list[dict], list[dict]]:
    """(wrong statements and examples, undocumented additions) for one code change."""
    parts = [f"<repository>{repo}</repository>", f"<commits>\n{commit_messages}\n</commits>", f"<diff>\n{diff}\n</diff>"]
    if facts:
        parts.append("<detected_changes>\nRenames and changed values found mechanically in the diff. Check every page that "
                     "mentions one; the list can be incomplete and a value can be internal.\n" + facts + "\n</detected_changes>")
    if knowledge_context:
        parts.append("<product_knowledge_graph>\nExact source-graph links for changed files: declarations and docs pages that mention those identifiers. "
                     "Use these as page discovery hints only; they do not prove that a statement is wrong.\n"
                     + knowledge_context[:8000] + "\n</product_knowledge_graph>")
    if api_change_context:
        parts.append("<semantic_api_diff>\nMechanical OpenAPI contract-change hints from oasdiff. Use these only to focus page discovery and review; they do not decide whether an operation is published or whether a docs page must change.\n"
                     + api_change_context[:12000] + "\n</semantic_api_diff>")
    parts += _extras(style_rules, api_spec, feedback or [])
    if all_pages:
        parts.append("<all_docs_pages>\n" + "\n".join(all_pages[:400]) + "\n</all_docs_pages>")
    for path, text in pages.items():
        parts.append(f'<page path="{path}">\n{text}\n</page>')
    data = _call_json(FLAGS_SYSTEM, "\n\n".join(parts), effort="high", schema=FLAGS_SCHEMA)
    return _rows(data, "flags", _FLAG_ITEM), _rows(data, "missing", _MISSING_ITEM)


# ---------- Baseline audit: the docs as they are against the code as it is ----------

MAP_SYSTEM = """You help audit developer documentation against the code it describes. You get the start of each docs page and the list of source files in the product repository.
For each page that documents concrete behaviour of this code (APIs, options, defaults, commands, function signatures, config), list the source files that define that behaviour, at most 6 per page, copied exactly from the file list. Leave out pages that are conceptual, marketing or unrelated to this repository."""

MAP_SCHEMA = {
    "type": "object",
    "properties": {"pages": {"type": "array", "items": {
        "type": "object",
        "properties": {"docsPath": {"type": "string"}, "files": {"type": "array", "items": {"type": "string"}}},
        "required": ["docsPath", "files"], "additionalProperties": False}}},
    "required": ["pages"],
    "additionalProperties": False,
}


def map_pages_to_code(page_heads: dict[str, str], code_paths: list[str]) -> dict[str, list[str]]:
    content = "<docs_pages>\n" + "\n".join(f'<page path="{p}">\n{h}\n</page>' for p, h in page_heads.items()) + "\n</docs_pages>\n\n<source_files>\n" + "\n".join(code_paths) + "\n</source_files>"
    data = _call_json(MAP_SYSTEM, content, effort="medium", schema=MAP_SCHEMA)
    known_pages, known_files = set(page_heads), set(code_paths)
    return {m["docsPath"]: [f for f in m["files"] if f in known_files][:6] for m in data.get("pages", []) if m["docsPath"] in known_pages}


AUDIT_SYSTEM = f"""You audit one documentation page against the current source code it describes. The code is the source of truth.
Report statements and code examples on the page that contradict the code as it is now: wrong defaults, limits, parameter or option names, endpoints, types, required values, return shapes, function signatures, imports, and examples that would fail. The code is given in excerpts ("// ..." marks a gap), so something you don't see is not proof that it doesn't exist. Before reporting a value, make sure the code line is about exactly the thing the passage describes: the same option, model, provider, endpoint and platform. Only report what the given code proves. Do not report style issues, missing coverage, or anything you'd have to guess.

{_FLAG_RULES}

Return an empty list when the page matches the code."""

AUDIT_SCHEMA = {
    "type": "object",
    "properties": {"flags": {"type": "array", "items": _FLAG_ITEM}},
    "required": ["flags"],
    "additionalProperties": False,
}


def audit_page(*, repo: str, page_path: str, page_text: str, code: dict[str, str], style_rules: str = "", api_spec: str = "",
               feedback: list[str] | None = None) -> list[dict]:
    parts = [f"<repository>{repo}</repository>"]
    parts += [f'<code path="{p}">\n{t}\n</code>' for p, t in code.items()]
    parts += _extras(style_rules, api_spec, feedback or [])
    parts.append(f'<page path="{page_path}">\n{page_text}\n</page>')
    data = _call_json(AUDIT_SYSTEM, "\n\n".join(parts), effort="high", schema=AUDIT_SCHEMA)
    return _rows(data, "flags", _FLAG_ITEM)


NAMES_SYSTEM = f"""You check names that a documentation page mentions but that appear nowhere in the product's source code. The whole codebase was searched, so the absence is certain. What you decide is whether the page is wrong.
For each numbered passage pick a verdict:
- "wrong": the page tells readers this product has or uses the name today (an option, function, export, hook, log field, variable, class, flag), so someone following it would fail or look for something that isn't there.
- "external": the name belongs to another product, library, protocol, standard, operating system or cloud service.
- "placeholder": an example value, a name the reader chooses, or a variable defined by the page itself.
- "recorded": the page already says it is removed, renamed, old, or not built yet.
- "unsure": you can't tell from what you are given.
Only "wrong" needs the other fields. Use the code excerpts to find what replaced the name. If nothing did, correct the text by removing the claim: rewrite only the affected sentence, table row or list item, and leave "after" empty only when the whole quoted text should go. Never introduce a name that isn't in the code excerpts or already on the page. codeFile and codeQuote must show what the code has now.

{_FLAG_RULES}"""

_NAME_ITEM = {**_FLAG_ITEM,
              "properties": {"id": {"type": "integer"}, "verdict": {"type": "string", "enum": ["unsure", "wrong", "external", "placeholder", "recorded"]}, **_FLAG_ITEM["properties"]},
              "required": ["id", "verdict", *_FLAG_ITEM["required"]]}
NAMES_SCHEMA = {
    "type": "object",
    "properties": {"passages": {"type": "array", "items": _NAME_ITEM}},
    "required": ["passages"],
    "additionalProperties": False,
}


def judge_names(*, repo: str, page_path: str, passages: list[dict], code: dict[str, str], style_rules: str = "",
                feedback: list[str] | None = None) -> list[dict]:
    """Which of these passages (each {names, text}) are really wrong, with fixes."""
    parts = [f"<repository>{repo}</repository>"]
    parts += [f'<code path="{p}">\n{t}\n</code>' for p, t in code.items()]
    parts += _extras(style_rules, "", feedback or [])
    for i, p in enumerate(passages):
        parts.append(f'<passage id="{i}" page="{page_path}" missing_names="{", ".join(p["names"])}">\n{p["text"]}\n</passage>')
    data = _call_json(NAMES_SYSTEM, "\n\n".join(parts), effort="high", schema=NAMES_SCHEMA)
    return [f for f in _rows(data, "passages", _NAME_ITEM) if f["verdict"] == "wrong"]


PROVEN_SYSTEM = f"""You write fixes for mistakes in documentation that a parser has already proven. Each passage comes with the problem, stated as a fact about the product's code, and the code it comes from.
For each numbered passage pick a verdict:
- "wrong": someone following the page today would hit this problem. Write the fix.
- "fine": the page shows it on purpose (an example of an error, an old version, a migration), or the name belongs to something the reader or another product defines.
- "unsure": you can't tell what the right replacement is.
Only "wrong" needs the other fields. "before" is the wrong line or lines, copied from the page; "after" is the same text with only the problem corrected. Use the code to find the right name, argument or path. Never introduce a name that isn't in the code or already on the page. codeFile and codeQuote must show what the code has now.

{_FLAG_RULES}"""

_PROVEN_ITEM = {**_FLAG_ITEM,
                "properties": {"id": {"type": "integer"}, "verdict": {"type": "string", "enum": ["unsure", "wrong", "fine"]}, **_FLAG_ITEM["properties"]},
                "required": ["id", "verdict", *_FLAG_ITEM["required"]]}
PROVEN_SCHEMA = {"type": "object", "properties": {"passages": {"type": "array", "items": _PROVEN_ITEM}}, "required": ["passages"], "additionalProperties": False}


def fix_proven(*, repo: str, page_path: str, passages: list[dict], code: dict[str, str], style_rules: str = "", feedback: list[str] | None = None) -> list[dict]:
    """Fixes for mistakes the code already proves (each {text, problem, where}). `id` says which one a fix is for."""
    parts = [f"<repository>{repo}</repository>"]
    parts += [f'<code path="{p}">\n{t}\n</code>' for p, t in code.items()]
    parts += _extras(style_rules, "", feedback or [])
    for i, p in enumerate(passages):
        parts.append(f'<passage id="{i}" page="{page_path}">\n{p["text"]}\n</passage>\n<problem id="{i}" line="{p["line"]}">\n{p["problem"]}\n{p["where"]}\n</problem>')
    data = _call_json(PROVEN_SYSTEM, "\n\n".join(parts), effort="high", schema=PROVEN_SCHEMA)
    return [f for f in _rows(data, "passages", _PROVEN_ITEM) if f["verdict"] == "wrong"]


DISPROVE_SYSTEM = """Another reviewer claims a passage of documentation ("before") is wrong today and proposes "after". Most claims like this are mistakes. Try to disprove it, using the surrounding page text, the cited code in context, and the search results, which cover the entire codebase.
Reject the claim when any of these is true:
- The cited code is about something else: another option, model, provider, endpoint, channel, platform or function than the passage describes (for example a video API's URL used to "correct" the chat API's URL).
- The search results show the documented value or name really is used for the passage's subject, for example an alias, a manifest entry, a per-model limit or a default set in another file.
- The documentation uses a user-facing form of the same value: a provider prefix such as provider/model, a unit conversion, a rounded number, a display label.
- The passage is about another product, is an example value, or already says the thing is old or removed.
- The evidence is an excerpt that simply doesn't show the documented thing. Not being shown is not proof.
- You would have to guess.
Verdicts:
- "correct": the code proves the passage is wrong for exactly the subject it describes, and "after" is right.
- "fix": the passage is proven wrong, but "after" isn't right. Give the corrected replacement in "after".
- "wrong": the claim is rejected, or not proven.
"why": one sentence naming the deciding evidence. Leave "after" empty unless the verdict is "fix"."""


DISPROVE_SCHEMA = {
    "type": "object",
    "properties": {"why": {"type": "string"}, "verdict": {"type": "string", "enum": ["correct", "fix", "wrong"]}, "after": {"type": "string"}},
    "required": ["why", "verdict", "after"],
    "additionalProperties": False,
}


def disprove(*, repo: str, page_path: str, context: str, finding: dict, code_context: str, searches: str) -> dict:
    """One finding against everything that could contradict it: {verdict, after, why}."""
    content = "\n\n".join([
        f"<repository>{repo}</repository>", f'<page path="{page_path}">\n{context}\n</page>',
        f'<cited_code path="{finding.get("codeFile") or ""}">\n{code_context}\n</cited_code>',
        f"<search_results>\n{searches}\n</search_results>",
        f'<finding id="0">\n<before>{finding.get("before") or ""}</before>\n<after>{finding.get("after") or ""}</after>\n'
        f'<reason>{finding.get("reason") or ""}</reason>\n</finding>'])
    for again in ("", "\n\nReply with one JSON object that has the keys verdict, after and why."):
        data = _call_json(DISPROVE_SYSTEM, content + again, effort="high", schema=DISPROVE_SCHEMA)
        rows = data.get("verdicts")
        v = rows[0] if isinstance(rows, list) and rows and isinstance(rows[0], dict) else data
        if v.get("verdict") in ("correct", "fix", "wrong"):
            return {k: str(v.get(k) or "") for k in ("verdict", "after", "why")}
    return {"verdict": "wrong", "after": "", "why": "The second review gave no verdict."}


BLIND_SYSTEM = """You are given two versions of one passage of documentation, A and B, and code from the product. Decide which version the code supports, for exactly the thing the passage is about.
- "A" or "B": the code shows that version is true and the other is false.
- "neither": the code shown doesn't settle it, both could be true, or the code is about something else.
Read the code literally: follow constants to their values and conditions to their effect. "why": one sentence quoting the deciding code."""

BLIND_SCHEMA = {
    "type": "object",
    "properties": {"why": {"type": "string"}, "pick": {"type": "string", "enum": ["A", "B", "neither"]}},
    "required": ["why", "pick"],
    "additionalProperties": False,
}


def blind_check(*, repo: str, page_path: str, heading: str, before: str, after: str, code_context: str, searches: str) -> bool:
    """True when a reader who isn't told which version is the documentation and which the fix picks the fix."""
    flip = len(before) % 2 == 0  # not always in the same place
    a, b = (after, before) if flip else (before, after)
    content = "\n\n".join([f"<repository>{repo}</repository>", f"<page>{page_path}\n{heading}</page>",
                           f"<code>\n{code_context}\n</code>", f"<search_results>\n{searches}\n</search_results>",
                           f"<A>\n{a}\n</A>", f"<B>\n{b}\n</B>"])
    return _call_json(BLIND_SYSTEM, content, effort="high", schema=BLIND_SCHEMA).get("pick") == ("A" if flip else "B")


# ---------- Agent tests ----------

TASK_SYSTEM = """You write one short task for a coding agent that will only have a documentation page to work from. You get the page and one passage on it that is being corrected ("old" becomes "new").
The task must be something a developer would really ask for, and must need exactly the fact that changed, so that an agent following the old text gets it wrong and one following the new text gets it right. Ask for one line of code, one command or one value.
Describe the goal in plain words. Never mention the old or new name or value, that anything changed, or that the docs may be wrong."""
TASK_SCHEMA = {"type": "object", "properties": {"task": {"type": "string"}}, "required": ["task"], "additionalProperties": False}
AGENT_SYSTEM = ("You are a coding agent. Use only the documentation you are given: it is your only source of truth. "
                "Reply with only the code, command or value asked for, with no explanation and no code fences.")


def agent_task(*, flag: dict, page_text: str) -> str:
    content = (f"<page path=\"{flag.get('docsPath')}\">\n{page_text[:int(input_budget() * 0.4)]}\n</page>\n\n"
               f"<old>\n{flag.get('before')}\n</old>\n<new>\n{flag.get('after')}\n</new>")
    return str(_call_json(TASK_SYSTEM, content, effort="low", schema=TASK_SCHEMA, max_tokens=4000).get("task") or "").strip()[:600]


def agent_answer(*, task: str, page_text: str) -> str:
    return _call(AGENT_SYSTEM, f"<documentation>\n{page_text}\n</documentation>\n\n<task>{task}</task>", effort="low", max_tokens=4000).strip()


# ---------- Changelog drafts ----------

CHANGELOG_SYSTEM = """You write release notes for developers from merged code changes. Group into sections, using only those that apply: Breaking changes, New, Improved, Fixed. One line per change, written for users of the product (what they can now do or must change), not for its maintainers. Mention exact names of endpoints, options, functions and flags. Leave out internal refactors, tests, CI and dependency bumps unless they change behaviour users see. Output markdown only, starting at the first section heading (###)."""


def changelog(*, repo: str, diff: str, commit_messages: str) -> str:
    content = f"<repository>{repo}</repository>\n\n<commits>\n{commit_messages}\n</commits>\n\n<diff>\n{diff}\n</diff>"
    return _call(CHANGELOG_SYSTEM, content, effort="medium").strip()


# ---------- Answers for Slack ----------

ASK_SYSTEM = """You are Syncline, which tracks where a team's documentation no longer matches their code. Answer the user's question using only the workspace data given: open flags (doc statements that are now wrong), fix pull requests and the docs health score. Be brief and concrete, suitable for a Slack message: a sentence or two, then a short list when listing things. Include page paths and PR links when relevant. If the data doesn't answer the question, say so."""


def answer(question: str, context: str) -> str:
    text = _call(ASK_SYSTEM, f"<workspace_data>\n{context}\n</workspace_data>\n\n<question>{question}</question>", effort="low", max_tokens=16000)
    return text.strip() or "I couldn't find an answer in your Syncline data."


# ---------- Questions about one flag ----------

FLAG_ASK_SYSTEM = """You are Syncline, which finds places where a team's documentation no longer matches their code. The user is looking at one flag: a docs statement Syncline believes is now wrong, with the suggested fix and the evidence. You get the flag, the current text of the docs page, and the code file that proves it (when available).
Answer the user's question about this flag directly and briefly: two to five sentences, or a short list. Ground every claim in the given page, code or flag data and name the file or line you rely on. If the evidence doesn't support the flag, say so plainly: the user may want to dismiss it. If they ask for a different fix, give the exact replacement text in a fenced block. Don't invent facts about code you weren't shown. Plain text; use `backticks` for code and paths."""


def answer_flag(question: str, flag: dict, page_text: str | None, code_file: str | None, code_text: str | None, history: list[dict]) -> str:
    keep = ("title", "kind", "severity", "status", "docsPath", "repo", "commitSha", "reason", "before", "after", "codeFile", "codeQuote", "alsoOn", "owner", "prUrl")
    parts = ["<flag>\n" + json.dumps({k: flag[k] for k in keep if flag.get(k)}, indent=1) + "\n</flag>"]
    if page_text:
        parts.append(f"<docs_page path=\"{flag.get('docsPath')}\">\n{page_text[:60000]}\n</docs_page>")
    if code_text:
        parts.append(f"<code_file path=\"{code_file}\">\n{code_text[:60000]}\n</code_file>")
    if history:
        convo = "\n".join(f"{'User' if m.get('role') == 'user' else 'Syncline'}: {str(m.get('text', ''))[:2000]}" for m in history[-8:])
        parts.append(f"<earlier_conversation>\n{convo}\n</earlier_conversation>")
    parts.append(f"<question>{question}</question>")
    text = _call(FLAG_ASK_SYSTEM, "\n\n".join(parts), effort="low", max_tokens=16000)
    return text.strip() or "I couldn't work that out from this flag's evidence."
