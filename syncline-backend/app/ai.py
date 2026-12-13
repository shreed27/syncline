"""Claude calls: which docs pages a change touches, what on them is now wrong, baseline audits, changelogs, and answers.

Every workspace runs on its own Anthropic API key (Settings → AI). Syncline never runs on a key of its own.
Each call is metered against the workspace's monthly AI cap.
"""
import contextvars
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone

import anthropic
import httpx

from .settings import env

MODEL = env("ANTHROPIC_MODEL", "claude-opus-5-5")
# Optional AI gateway that speaks the Anthropic Messages format (e.g. https://api.bazaarlink.ai).
# When set, workspace keys are that gateway's keys and Claude-only request options are left out.
BASE_URL = env("ANTHROPIC_BASE_URL") or None
GATEWAY = bool(BASE_URL)
# "openai" when the gateway only speaks the OpenAI chat-completions format (e.g. Groq at
# https://api.groq.com/openai/v1). Such calls go over plain HTTP, not the Anthropic SDK.
AI_FORMAT = (env("AI_FORMAT", "anthropic") or "anthropic").strip().lower()
OPENAI_FORMAT = GATEWAY and AI_FORMAT == "openai"

# USD per million tokens: (input, output, cache read, cache write). Used for the in-app estimate only;
# the Anthropic Console has the real bill. Cache writes assume the 5-minute rate (1.25x input).
PRICES = {
    "claude-opus-5-5": (4.0, 20.0, 0.20, 5.0),
    "claude-opus-5": (5.0, 25.0, 0.50, 6.25),
    "claude-fable-5-2": (8.0, 40.0, 0.20, 10.0),
}

_workspace_key: contextvars.ContextVar[str | None] = contextvars.ContextVar("anthropic_key", default=None)
_workspace_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("ai_workspace", default=None)
_clients: dict[str, anthropic.Anthropic] = {}


class AiError(Exception):
    pass


@contextmanager
def using_key(key: str | None, ws_id: str | None = None):
    """Calls inside this block run on `key` (the workspace's own key) and are metered to `ws_id`."""
    t1 = _workspace_key.set(key or None)
    t2 = _workspace_id.set(ws_id)
    try:
        yield
    finally:
        _workspace_key.reset(t1)
        _workspace_id.reset(t2)


def has_key() -> bool:
    """True when this workspace has connected its own Anthropic API key."""
    return bool(_workspace_key.get())


def client() -> anthropic.Anthropic:
    key = _workspace_key.get()
    if not key:
        raise AiError("No AI key yet. Add your Anthropic API key in Settings → AI.")
    if key not in _clients:
        # A stalled provider must not freeze a check: give up when no data arrives for 5 minutes (streams send
        # data continuously, so long answers are unaffected), and the next check tries again.
        _clients[key] = anthropic.Anthropic(api_key=key, base_url=BASE_URL, timeout=300.0, max_retries=2)
    return _clients[key]


def check_key(key: str) -> str | None:
    """None when Anthropic accepts the key and it can use MODEL; otherwise what's wrong, in plain words."""
    if OPENAI_FORMAT:
        try:
            r = httpx.get(f"{BASE_URL.rstrip('/')}/models/{MODEL}", headers={"Authorization": f"Bearer {key}"}, timeout=60)
        except httpx.HTTPError:
            return "Couldn't reach the AI service to check the key. Try again."
        if r.status_code == 401:
            return "The AI service didn't accept that key."
        if r.status_code == 404:
            return f"That key's account can't use {MODEL}."
        if r.status_code >= 400:
            return f"The AI service couldn't check the key (error {r.status_code}). Try again."
        return None
    try:
        c = anthropic.Anthropic(api_key=key, base_url=BASE_URL, max_retries=0, timeout=60)
        if GATEWAY:
            c.messages.create(model=MODEL, max_tokens=1, messages=[{"role": "user", "content": "ok"}])
        else:
            c.models.retrieve(MODEL)
    except anthropic.AuthenticationError:
        return "Anthropic didn't accept that key. Copy it again from platform.claude.com → API keys."
    except anthropic.PermissionDeniedError:
        return "That key isn't allowed to use the API. Check its workspace in the Anthropic Console."
    except anthropic.NotFoundError:
        return f"That key's account can't use {MODEL}."
    except anthropic.APIConnectionError:
        return "Couldn't reach Anthropic to check the key. Try again."
    except anthropic.APIStatusError as e:
        if e.status_code == 402:
            return "That key's account is out of credits."
        return f"Anthropic couldn't check the key (error {e.status_code}). Try again."
    return None


# ---------- Metering ----------

def month_key() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m")


def cost_usd(usage) -> float:
    p_in, p_out, p_read, p_write = PRICES.get(MODEL, (0.0, 0.0, 0.0, 0.0) if GATEWAY else PRICES["claude-opus-5-5"])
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


def _json_only(text: str) -> str:
    """Gateway models may wrap JSON in prose or code fences: keep just the object."""
    a, b = text.find("{"), text.rfind("}")
    return text[a:b + 1] if a != -1 and b > a else text


def _call_gateway(system: str, content: str, schema: dict | None, max_tokens: int) -> str:
    if schema:
        system += ("\n\nReply with only one JSON object, no prose and no code fences, matching this JSON schema:\n"
                   + json.dumps(schema))
    with client().messages.stream(
        model=MODEL,
        max_tokens=min(max_tokens, 16000),
        system=system,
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


OPENAI_MAX_OUTPUT = int(env("AI_MAX_OUTPUT_TOKENS", "8000") or 8000)
OPENAI_RETRIES = 6


def _wait_seconds(r: httpx.Response, attempt: int) -> float:
    try:
        return min(max(float(r.headers.get("retry-after", "")), 1.0), 90.0)
    except ValueError:
        return min(5.0 * 2 ** attempt, 60.0)


def _call_openai(system: str, content: str, schema: dict | None, max_tokens: int, effort: str) -> str:
    """One chat-completions call (Groq and other OpenAI-format services). Waits out per-minute rate limits."""
    key = _workspace_key.get()
    if not key:
        raise AiError("No AI key yet. Add your AI key in Settings → AI.")
    if schema:
        system += ("\n\nReply with only one JSON object, no prose and no code fences, matching this JSON schema:\n"
                   + json.dumps(schema))
    body: dict = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "max_completion_tokens": min(max_tokens, OPENAI_MAX_OUTPUT),
        "temperature": 0,
    }
    if schema:
        body["response_format"] = {"type": "json_object"}
    if "gpt-oss" in MODEL:
        # Reasoning models: reasoning tokens count toward the output budget, so keep it in step with the task.
        body["reasoning_effort"] = {"low": "low", "medium": "medium"}.get(effort, "high")
    url = f"{BASE_URL.rstrip('/')}/chat/completions"
    for attempt in range(OPENAI_RETRIES + 1):
        try:
            r = httpx.post(url, json=body, headers={"Authorization": f"Bearer {key}"}, timeout=300.0)
        except httpx.HTTPError:
            if attempt < OPENAI_RETRIES:
                time.sleep(5)
                continue
            raise AiError("Couldn't reach the AI service.")
        if r.status_code == 429 and attempt < OPENAI_RETRIES:
            time.sleep(_wait_seconds(r, attempt))
            continue
        if r.status_code == 400 and schema and "json" in r.text.lower() and "response_format" in body:
            body.pop("response_format")  # the model's JSON came out malformed: retry once without strict JSON mode
            continue
        break
    if r.status_code == 401:
        raise AiError("Your AI key was rejected. Update it in Settings → AI.")
    if r.status_code == 429:
        raise AiError("Your AI account hit its rate limit. The next check will try again.")
    if r.status_code == 413:
        raise AiError("This change is too big for the AI plan's per-minute limit. Split it or raise the plan's limits.")
    if r.status_code == 402:
        raise AiError("Your AI account is out of credits.")
    if r.status_code >= 400:
        raise AiError(f"AI request failed ({r.status_code}).")
    data = r.json()
    _record(_Usage(data.get("usage") or {}))
    choice = (data.get("choices") or [{}])[0]
    if choice.get("finish_reason") == "length":
        raise AiError("The AI response was cut off.")
    text = (choice.get("message") or {}).get("content") or ""
    return _json_only(text) if schema else text


def _call(system: str, content: str, *, effort: str, schema: dict | None = None, max_tokens: int = 32000) -> str:
    _check_cap()
    if OPENAI_FORMAT:
        return _call_openai(system, content, schema, max_tokens, effort)
    if GATEWAY:
        try:
            return _call_gateway(system, content, schema, max_tokens)
        except anthropic.AuthenticationError:
            raise AiError("Your AI key was rejected. Update it in Settings → AI.")
        except anthropic.RateLimitError:
            raise AiError("Your AI account hit its rate limit. The next check will try again.")
        except anthropic.APIStatusError as e:
            if e.status_code == 402:
                raise AiError("Your AI account is out of credits.")
            raise AiError(f"AI request failed ({e.status_code}).")
        except anthropic.APIConnectionError:
            raise AiError("Couldn't reach the AI service.")
    output_config: dict = {"effort": effort}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        # Streamed so long reviews never hit a request timeout; thinking tokens count toward max_tokens.
        with client().beta.messages.stream(
            model=MODEL,
            max_tokens=max_tokens,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",  # a declined request is re-run on Anthropic's recommended fallback model
            system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            output_config=output_config,
            messages=[{"role": "user", "content": content}],
        ) as stream:
            resp = stream.get_final_message()
    except anthropic.AuthenticationError:
        raise AiError("Your Anthropic API key was rejected. Update it in Settings → AI.")
    except anthropic.PermissionDeniedError:
        raise AiError("The Anthropic key can't be used right now. Check its billing and limits in the Anthropic Console.")
    except anthropic.RateLimitError:
        raise AiError("Your Anthropic account hit its rate limit. The next check will try again.")
    except anthropic.APIStatusError as e:
        if "credit balance" in str(e).lower():
            raise AiError("Your Anthropic account is out of credits. Add credits in the Anthropic Console.")
        raise AiError(f"AI request failed ({e.status_code}).")
    except anthropic.APIConnectionError:
        raise AiError("Couldn't reach the AI service.")
    _record(resp.usage)
    if resp.stop_reason == "refusal":
        raise AiError("The AI declined to review this change.")
    if resp.stop_reason == "max_tokens":
        raise AiError("The AI response was cut off.")
    return next((b.text for b in resp.content if b.type == "text"), "")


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
    data = json.loads(_call(PICK_SYSTEM, content, effort="medium", schema=PICK_SCHEMA, max_tokens=16000))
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
        parts.append(f'<page path="{path}">\n{text[:20000]}\n</page>')
    for i, f in enumerate(findings):
        kind = "undocumented" if f.get("kind") == "undocumented" else "wrong text"
        parts.append(f'<finding id="{i}" kind="{kind}" page="{f.get("docsPath")}">\n<before>{f.get("before") or ""}</before>\n'
                     f'<after>{f.get("after") or ""}</after>\n<reason>{f.get("reason") or ""}</reason>\n</finding>')
    data = json.loads(_call(VERIFY_SYSTEM, "\n\n".join(parts), effort="high", schema=VERIFY_SCHEMA))
    return {v["id"]: v for v in data.get("verdicts", []) if isinstance(v.get("id"), int)}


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
               style_rules: str = "", api_spec: str = "", feedback: list[str] | None = None, facts: str = "") -> tuple[list[dict], list[dict]]:
    """(wrong statements and examples, undocumented additions) for one code change."""
    parts = [f"<repository>{repo}</repository>", f"<commits>\n{commit_messages}\n</commits>", f"<diff>\n{diff}\n</diff>"]
    if facts:
        parts.append("<detected_changes>\nRenames and changed values found mechanically in the diff. Check every page that "
                     "mentions one; the list can be incomplete and a value can be internal.\n" + facts + "\n</detected_changes>")
    parts += _extras(style_rules, api_spec, feedback or [])
    if all_pages:
        parts.append("<all_docs_pages>\n" + "\n".join(all_pages[:400]) + "\n</all_docs_pages>")
    for path, text in pages.items():
        parts.append(f'<page path="{path}">\n{text}\n</page>')
    data = json.loads(_call(FLAGS_SYSTEM, "\n\n".join(parts), effort="high", schema=FLAGS_SCHEMA))
    return data.get("flags", []), data.get("missing", [])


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
    data = json.loads(_call(MAP_SYSTEM, content, effort="medium", schema=MAP_SCHEMA))
    known_pages, known_files = set(page_heads), set(code_paths)
    return {m["docsPath"]: [f for f in m["files"] if f in known_files][:6] for m in data.get("pages", []) if m["docsPath"] in known_pages}


AUDIT_SYSTEM = f"""You audit one documentation page against the current source code it describes. The code is the source of truth.
Report statements and code examples on the page that contradict the code as it is now: wrong defaults, limits, parameter or option names, endpoints, types, required values, return shapes, function signatures, imports, and examples that would fail. Only report what the given code proves. Do not report style issues, missing coverage, or anything you'd have to guess.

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
    data = json.loads(_call(AUDIT_SYSTEM, "\n\n".join(parts), effort="high", schema=AUDIT_SCHEMA))
    return data.get("flags", [])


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
