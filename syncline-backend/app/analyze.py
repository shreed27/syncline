"""One code change against one docs site: every finding, each with a confidence and the checks behind it.

Used by daily checks, PR warnings and the accuracy eval, so all three measure the same thing.

1. Facts: renames and changed values read from the diff without AI (facts.py).
2. Pages: the AI's pick, plus every page that mentions a changed fact.
3. Findings: the AI compares those pages with the change. Large changes are reviewed in parts, not cut off.
4. Safety net: docs code still using a removed name is flagged even if the AI missed it.
5. Proof: a finding's quoted text must be on the page, exactly.
6. Grounding: every value or name a fix introduces must appear in the change.
7. Second review: an independent AI pass marks each finding correct, corrects its fix, or rejects it.
8. Confidence: high when the rules and the review agree (or review + grounding), otherwise medium or low.
"""
import re

from . import ai, facts

CHUNK_CHARS = 120_000  # per AI review; larger changes are reviewed in parts
MAX_PAGES = 12  # pages compared per part
HEADS_MAX_PAGES = 80


class StaticDocs:
    """Docs from a dict, for tests and the eval."""

    def __init__(self, pages: dict[str, str]):
        self._p = pages

    def pages(self) -> list[str]:
        return list(self._p)

    def text(self, page: str) -> str | None:
        return self._p.get(page)


def page_heads(docs) -> dict[str, str]:
    pages = docs.pages()
    if len(pages) > HEADS_MAX_PAGES:
        return {}
    return {p: " ".join(ln.strip() for ln in (docs.text(p) or "").splitlines() if ln.strip())[:240] for p in pages}


def split_diff(diff: str, size: int = CHUNK_CHARS) -> list[str]:
    """The diff in parts of whole files, each under `size` where a single file allows."""
    files, cur = [], []
    for line in diff.splitlines(keepends=True):
        if line.startswith("--- ") and line.rstrip().endswith(")") and cur:
            files.append("".join(cur))
            cur = []
        cur.append(line)
    if cur:
        files.append("".join(cur))
    parts, buf = [], ""
    for f in files:
        if buf and len(buf) + len(f) > size:
            parts.append(buf)
            buf = ""
        buf += f
    if buf:
        parts.append(buf)
    return parts or [diff]


SOURCE_WORD = re.compile(r"[A-Za-z_][\w-]{2,}|\d[\d_.,]*\d")


def _changed_words(diff: str) -> set[str]:
    out: set[str] = set()
    for ln in diff.splitlines():
        if ln[:1] in "+-" and not ln.startswith(("+++", "---")):
            out |= set(SOURCE_WORD.findall(ln))
    return out


def trim_page(text: str, words: set[str], size: int, must: list[str] = ()) -> str:
    """The page whole when it fits, else the sections that mention what changed (and hold `must`), in page order."""
    if len(text) <= size:
        return text
    secs = [s[i:i + size // 2] for s in re.split(r"(?m)^(?=#{1,4} )", text) for i in range(0, len(s), size // 2)]
    score = lambda s: 1000 * sum(m in s for m in must if m) + len(words & set(SOURCE_WORD.findall(s)))  # noqa: E731
    keep, used = set(), 0
    for i in sorted(range(len(secs)), key=lambda i: -score(secs[i])):
        if used + len(secs[i]) <= size:
            keep.add(i)
            used += len(secs[i])
    out, last = [], -1
    for i in sorted(keep):
        if i != last + 1:
            out.append("\n[... part of the page left out ...]\n")
        out.append(secs[i])
        last = i
    return "".join(out) + ("" if last == len(secs) - 1 else "\n[... part of the page left out ...]\n")


def _batches(texts: dict[str, str], size: int) -> list[dict[str, str]]:
    out: list[dict[str, str]] = [{}]
    used = 0
    for p, t in texts.items():
        if out[-1] and used + len(t) > size:
            out.append({})
            used = 0
        out[-1][p] = t
        used += len(t)
    return out


def _find(part: str, texts: dict[str, str], **kw) -> tuple[list[dict], list[dict]]:
    """find_flags over as many calls as the model's limits need."""
    words = _changed_words(part)

    def go(budget: int):
        d = part[:max(2000, int(budget * 0.45))]
        room = max(2000, int(budget * 0.4))
        fs, ms = [], []
        for batch in _batches({p: trim_page(t, words, room) for p, t in texts.items()}, room) if texts else [{}]:
            tight = budget < 50_000
            f, m = ai.find_flags(diff=d, pages=batch, **{**kw, "api_spec": kw["api_spec"][:budget // 10] if tight else kw["api_spec"],
                                                        "api_change_context": kw.get("api_change_context", "")[:budget // 8] if tight else kw.get("api_change_context", ""),
                                                        "all_pages": kw["all_pages"][:60] if tight else kw["all_pages"]})
            fs += f
            ms += m
        return fs, ms
    return ai.fit(go)


def _review(repo: str, part: str, items: list[dict], docs) -> dict[int, dict]:
    """{index in items: verdict}, in as many calls as the model's limits need."""
    words = _changed_words(part)

    def go(budget: int) -> dict[int, dict]:
        d, room = part[:max(2000, int(budget * 0.45))], max(2000, int(budget * 0.35))
        step = 40 if budget >= 50_000 else 4
        out: dict[int, dict] = {}
        for a in range(0, len(items), step):
            group = items[a:a + step]
            texts = {p: t for p in dict.fromkeys(f.get("docsPath", "") for f in group) if (t := docs.text(p))}
            each = max(1500, room // max(1, len(texts)))
            pages = {p: trim_page(t, words, each, [f.get("before") or "" for f in group if f.get("docsPath") == p]) for p, t in texts.items()}
            out |= {a + i: v for i, v in ai.verify_flags(repo=repo, diff=d, findings=group, pages=pages).items() if 0 <= i < len(group)}
        return out
    return ai.fit(go)


def _same_line(a: dict, b: dict) -> bool:
    x, y = (a.get("before") or "").strip(), (b.get("before") or "").strip()
    return a.get("docsPath") == b.get("docsPath") and bool(x) and bool(y) and (x in y or y in x)


def _cite(f: dict) -> tuple:
    return (f.get("docsPath"), (f.get("codeFile") or "").strip(), (f.get("codeQuote") or "").strip())


def _confidence(f: dict) -> str:
    rule, grounded, verified = f.get("ruleConfirmed") or f.get("source") == "rule", f.get("grounded"), f.get("verified")
    if verified is False:
        return "low"
    if rule and verified is not False:
        return "high"
    if verified and grounded:
        return "high"
    if verified or grounded:
        return "medium"
    return "low"


def _listed(pages: list[str], part: str, budget: int) -> list[str]:
    """The page list, shortened to the paths closest to the change when the model can't take all of it."""
    room = int(budget * 0.25)
    if sum(len(p) + 1 for p in pages) <= room:
        return pages
    words = {w.lower() for x in _changed_words(part) | set(SOURCE_WORD.findall(part[:400])) for w in re.findall(r"[A-Za-z][a-z]{2,}", x)}
    out, used = [], 0
    for p in sorted(pages, key=lambda p: -len(words & set(re.findall(r"[a-z]{3,}", p.lower())))):
        used += len(p) + 1
        if used > room:
            break
        out.append(p)
    return out


def analyze(*, repo: str, diff: str, messages: str, docs, style: str = "", api_spec: str = "", knowledge_context: str = "",
            api_change_context: str = "", feedback: list[str] | None = None, use_ai: bool = True, verify: bool = True) -> dict:
    """{"flags": [...], "missing": [...], "stats": {...}} for one change. Flags carry source, ruleConfirmed, grounded,
    verified and confidence. With use_ai=False only the rules run (free, used to test the rules on their own)."""
    fx = facts.extract(diff)
    hint = facts.summary(fx)
    pages_all = docs.pages()
    forced = facts.pages_mentioning(fx, docs)
    flags: list[dict] = []
    missing: list[dict] = []
    stats = {"facts": len(fx), "parts": 0, "forcedPages": forced, "ruleAdded": 0, "unproven": 0, "rejected": 0, "corrected": 0}

    if use_ai:
        heads = page_heads(docs)
        parts = split_diff(diff, min(CHUNK_CHARS, max(2000, int(ai.input_budget() * 0.45))))
        for n, part in enumerate(parts):
            stats["parts"] += 1
            picked = ai.fit(lambda b: ai.pick_pages(part[:max(2000, int(b * 0.5))], messages[:b // 10], _listed(pages_all, part, b),
                                                    repo=repo, heads=heads if sum(map(len, heads.values())) < b * 0.3 else {}, facts=hint[:b // 10]))
            chosen = list(dict.fromkeys(forced + picked))[:MAX_PAGES]
            texts = {p: t for p in chosen if (t := docs.text(p))}
            f, m = _find(part, texts, repo=repo, commit_messages=messages, all_pages=pages_all,
                         style_rules=style, api_spec=api_spec, feedback=feedback, facts=hint,
                         knowledge_context=knowledge_context[:8000], api_change_context=api_change_context[:12000])
            flags += [{**x, "source": "ai", "part": n} for x in f]
            missing += [{**x, "kind": "undocumented", "source": "ai", "part": n} for x in m]
        stats["picked"] = picked if stats["parts"] == 1 else None

    # Keep only what can be proven on the page; drop repeats.
    proven, seen = [], set()
    for f in flags:
        text = docs.text(f.get("docsPath", "")) or ""
        b = facts.snap_finding(f, text)["before"]
        if facts.historical(f.get("docsPath", "")):
            stats["historical"] = stats.get("historical", 0) + 1  # release notes and changelogs record the past
            continue
        if not b.strip() or b not in text or b == f.get("after") or (f["docsPath"], b) in seen:
            stats["unproven"] += 1
            continue
        if f.get("source") == "ai" and not facts.value_proven(f, diff):
            stats["valueUnproven"] = stats.get("valueUnproven", 0) + 1  # its old number was never the code's value
            continue
        seen.add((f["docsPath"], b))
        proven.append(f)
    flags = proven

    # Safety net and cross-check from the rules.
    for r in facts.rule_flags(fx, docs) + facts.value_flags(fx, docs):
        twin = next((f for f in flags if _same_line(f, r)), None)
        if twin:
            twin["ruleConfirmed"] = twin.get("ruleConfirmed") or r["source"] == "rule"
            twin["valueConfirmed"] = twin.get("valueConfirmed") or r["source"] == "rule-value"
        elif (r["docsPath"], r["before"]) not in seen:
            seen.add((r["docsPath"], r["before"]))
            flags.append(r)
            stats["ruleAdded"] += 1

    # One change is reported once: drop a "missing" item that cites the same code as a fix already on that page.
    cited = {_cite(f) for f in flags if _cite(f)[2]}
    before_n = len(missing)

    def covered(m: dict) -> bool:
        if _cite(m) in cited:
            return True
        name = facts.defined_name(m.get("codeQuote") or "")
        return len(name) >= 3 and any(f.get("docsPath") == m.get("docsPath") and name in (f.get("after") or "") for f in flags)
    missing = [m for m in missing if not covered(m) and not facts.historical(m.get("docsPath", ""))]
    stats["duplicates"] = before_n - len(missing)

    for f in flags + missing:
        f["grounded"] = f.get("source") in ("rule", "rule-value") or facts.grounded(f, diff)

    if use_ai and verify and (flags or missing):
        items = flags + missing
        # Each finding is reviewed against the part of the change it came from, not just the start of the diff.
        for f in items:
            if "part" not in f:
                q = (f.get("codeQuote") or "").strip()
                f["part"] = next((n for n, p in enumerate(parts) if q and q in p), 0)
        verdicts: dict[int, dict] | None = {}
        try:
            for n in sorted({f["part"] for f in items}):
                at = [i for i, f in enumerate(items) if f["part"] == n]
                verdicts |= {at[i]: v for i, v in _review(repo, parts[n], [items[i] for i in at], docs).items()}
        except ai.AiError:
            verdicts = verdicts or None  # unreviewed findings need the other checks to vouch for them, below
        if verdicts is not None:
            kept_f, kept_m = [], []
            for i, f in enumerate(items):
                v = verdicts.get(i)
                if not v:
                    f["verified"] = None
                elif v["verdict"] == "wrong":
                    f["verified"] = False
                    f["reviewNote"] = v.get("why", "")[:300]
                    if not (f.get("ruleConfirmed") or f.get("source") == "rule"):
                        stats["rejected"] += 1
                        continue
                else:
                    f["verified"] = True
                    new_after = (v.get("after") or "").strip("\n")
                    if v["verdict"] == "fix" and new_after and new_after != f.get("after"):
                        candidate = {**f, "after": new_after}
                        if f.get("kind") == "undocumented" or facts.grounded(candidate, diff):
                            f["after"] = new_after
                            f["grounded"] = True
                            stats["corrected"] += 1
                (kept_m if f.get("kind") == "undocumented" else kept_f).append(f)
            flags, missing = kept_f, kept_m

    for f in flags + missing:
        f.pop("part", None)
        f["confidence"] = _confidence(f)
    if use_ai and verify:
        # Nothing backs these but the first AI pass: no rule, no grounding, no review. Saying nothing beats a wrong flag.
        unbacked = [f for f in flags + missing if f["confidence"] == "low" and f.get("verified") is None]
        stats["unbacked"] = len(unbacked)
        flags, missing = ([f for f in fs if f not in unbacked] for fs in (flags, missing))
    return {"flags": flags, "missing": missing, "stats": stats}
