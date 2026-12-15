"""The full audit: every docs page against the code as it is today. A finding is kept only when it survives all of this.

Missing names (all pages)
  1. Names in the docs that appear nowhere in the code, in any spelling, are found mechanically from a complete index.
  2. The AI says which of those are real mistakes (not another product's name, a placeholder, or "this was removed").
Contradictions (the pages with the most checkable facts)
  1. The AI compares the page with the code that defines the names on it.
Proven mistakes (all pages, checks.py)
  1. Code samples, API calls and commands are parsed and resolved against the code. Nothing is run.
  2. The AI writes the fix, or says the page shows it on purpose.
All three
  3. Proof: the quoted docs text is on the page and the quoted code line is in the cited file, exactly.
  4. Grounding: every name and value the fix introduces exists in the code, and the parser finds nothing wrong with it.
  5. Counter-evidence: the whole codebase is searched for the old text and the new, and a second review gets those
     results with the job of disproving the finding. No clear "correct", no flag.
  6. Blind check: shown both versions without being told which is the docs, the AI must pick the fix.

A page is only sent to the AI again when its text, the code it is about, or the model has changed since it was last
checked. Pages never compared go first, then the ones compared longest ago, so every page gets its turn.
"""
import contextvars
import hashlib
import re
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import ai, facts
from .checks import Checker, Finding, blocks
from .codeindex import DEFINES, WORD, CodeIndex
from .core import now_ms

INLINE = re.compile(r"`([^`\n]+)`")
NAME = re.compile(r"(?<![\w./@#:-])(--[a-z][a-z0-9]*(?:-[a-z0-9]+)+|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[a-z][a-z0-9]*(?:_[a-z0-9]+)+|"
                  r"[a-z]+[0-9]*(?:[A-Z][a-z0-9]*)+|(?:[A-Z][a-z0-9]+){2,})(?![\w/-])")
DOTTED = re.compile(r"(?<![\w./@-])[A-Za-z_][\w-]*(?:\.(?:[\w-]+|<\w+>|\*))+(?![\w/(-])")
FILE_EXT = re.compile(r"\.(md|mdx|json5?|ya?ml|toml|tsx?|jsx?|mjs|mts|cjs|py|go|rs|rb|java|kt|swift|sh|ps1|com|io|ai|dev|org|net|app)$", re.I)
# The page itself says the thing is gone, or that the name is the reader's own.
GONE = re.compile(r"(?i)\b(remov(ed|al)|retired?|no longer|formerly|deprecated and|replac(ed|es)|renamed|unreleased|used to be|"
                  r"there is no|does not exist|doesn't exist|not implemented|planned|proposed|placeholder|your own|for example,? a)\b")
FAKE = re.compile(r"(?i)xxx|^(my|your|foo|bar|example|some|acme)|example|placeholder|foobar|_here$")
PASSAGES_PER_CALL = 6
PARTS_PER_PAGE = 10
VERSION = "1"  # raise it when a change to the checks or prompts means every page should be read again


def _names(code: str) -> set[str]:
    out = set(NAME.findall(code))
    for d in DOTTED.findall(code):
        if not FILE_EXT.search(d):
            out |= set(NAME.findall(" ".join(d.split("."))))
    return {n for n in out if len(n) >= 6}


def names_by_line(text: str) -> list[set[str]]:
    """The code names each line of a page mentions in inline code."""
    out, fence = [], False
    for ln in text.splitlines():
        if facts.FENCE.match(ln):
            fence = not fence
            out.append(set())
        else:
            out.append(set() if fence else set().union(*(_names(c) for c in INLINE.findall(ln)), set()))
    return out


def _all_names(text: str) -> set[str]:
    """Names anywhere in the page's code, for finding the files it is about."""
    out: set[str] = set().union(*names_by_line(text), set())
    for block in re.findall(r"(?:```|~~~)[^\n]*\n(.*?)(?:```|~~~)", text, re.S):
        out |= _names(block)
    return out


def own_names(text: str) -> set[str]:
    """Names a page's samples define or bring in themselves: functions, variables, parameters, imports. They're the reader's,
    so the product's code not having them means nothing."""
    out: set[str] = set()
    for _at, indent, _tag, body in blocks(text.splitlines()):
        for ln in (b.removeprefix(indent) for b in body):
            out |= {a or b for a, b in DEFINES.findall(ln)}
            if m := re.match(r"[\w.,\s]+=(?!=)", ln):  # a = …, a, b = …, self.a = …
                out |= set(WORD.findall(m[0]))
            if re.search(r"\b(def|function|fn|func|lambda|import|require|use|for|with|as|async)\b|=>", ln):
                out |= set(WORD.findall(ln))
    return out


LINK = re.compile(r"https?://[^\s)>\]]+")


def _elsewhere(line: str, repo: str) -> bool:
    """The line sends the reader to another site (an upstream API guide…), so its names belong there, not to this code."""
    return any(f"github.com/{repo}".lower() not in u.lower() for u in LINK.findall(line)) if repo else bool(LINK.search(line))


def missing_passages(text: str, index: CodeIndex, own: set[str] = frozenset(), repo: str = "") -> list[dict]:
    """Passages naming things the code doesn't have: [{names, text, line}]. Free: no AI. `own`: names the docs define themselves.
    Names on a line that links to another site are that site's, so they're left alone."""
    own = own | own_names(text)
    lines, by_line = text.splitlines(), names_by_line(text)
    known = {n for ns in by_line for n in ns if not index.missing(n)}
    everything = set().union(*by_line, set())
    if len(known) < 3 or len(known) < len(everything) * 0.5:
        return []  # mostly about something else (another product, a cloud console…)
    hits: list[tuple[int, set[str]]] = []
    for i, ns in enumerate(by_line):
        gone = {n for n in ns if n not in own and not FAKE.search(n) and index.missing(n)}
        if gone and not GONE.search(" ".join(lines[max(0, i - 1):i + 2])) and not _elsewhere(lines[i], repo):
            hits.append((i, gone))
    out: list[dict] = []
    for i, ns in hits:
        if out and i - out[-1]["end"] <= 2:
            out[-1]["end"] = i
            out[-1]["names"] |= ns
        else:
            out.append({"start": i, "end": i, "names": set(ns)})
    return [{"names": sorted(p["names"]), "line": p["start"] + 1,
             "text": "\n".join(ln[:700] for ln in lines[max(0, p["start"] - 3):p["end"] + 4])} for p in out]


def _around(text: str, piece: str, before: int, after: int) -> str:
    i = text.find(piece)
    if i < 0:
        return text[:2000]
    lines = text.splitlines()
    a = text.count("\n", 0, i)
    b = a + piece.count("\n")
    head = next((ln for ln in reversed(lines[:a]) if ln.startswith("#")), "")
    body = "\n".join(ln[:500] for ln in lines[max(0, a - before):b + after + 1])
    return body if not head or head in body else f"{head}\n...\n{body}"


def _pieces(f: dict) -> tuple[set[str], set[str]]:
    """(technical pieces the fix takes out, pieces it puts in)."""
    a, b = facts._parts(f.get("before") or ""), facts._parts(f.get("after") or "")
    return a - b, b - a


def _drop_repeats(f: dict, text: str) -> None:
    """A fix sometimes starts or ends with the line next to the quoted one, which would then be on the page twice."""
    i = text.find(f["before"])
    if i < 0:
        return
    above, below = text[:i].splitlines(), text[i + len(f["before"]):].splitlines()
    above = [ln for ln in above if ln.strip()][-1:]
    below = [ln for ln in below if ln.strip()][:1]
    mine, quoted = f["after"].split("\n"), {ln.strip() for ln in f["before"].splitlines()}
    if len(mine) > 1 and above and mine[0].strip() == above[0].strip() and mine[0].strip() not in quoted:
        mine = mine[1:]
    if len(mine) > 1 and below and mine[-1].strip() == below[0].strip() and mine[-1].strip() not in quoted:
        mine = mine[:-1]
    f["after"] = "\n".join(mine)


class Auditor:
    def __init__(self, *, repo: str, docs, index: CodeIndex, style: str = "", api_spec: str = "", feedback: list[str] | None = None,
                 checked: dict[str, list] | None = None, on_progress: Callable[[], None] | None = None):
        """`checked`: {"names:page" or "page:page": [fingerprint, when]} from earlier audits. It's kept up to date while running;
        `on_progress` is called after each page so it can be saved."""
        self.repo, self.docs, self.index = repo, docs, index
        self.checked = checked if checked is not None else {}
        self.on_progress = on_progress or (lambda: None)
        self.checker = Checker(index)
        self._lock = threading.Lock()
        self.style, self.api_spec, self.feedback = style, api_spec, feedback or []
        self.snap = index.snaps[repo]
        # aiPages: compared in this run. upToDate: nothing changed since they were last compared. waiting: left for the next audit.
        self.stats = {"pages": 0, "namePassages": 0, "provenPassages": 0, "aiPages": 0, "upToDate": 0, "waiting": 0, "raised": 0, "unproven": 0,
                      "ungrounded": 0, "disproved": 0, "kept": 0, "failedPages": 0}
        self._failures = 0

    def pages(self) -> list[str]:
        """Pages about this repo's code that describe the present."""
        out = []
        for p in self.docs.pages():
            t = None if facts.historical(p) else self.docs.text(p)
            if t and self.index.home(_all_names(t)) == self.repo:
                out.append(p)
        self.stats["pages"] = len(out)
        return out

    def run(self, ai_pages: int | None = None) -> Iterator[dict]:
        """Findings as they are proven. `ai_pages`: most pages to compare line by line in this run; the rest wait for the next."""
        pages = self.pages()
        # Parsing is quick and shares caches: do it once, here, before the threads start.
        found = {p: (missing_passages(self.docs.text(p) or "", self.index, repo=self.repo), self.checker.page(self.docs.text(p) or "")) for p in pages}
        self.stats["namePassages"] = sum(len(m) for m, _ in found.values())
        self.stats["provenPassages"] = sum(len(c) for _, c in found.values())
        done: dict[str, list[str]] = {}

        def names(p: str) -> Iterator[dict]:
            passages, proven = found[p]
            at = {n for f in proven for n in (f.name,)}
            passages = [x for x in passages if not set(x["names"]) <= at]  # already covered, with better proof
            for i in range(0, len(proven), PASSAGES_PER_CALL):
                yield from self.check_proven(p, proven[i:i + PASSAGES_PER_CALL])
            for i in range(0, len(passages), PASSAGES_PER_CALL):
                yield from self.check_names(p, passages[i:i + PASSAGES_PER_CALL])
        prints: dict[str, str] = {}
        for p, f in self._each([(f"names:{p}", p) for p in pages if any(found[p]) and not self._same("names", p, prints)], names, prints):
            done.setdefault(p, []).append(f["before"])
            yield f

        todo = [p for p in pages if not self._same("page", p, prints)]
        self.stats["upToDate"] = len(pages) - len(todo)
        todo.sort(key=lambda p: ((self.checked.get(f"page:{p}") or ["", 0])[1], -self._checkable(p)))
        now = todo if ai_pages is None else todo[:ai_pages]
        self.stats["waiting"] = len(todo) - len(now)

        def compare(p: str) -> Iterator[dict]:
            self._count("aiPages")
            return self.check_page(p)
        for p, f in self._each([(f"page:{p}", p) for p in now], compare, prints):
            if not any(f["before"] in b or b in f["before"] for b in done.get(p, [])):
                yield f

    def _print(self, page: str) -> str:
        """Changes when anything the verdict on this page rests on does: its text, the code it's about, the model, the checks."""
        text = self.docs.text(page) or ""
        code = self.index.evidence(self.repo, _all_names(text), 30_000, page=page, text=text)
        h = hashlib.sha256("\0".join([VERSION, ai.model_id(), self.api_spec, text, *(x for kv in sorted(code.items()) for x in kv)]).encode())
        return h.hexdigest()[:16]

    def _same(self, kind: str, page: str, prints: dict[str, str]) -> bool:
        """Nothing changed since this page was last checked. A page never checked isn't fingerprinted here: that takes time."""
        last = self.checked.get(f"{kind}:{page}")
        if not last:
            return False
        if page not in prints:
            prints[page] = self._print(page)
        return last[0] == prints[page]

    def _count(self, stat: str) -> None:
        with self._lock:
            self.stats[stat] += 1

    def _each(self, tasks: list[tuple[str, str]], work: Callable[[str], Iterator[dict]], prints: dict[str, str]) -> Iterator[tuple[str, dict]]:
        """(page, finding) from `work(page)` over many pages at once. One page the model can't handle doesn't end the audit, or
        lose what was already proven on it; several in a row, or a used-up plan, mean stop: pages under way are finished first."""
        def one(page: str) -> tuple[list[dict], ai.AiError | None]:
            out: list[dict] = []
            try:
                if page not in prints:
                    prints[page] = self._print(page)
                for f in work(page):
                    out.append(f)
            except ai.AiError as e:
                return out, e
            return out, None
        queue, stop = list(reversed(tasks)), None
        with ThreadPoolExecutor(max_workers=16, thread_name_prefix="audit") as pool:
            running: dict = {}
            while queue or running:
                while queue and not stop and len(running) < ai.parallel():
                    task = queue.pop()
                    running[pool.submit(contextvars.copy_context().run, one, task[1])] = task
                if not running:
                    break
                for fut in wait(running, return_when=FIRST_COMPLETED).done:
                    key, page = running.pop(fut)
                    out, err = fut.result()
                    for f in out:
                        yield page, f
                    if err is None:
                        self._failures = 0
                        self.checked[key] = [prints[page], now_ms()]
                        self.on_progress()
                    elif isinstance(err, ai.AiLimit):
                        stop = err
                    else:
                        self._count("failedPages")
                        self._failures += 1
                        if self._failures >= 4:
                            stop = stop or err
        if stop:
            raise stop

    def _checkable(self, page: str) -> int:
        t = self.docs.text(page) or ""
        numbers = len(re.findall(r"(?i)default[^\n]{0,40}\d|\d[^\n]{0,30}default|\|\s*`?\d", t))
        return min(numbers, 20) * 3 + min(sum(self.index.rarity(self.repo, n) > 0 for n in _all_names(t)), 40)

    # ---------- Mistakes the code proves ----------

    def check_proven(self, page: str, found: list[Finding]) -> Iterator[dict]:
        text = self.docs.text(page) or ""
        lines = text.splitlines()
        passages = [{"text": "\n".join(ln[:500] for ln in lines[max(0, f.line - 8):f.line + 9]), "line": f.text.strip()[:500].replace('"', "'"),
                     "problem": f.problem, "where": f"{f.path}: {f.quote}" if f.path else ""} for f in found]
        like = {w for ws in self.index.similar(self.repo, sorted({f.name.lstrip("-") for f in found})).values() for w in ws}

        def call(budget: int) -> list[dict]:
            names = _all_names("\n".join(p["text"] for p in passages)) | like | {w for f in found for w in _names(f.problem)}
            code = self.index.evidence(self.repo, names, int(min(budget * 0.55, 40_000)), extra=[f.path for f in found if f.path], page=page)
            return ai.fix_proven(repo=self.repo, page_path=page, passages=passages, code=code, style_rules=self.style, feedback=self.feedback)
        for f in ai.fit(call):
            src = found[f["id"]] if 0 <= f.get("id", -1) < len(found) else None
            f["docsPath"], f["source"] = page, "parser"
            facts.snap_finding(f, text)
            if not src or src.text.strip() not in f["before"] and f["before"].strip() not in src.text or (src.gone and re.search(rf"(?<![\w-]){re.escape(src.name)}(?![\w-])", f["after"])):
                self._count("raised")
                self._count("unproven")
                continue
            same = lambda t: sum((x.name, x.problem) == (src.name, src.problem) for x in self.checker.page(t))  # noqa: E731
            if f["before"] in text and same(text.replace(f["before"], f["after"], 1)) >= same(text):
                self._count("raised")
                self._count("ungrounded")  # the problem would still be there
                continue
            f["kind"] = src.kind
            kept = self._prove(page, f, must_quote=False, fact=src.problem)
            if kept:
                yield kept

    # ---------- Names the code doesn't have ----------

    def check_names(self, page: str, passages: list[dict]) -> Iterator[dict]:
        text = self.docs.text(page) or ""
        lines = names_by_line(text)
        gone = {n for p in passages for n in p["names"]}
        near = {n for p in passages for ns in lines[max(0, p["line"] - 12):p["line"] + 14] for n in ns} - gone
        like = {w for ws in self.index.similar(self.repo, sorted(gone)).values() for w in ws}
        paths = [m for p in passages for m in re.findall(r"`([\w./@-]+\.\w+)`", p["text"])]

        def call(budget: int) -> list[dict]:
            code = self.index.evidence(self.repo, near | like, int(min(budget * 0.6, 45_000)), extra=paths,
                                       page=page, text="\n".join(p["text"] for p in passages))
            return ai.judge_names(repo=self.repo, page_path=page, passages=passages, code=code, style_rules=self.style, feedback=self.feedback)
        for f in ai.fit(call):
            f["docsPath"], f["source"] = page, "names"
            facts.snap_finding(f, text)
            names = {n for n in gone if n in f["before"]}
            if not names or any(n in f["after"] for n in names):
                self._count("raised")
                self._count("unproven")
                continue
            kept = self._prove(page, f, must_quote=False, absent=names)
            if kept:
                yield kept

    # ---------- Statements the code contradicts ----------

    def check_page(self, page: str) -> Iterator[dict]:
        text = self.docs.text(page) or ""

        def call(budget: int, part: str) -> list[dict]:
            names = _all_names(part)
            code = self.index.evidence(self.repo, names, int(min(budget * 0.55, 60_000)), page=page, text=part)
            if not code:
                return []
            return ai.audit_page(repo=self.repo, page_path=page, page_text=part, code=code, style_rules=self.style,
                                 api_spec=self.api_spec[:budget // 6], feedback=self.feedback)
        for part in self._sections(text):
            for f in ai.fit(lambda b: call(b, part)):
                f["docsPath"], f["source"] = page, "ai"
                kept = self._prove(page, f, must_quote=True)
                if kept:
                    yield kept

    def _sections(self, text: str) -> list[str]:
        """The page whole when it fits, else in runs of sections; the parts with most checkable names first."""
        size = max(3500, min(int(ai.input_budget() * 0.3), 30_000))
        parts, cur = [], ""
        for sec in re.split(r"(?m)^(?=#{1,4} )", text):
            if cur and len(cur) + len(sec) > size:
                parts.append(cur)
                cur = ""
            cur += sec
        parts.append(cur)
        parts = [q[i:i + size] for q in parts for i in range(0, len(q), size)]
        score = lambda q: sum(self.index.rarity(self.repo, n) > 0 for n in _all_names(q))  # noqa: E731
        return [q for q in sorted(parts, key=score, reverse=True)[:PARTS_PER_PAGE] if score(q)]

    # ---------- Proof ----------

    def _grounded(self, f: dict, text: str, cited: str) -> bool:
        """Every value and name the fix adds is real (names anywhere in the code, values in the cited file or on the page),
        and the corrected page has no mistake the parser can prove that wasn't there before."""
        if f["before"] in text:
            had = {(x.name, x.problem) for x in self.checker.page(text)}
            if {(x.name, x.problem) for x in self.checker.page(text.replace(f["before"], f["after"], 1))} - had:
                return False
        for x in _pieces(f)[1]:
            number = re.fullmatch(r"[\d.,]+", x)
            if x in cited or (not number and (x in text or self.index.has(x) or self.index.search(self.repo, x, f.get("codeFile") or "", 1))):
                continue
            if number and facts._in_source(x, cited):
                continue
            return False
        return True

    def _prove(self, page: str, f: dict, *, must_quote: bool, absent: set[str] = frozenset(), fact: str = "") -> dict | None:
        self._count("raised")
        text = self.docs.text(page) or ""
        before = facts.snap_finding(f, text)["before"]
        _drop_repeats(f, text)
        path = f["codeFile"].strip()
        cited = self.snap.read(path) or "" if path else ""
        quote = f["codeQuote"] = facts.snap(f["codeQuote"], cited).strip() or f["codeQuote"].strip()
        quoted = bool(cited and quote) and all(q.strip() in cited for q in quote.splitlines() if q.strip())
        if not before.strip() or before not in text or before == f["after"] or (must_quote and not quoted):
            self._count("unproven")
            return None
        if not quoted:
            f["codeFile"] = f["codeQuote"] = path = quote = cited = ""
        if not self._grounded(f, text, cited):
            self._count("ungrounded")
            return None
        removed, added = _pieces(f)
        old_names = {x for x in removed if re.search(r"[A-Za-z]", x)}
        if not absent and not fact and not added and old_names and all(self.index.has(x) for x in old_names):
            self._count("disproved")  # says something doesn't exist, and it does
            return None

        searches, contradicted = [f"Proven by a parser: {fact}"] if fact else [], False
        subject = sorted((n for n in _names(before) if n not in removed), key=lambda n: -self.index.rarity(self.repo, n))[:3]
        for x in [*sorted(removed), *sorted(added), *subject]:
            found = self.index.search(self.repo, x, path)
            if not fact and x in old_names and len(x) >= 4 and found and path:
                folder = "/".join(path.split("/")[:2])
                contradicted = contradicted or any(h.startswith(folder) for h in found)
            searches.append(f'"{x}":\n' + ("\n".join(f"  {h}" for h in found) if found else "  no match anywhere in the code"))
        code = _around(cited, quote.splitlines()[0].strip(), 22, 28) if quoted else ""

        def review(budget: int) -> dict:
            return ai.disprove(repo=self.repo, page_path=page, context=_around(text, before, 10, 8)[:int(budget * 0.3)], finding=f,
                               code_context=code[:int(budget * 0.3)], searches="\n".join(searches)[:int(budget * 0.35)])
        v = ai.fit(review)
        if v["verdict"] == "fix":
            better = facts.snap_finding({**f, "after": v["after"].strip("\n")}, text)
            ok = better["after"] != before and not any(n in better["after"] for n in absent) and self._grounded(better, text, cited)
            if not ok:
                v["verdict"] = "wrong"
            else:
                f = better
        if v["verdict"] != "wrong" and not absent:
            # Once more without saying which version is the docs, so the reviewer can't just agree with the claim.
            heading = next((ln for ln in reversed(text[:text.find(before)].splitlines()) if ln.startswith("#")), "")
            sure = ai.fit(lambda b: ai.blind_check(repo=self.repo, page_path=page, heading=heading, before=before, after=f["after"],
                                                  code_context=code[:int(b * 0.4)], searches="\n".join(searches)[:int(b * 0.35)]))
            if not sure:
                v["verdict"] = "wrong"
        if v["verdict"] == "wrong":
            self._count("disproved")
            return None
        f.update(grounded=True, verified=True, ruleConfirmed=bool(absent or fact), reviewNote=v["why"][:300],
                 confidence="high" if not contradicted and (absent or added or fact) else "medium")  # no name or value to check: never certain
        self._count("kept")
        return f
