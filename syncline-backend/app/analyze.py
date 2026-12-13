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


def analyze(*, repo: str, diff: str, messages: str, docs, style: str = "", api_spec: str = "",
            feedback: list[str] | None = None, use_ai: bool = True, verify: bool = True) -> dict:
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
        for part in split_diff(diff):
            stats["parts"] += 1
            picked = ai.pick_pages(part, messages, pages_all, repo=repo, heads=heads, facts=hint)
            chosen = list(dict.fromkeys(forced + picked))[:MAX_PAGES]
            texts = {p: t for p in chosen if (t := docs.text(p))}
            f, m = ai.find_flags(repo=repo, diff=part, commit_messages=messages, pages=texts, all_pages=pages_all,
                                 style_rules=style, api_spec=api_spec, feedback=feedback, facts=hint)
            flags += [{**x, "source": "ai"} for x in f]
            missing += [{**x, "kind": "undocumented", "source": "ai"} for x in m]
        stats["picked"] = picked if stats["parts"] == 1 else None

    # Keep only what can be proven on the page; drop repeats.
    proven, seen = [], set()
    for f in flags:
        text = docs.text(f.get("docsPath", "")) or ""
        b = f.get("before") or ""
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
    missing = [m for m in missing if not covered(m)]
    stats["duplicates"] = before_n - len(missing)

    for f in flags + missing:
        f["grounded"] = f.get("source") in ("rule", "rule-value") or facts.grounded(f, diff)

    if use_ai and verify and (flags or missing):
        items = flags + missing
        pages = {p: t for p in dict.fromkeys(f.get("docsPath", "") for f in items) if (t := docs.text(p))}
        try:
            verdicts = ai.verify_flags(repo=repo, diff=diff[:CHUNK_CHARS], findings=items, pages=pages)
        except ai.AiError:
            verdicts = None  # keep the findings, unreviewed: confidence comes from the other checks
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
        f["confidence"] = _confidence(f)
    return {"flags": flags, "missing": missing, "stats": stats}
