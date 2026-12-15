"""What a code change changed, read from the diff without AI, and where the docs mention it.

The AI reads a change the way a person does; this module reads it mechanically, so a check has a second opinion it
can't argue with:

- `extract(diff)` finds renames (a function, parameter, flag, env var, endpoint or enum value replaced by another on
  the same line) and changed values (`DEFAULT_TIMEOUT = 30` -> `10`).
- `pages_mentioning(facts, docs)` lists the pages that mention something that changed, so they are always read,
  whatever the page picker chose.
- `rule_flags(facts, docs)` flags docs code that still uses a name the change removed, with the fix: the safety net
  for anything the AI misses.
- `grounded(flag, diff)` says whether every value a suggested fix introduces really appears in the change, which
  catches fixes the AI made up.
"""
import difflib
import re

# A token: a quoted string, an inline-code span, a CLI flag, a URL path, an identifier (dotted allowed), a number.
TOKEN = re.compile(r'"[^"\n]*"|\'[^\'\n]*\'|`[^`\n]*`|--?[A-Za-z][\w-]*|/[\w{}/.:-]+|[A-Za-z_]\w*(?:\.\w+)*|\d+(?:\.\d+)*|\S')
# Docs that record the past: never rewritten to match today's code.
HISTORICAL = re.compile(r"(^|/)(releases?|changelogs?|change-log|history|announcements?|news|blog|migrations?|"
                        r"upgrad(e|ing)|refactor|specs?|rfcs?|adrs?|decisions)(/|\.|-|_)|(^|/)changelog\b", re.I)
# Language keywords and built-in types: a swap between them is a code edit, not a rename users see.
LANGUAGE_WORDS = {"unknown", "never", "any", "void", "null", "undefined", "string", "number", "boolean", "object",
                  "bigint", "symbol", "Error", "Promise", "ReturnType", "Record", "Partial", "Required", "Readonly",
                  "Pick", "Omit", "Array", "Map", "Set", "Date", "None", "True", "False", "true", "false", "self",
                  "this", "super", "int", "str", "float", "bool", "dict", "list", "tuple", "Exception", "Awaited"}


def historical(path: str) -> bool:
    return bool(HISTORICAL.search(path or ""))


NUMBER = re.compile(r"^\d+(?:\.\d+)*$")
VERSION = re.compile(r"\d+(?:\.\d+)+")
KEYWORDS = {
    "def", "class", "return", "const", "let", "var", "function", "export", "import", "from", "self", "this", "true",
    "false", "none", "null", "str", "int", "float", "bool", "dict", "list", "string", "number", "boolean", "async",
    "await", "public", "private", "static", "readonly", "type", "interface", "new", "if", "else", "for", "while", "in",
    "not", "and", "or", "is", "with", "as", "pass", "raise", "try", "except", "func", "package", "struct", "fn", "pub",
}
TEST_FILE = re.compile(r"(^|/)(tests?|__tests__|spec)/|(_test|\.test|\.spec|_spec)\.\w+$|(^|/)test_[^/]+$")
FENCE = re.compile(r"^\s*(```|~~~)")


def _bare(tok: str) -> str:
    """The token without its quotes or backticks."""
    if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in "\"'`":
        return tok[1:-1]
    return tok


def _tokens(line: str) -> list[str]:
    return TOKEN.findall(line)


def _files(diff: str) -> list[tuple[str, list[str]]]:
    """[(path, patch lines)] from the check's diff text ("--- path (status)" headers)."""
    out: list[tuple[str, list[str]]] = []
    for line in diff.splitlines():
        m = re.match(r"^--- (.+) \((added|modified|removed|renamed|changed|copied)\)$", line)
        if m:
            out.append((m.group(1), []))
        elif out:
            out[-1][1].append(line)
    return out


def _pairs(patch: list[str]) -> tuple[list[tuple[str, str]], list[str], list[str]]:
    """(changed line pairs, all removed lines, all added lines). A run of - lines followed by + lines pairs up in order."""
    pairs, removed, added = [], [], []
    minus: list[str] = []
    plus: list[str] = []

    def flush():
        pairs.extend(zip(minus, plus))
        minus.clear()
        plus.clear()

    for line in patch:
        if line.startswith("-") and not line.startswith("---"):
            if plus:
                flush()
            minus.append(line[1:])
            removed.append(line[1:])
        elif line.startswith("+") and not line.startswith("+++"):
            plus.append(line[1:])
            added.append(line[1:])
        else:
            flush()
    flush()
    return pairs, removed, added


def _name_of(line: str) -> str:
    """The name a value belongs to: the identifier before `=` or `:` on the line, e.g. DEFAULT_TIMEOUT."""
    m = re.search(r"([A-Za-z_][\w.-]*)\??\s*(?::(?!:)|(?<![=!<>])=(?!=))", line)
    return m.group(1) if m else ""


def _interesting(tok: str) -> bool:
    b = _bare(tok)
    if len(b) < 3 or b.lower() in KEYWORDS:
        return False
    return bool(re.search(r"[A-Za-z]", b))


def extract(diff: str, code_has=None) -> list[dict]:
    """Renames and value changes in a diff. Each: {kind: rename|value, old, new, name, file, line, gone}.
    `code_has(name)`, when given, says whether a name still appears anywhere in the new codebase: a rename only
    counts as "gone" when the old name left the code entirely, not just the lines this diff touched."""
    facts: list[dict] = []
    seen = set()
    for path, patch in _files(diff):
        if TEST_FILE.search(path):
            continue
        pairs, _removed, added = _pairs(patch)
        added_tokens = {_bare(t) for ln in added for t in _tokens(ln)}
        added_tokens |= {part for t in list(added_tokens) for part in re.split(r"[.\[\]()]", t) if part}
        for old_line, new_line in pairs:
            a, b = _tokens(old_line), _tokens(new_line)
            sm = difflib.SequenceMatcher(a=a, b=b, autojunk=False)
            if sm.ratio() < 0.5:
                continue  # rewritten, not edited: no clean before/after
            for op, i1, i2, j1, j2 in sm.get_opcodes():
                if op != "replace" or i2 - i1 != 1 or j2 - j1 != 1:
                    continue
                old, new = _bare(a[i1]), _bare(b[j1])
                if old == new or old in LANGUAGE_WORDS or new in LANGUAGE_WORDS:
                    continue
                quoted = a[i1][0] in "\"'" and b[j1][0] in "\"'"
                if NUMBER.match(old) and NUMBER.match(new):
                    kind = "value"
                elif _interesting(a[i1]) and _interesting(b[j1]):
                    if re.search(r"\s", old) or re.search(r"\s", new):
                        continue  # a sentence or message changed: that's wording, not a renamed name
                    kind = "rename"
                elif quoted:
                    # A short string value ("us" -> "eu") or one wrapping a version (">=3.8" -> ">=3.10").
                    vo, vn = VERSION.search(old), VERSION.search(new)
                    if vo and vn and vo.group() != vn.group():
                        old, new = vo.group(), vn.group()
                    kind = "value"
                else:
                    continue
                key = (kind, old, new)
                if key in seen:
                    continue
                seen.add(key)
                facts.append({"kind": kind, "old": old, "new": new, "name": _name_of(new_line) or _name_of(old_line),
                              "file": path, "line": new_line.strip(), "gone": old not in added_tokens})
    if code_has:
        for f in facts:
            if f["kind"] == "rename" and f["gone"] and code_has(f["old"]):
                f["gone"] = False
    return facts


def summary(facts: list[dict]) -> str:
    """Facts as lines for the AI prompts."""
    lines = []
    for f in facts[:60]:
        if f["kind"] == "value":
            lines.append(f"- {f['name'] or 'a value'}: {f['old']} -> {f['new']}  ({f['file']})")
        else:
            lines.append(f"- `{f['old']}` -> `{f['new']}`  ({f['file']}{'' if f['gone'] else '; the old name is still used elsewhere in the change'})")
    return "\n".join(lines)


def _words(name: str) -> list[str]:
    parts = re.split(r"[_\-.]|(?<=[a-z])(?=[A-Z])", name)
    return [p.lower() for p in parts if len(p) >= 4 and p.lower() not in {"default", "max", "min"}]


def _has_token(text: str, tok: str) -> bool:
    return re.search(r"(?<![\w-])" + re.escape(tok) + r"(?![\w-])", text) is not None


def _norm(s: str) -> str:
    return re.sub(r"[_-]", "", s.lower())


def _in_code(text: str, tok: str) -> bool:
    """`tok` appears inside inline code or a code block, also when spelled with - instead of _ or in another case
    (a header parameter x_api_key is sent as X-Api-Key)."""
    in_fence = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        for s, e in _code_spans(line, in_fence):
            seg = line[s:e]
            if _has_token(seg, tok):
                return True
            if len(tok) >= 4 and re.search(r"[_-]", tok):
                if any(_norm(t) == _norm(tok) for t in re.findall(r"[\w-]+", seg)):
                    return True
    return False


def _mentions_value(line: str, f: dict) -> bool:
    """The line states the old value next to the setting's name. Every word of the name must be there (for a dotted
    path, of its last part), and a word value like "package" must look like a value (quoted or in code), not prose."""
    words = _words(f["name"].split(".")[-1])
    if not _has_token(line, f["old"]) or not all(w in line.lower() for w in words):
        return False
    if NUMBER.match(f["old"]) or VERSION.fullmatch(f["old"]):
        return True
    q = re.escape(f["old"])
    low = line.lower()
    for m in re.finditer(rf"[\"'`]{q}[\"'`]|`[^`\n]*(?<![\w-]){q}(?![\w-])[^`\n]*`", line):
        # the value must sit right after its name (`| region | "us" |`, `kind: "npm"`), not just share the line
        name_at = max((low.rfind(w, 0, m.start()) for w in words), default=-1) if words else m.start()
        if name_at != -1 and m.start() - name_at <= 40:
            return True
    return False


def pages_mentioning(facts: list[dict], docs, limit: int | None = None) -> list[str]:
    """Pages that mention something the change renamed, or a changed value next to its name."""
    out = []
    for p in docs.pages()[:limit or getattr(docs, "scan_limit", None)]:
        if historical(p):
            continue
        t = docs.text(p) or ""
        for f in facts:
            if f["kind"] == "rename" and _in_code(t, f["old"]):
                out.append(p)
                break
            if f["kind"] == "value" and any(_mentions_value(ln, f) for ln in t.splitlines()):
                out.append(p)
                break
    return out


def _code_spans(line: str, in_fence: bool) -> list[tuple[int, int]]:
    if in_fence:
        return [(0, len(line))]
    return [(m.start(), m.end()) for m in re.finditer(r"`[^`\n]+`", line)]


def rule_flags(facts: list[dict], docs, limit: int | None = None) -> list[dict]:
    """Docs code (inline code or code blocks) that still uses a name the change removed, with the name replaced.
    Only names that are gone from the new code are used, so a rename that kept the old name around flags nothing."""
    renames = [f for f in facts if f["kind"] == "rename" and f["gone"]]
    out = []
    if not renames:
        return out
    for p in docs.pages()[:limit or getattr(docs, "scan_limit", None)]:
        if historical(p):
            continue
        text = docs.text(p) or ""
        in_fence = False
        for line in text.splitlines():
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            spans = _code_spans(line, in_fence)
            if not spans:
                continue
            new_line, hit = line, None
            for f in renames:
                pat = re.compile(r"(?<![\w-])" + re.escape(f["old"]) + r"(?![\w-])")
                pieces, last, changed = [], 0, False
                for s, e in _code_spans(new_line, in_fence):
                    seg = new_line[s:e]
                    rep = pat.sub(lambda _m: f["new"], seg)  # literal: new text may hold backslashes
                    pieces.append(new_line[last:s] + rep)
                    last = e
                    changed = changed or rep != seg
                if changed:
                    new_line = "".join(pieces) + new_line[last:]
                    hit = hit or f
            if hit and new_line != line and line.strip():
                out.append({
                    "kind": "example" if in_fence else "statement", "docsPath": p, "before": line, "after": new_line,
                    "title": f"`{hit['old']}` was renamed to `{hit['new']}`",
                    "reason": f"{hit['file']} replaced `{hit['old']}` with `{hit['new']}`, and the docs still use the old name.",
                    "severity": "high", "codeFile": hit["file"], "codeQuote": hit["line"], "source": "rule",
                })
    return out


def _technical(tok: str) -> bool:
    """A token a fix can't invent: a number, a quoted value, inline code, or an identifier-like name."""
    b = _bare(tok)
    if len(b) < 1 or b.lower() in KEYWORDS:
        return False
    if NUMBER.match(b) or tok[0] in "\"'`":
        return True
    return bool(re.search(r"[_./-]|[a-z][A-Z]", b)) and bool(re.search(r"[A-Za-z0-9]", b))


def _parts(text: str) -> set[str]:
    """The technical pieces of a text: numbers, quoted values and code names, with dotted names split
    (`client.refund_payment` -> client, refund_payment) and inline code opened up."""
    out: set[str] = set()
    for tok in _tokens(text):
        if tok[0] == "`":
            inner = tok.strip("`")  # an unmatched backtick must not recurse on the same text
            if inner and inner != text:
                out |= _parts(inner)
            continue
        if not _technical(tok) and not re.search(r"[A-Za-z_]\w*\.\w", tok):
            continue
        b = _bare(tok)
        if NUMBER.match(b) or tok[0] in "\"'":
            out.add(b)
        else:
            out |= {x for x in re.split(r"\.", b) if x and (len(x) > 2 or NUMBER.match(x))}
    return out


def _in_source(piece: str, source: str) -> bool:
    if NUMBER.match(piece):
        return re.search(r"(?<![\d.])" + re.escape(piece) + r"(?![\d])", source) is not None
    return piece in source


def grounded(flag: dict, diff: str) -> bool:
    """True when every number, quoted value and code name the fix adds appears in the change."""
    added = _parts(flag.get("after") or "") - _parts(flag.get("before") or "")
    source = diff + "\n" + (flag.get("codeQuote") or "")
    return all(_in_source(x, source) for x in added)


def value_flags(facts: list[dict], docs, limit: int | None = None) -> list[dict]:
    """Docs lines that still state a changed value next to its name (`| Timeout | 30 seconds |` after DEFAULT_TIMEOUT
    went 30 -> 10), with the first mention of the old value replaced. Values are more ambiguous than names, so these
    only become high confidence when the second review agrees (source "rule-value")."""
    values = [f for f in facts if f["kind"] == "value" and _words(f["name"])]
    out = []
    for p in docs.pages()[:limit or getattr(docs, "scan_limit", None)]:
        if historical(p):
            continue
        text = docs.text(p) or ""
        for line in text.splitlines():
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            for f in values:
                if _mentions_value(line, f):
                    pat = re.compile(r"(?<![\w.-])" + re.escape(f["old"]) + r"(?![\w-]|\.\d)")
                    new_line = pat.sub(lambda _m: f["new"], line, count=1)
                    if new_line != line:
                        out.append({
                            "kind": "statement", "docsPath": p, "before": line, "after": new_line,
                            "title": f"{f['name']} is now {f['new']}, docs say {f['old']}",
                            "reason": f"{f['file']} changed {f['name']} from {f['old']} to {f['new']}.",
                            "severity": "medium", "codeFile": f["file"], "codeQuote": f["line"], "source": "rule-value",
                        })
                        break
    return out


def _removed_numbers(diff: str) -> set[str]:
    out: set[str] = set()
    for _path, patch in _files(diff):
        for ln in patch:
            if ln.startswith("-") and not ln.startswith("---"):
                out |= set(re.findall(r"(?<![\w.])\d+(?:\.\d+)*(?![\w.]*\w)", ln[1:]))
    return out


def value_proven(flag: dict, diff: str) -> bool:
    """A fix that swaps a number claims the docs' old number was the code's old value: that number must be on a
    line the diff removed. (A new option's default is not a changed value, so it can't overwrite another setting.)"""
    nums = lambda t: set(re.findall(r"(?<![\w.])\d+(?:\.\d+)*(?![\w.]*\w)", t or ""))  # noqa: E731
    replaced = nums(flag.get("before")) - nums(flag.get("after"))
    if not replaced or not (nums(flag.get("after")) - nums(flag.get("before"))):
        return True  # no number was swapped
    return replaced <= _removed_numbers(diff)


def defined_name(code: str) -> str:
    """The name a code line defines or sets: `def refund_payment(` -> refund_payment, `maxRetries?: number` -> maxRetries."""
    m = re.search(r"\b(?:def|function|class|const|let|var|fn|func|type|interface)\s+([A-Za-z_]\w*)", code or "")
    if not m:
        m = re.search(r"([A-Za-z_][\w-]*)\??\s*[:=]", code or "")
    return m.group(1) if m else ""


# ---------- Quotes from models that don't copy exactly ----------

# Some models write a non-breaking hyphen, a curly quote or a hard space where the page has the plain one.
PLAIN = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u00a0": " ", "\u202f": " "})


def snap(quote: str, text: str) -> str:
    """The exact passage of `text` that `quote` copies but for such characters and spacing. "" when there isn't exactly one."""
    quote = quote.strip("\n")
    if not quote.strip():
        return ""
    if quote in text:
        return quote
    words = quote.translate(PLAIN).split()
    if sum(map(len, words)) < 8:
        return ""
    found = list(re.finditer(r"\s+".join(map(re.escape, words)), text.translate(PLAIN)))  # PLAIN maps one character to one
    return text[found[0].start():found[0].end()] if len(found) == 1 else ""


def snap_finding(f: dict, text: str) -> dict:
    """`before` as the page has it, and no look-alike characters in `after` that the page doesn't use."""
    f["before"] = snap(f.get("before") or "", text) or f.get("before") or ""
    f["after"] = "".join(c if c in text else c.translate(PLAIN) for c in f.get("after") or "")
    f["title"] = (f.get("title") or "").translate(PLAIN)
    return f
