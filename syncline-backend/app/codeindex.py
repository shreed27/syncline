"""Every name in a codebase, so a check can tell "not in this excerpt" from "nowhere in the code".

A repo is downloaded once as a tarball into a temporary folder and indexed by word. Absence is only ever claimed from a
complete index: when a watched repo couldn't be read in full, `complete` is False and nothing is called missing.
"""
import os
import re
import shutil
import tarfile
import tempfile
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .symbols import Symbols

WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DASHED = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)+")  # CLI flags and ids
DEFINES = re.compile(r"\b(?:class|interface|type|function|def|enum|struct|const|let|var)[ \t]+\*?([A-Za-z_$][\w$]*)|^([A-Za-z_]\w*)[ \t]*(?::[^=\n]{1,80})?=(?!=)", re.M)
HUMP = re.compile(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])")
DOC_FILE = re.compile(r"\.(md|mdx|markdown|rst|adoc)$|(^|/)(changelog|license|licence|notice)[^/]*$", re.I)
BINARY = re.compile(r"\.(png|jpe?g|gif|ico|webp|avif|icns|pdf|zip|gz|tgz|bz2|xz|7z|jar|war|woff2?|ttf|otf|eot|mp[34]|mov|webm|wav|ogg|flac|"
                    r"wasm|so|dylib|dll|exe|bin|node|onnx|pt|sqlite|db|psd|fig|sketch)$", re.I)
TEST_PATH = re.compile(r"(^|/)(tests?|__tests__|spec|e2e|fixtures?)/|([._-](test|spec)|(^|/)test[_-]|test-support|test-utils|\.generated)", re.I)
CI_FILE = re.compile(r"(^|/)\.(github|gitlab|circleci|buildkite)/|(^|/)(scripts?|ci)/|lock(\.json|\.ya?ml|file)?$|AGENTS\.|CODEOWNERS|"
                     r"(^|/)\.?(i18n|locales?|translations?)/|\.(jsonl|snap|svg|css|csv|patch|po|xcstrings)$", re.I)
GENERIC_PAGE = {"docs", "doc", "index", "readme", "overview", "reference", "guide", "guides", "concepts", "content", "pages", "src", "start"}
SETS_VALUE = re.compile(r"""[=:]\s*[\[({]?\s*(["'`]|-?\d|true\b|false\b|null\b)|\?\?\s*\S""", re.I)
CONSTANT = re.compile(r"\b(DEFAULT|MAX|MIN|LIMIT|TIMEOUT|TTL)(_|\b)|_(DEFAULT|MAX|MIN|LIMIT|MS|SECONDS|TIMEOUT|TTL)\b|\b(default|max|min)[A-Z_]")
COMMON_WORDS = {"with", "this", "that", "from", "your", "when", "then", "them", "they", "will", "have", "into", "only", "also", "each", "such",
                "than", "what", "which", "where", "while", "these", "those", "uses", "used", "using", "does", "must", "should", "https", "http",
                "true", "false", "null", "const", "return", "import", "export", "function", "string", "number", "openclaw"} - {"openclaw"}
MAX_FILE = 40_000_000
MAX_TOTAL = 1_500_000_000  # unpacked bytes per repo
MAX_FILES = 200_000
POSTINGS = 60  # files remembered per word; past that a word says nothing about where it belongs


def norm(name: str) -> str:
    """fooBar, foo_bar and foo-bar are one name written for different languages."""
    return re.sub(r"[_\-\s]", "", name).lower()


class Snapshot:
    """One repo's text files on disk, indexed by word. Call close() when done."""

    def __init__(self, repo: str, root: Path, owned: bool = False):
        self.repo, self.root, self.owned = repo, Path(root), owned
        self.complete = True
        self.files: list[str] = []
        self.docs: dict[str, str] = {}  # documentation kept apart: a name only the docs mention is still missing
        self.words: dict[str, list[int]] = defaultdict(list)
        self.defined: dict[str, list[int]] = defaultdict(list)  # where a name is declared, however common it is
        self.dashed: set[str] = set()
        self._index()
        self.symbols = Symbols(self.read)

    @classmethod
    def from_tarball(cls, repo: str, tar_path: Path) -> "Snapshot":
        root = Path(tempfile.mkdtemp(prefix="syncline-"))
        complete, total, count = True, 0, 0
        archive_roots: set[str] = set()
        paths_seen: set[str] = set()
        folded_paths: set[str] = set()
        try:
            with tarfile.open(tar_path, "r|gz") as tar:
                for m in tar:
                    if m.issym() or m.islnk():
                        complete = False  # don't follow repository links; the graph must not claim a full snapshot
                        continue
                    if not m.isfile():
                        continue
                    raw_parts = PurePosixPath(m.name).parts
                    if ".." in raw_parts or (raw_parts and raw_parts[0] == "/"):
                        complete = False
                        continue
                    if len(raw_parts) < 2:
                        complete = False
                        continue
                    archive_roots.add(raw_parts[0])
                    if len(archive_roots) > 1:
                        complete = False
                    parts = raw_parts[1:]  # GitHub wraps everything in one folder
                    if not parts or BINARY.search(m.name):
                        if ".." in parts:
                            complete = False
                        continue  # links and devices are never unpacked
                    if m.size > MAX_FILE:
                        complete = False
                        continue
                    total, count = total + m.size, count + 1
                    if total > MAX_TOTAL or count > MAX_FILES:
                        complete = False
                        break
                    dest = root.joinpath(*parts)
                    if root not in dest.parents:
                        complete = False
                        continue
                    rel = PurePosixPath(*parts).as_posix()
                    if rel in paths_seen or rel.casefold() in folded_paths:
                        complete = False
                        continue
                    paths_seen.add(rel)
                    folded_paths.add(rel.casefold())
                    src = tar.extractfile(m)
                    if src is None:
                        complete = False
                        continue
                    try:
                        dest.parent.mkdir(parents=True, exist_ok=True)
                        with open(dest, "wb") as out:
                            shutil.copyfileobj(src, out)
                    except OSError:  # e.g. two names that differ only in case
                        complete = False
            snap = cls(repo, root, owned=True)
        except BaseException:
            shutil.rmtree(root, ignore_errors=True)
            raise
        snap.complete = snap.complete and complete
        return snap

    def _index(self) -> None:
        def unreadable(_error: OSError) -> None:
            self.complete = False

        for dp, dn, fns in os.walk(self.root, onerror=unreadable):
            dn[:] = sorted(d for d in dn if d not in (".git", "node_modules", ".venv"))
            if any(Path(dp, d).is_symlink() for d in dn):
                self.complete = False
            for fn in sorted(fns):
                full = Path(dp, fn)
                rel = full.relative_to(self.root).as_posix()
                if BINARY.search(fn):
                    continue
                if full.is_symlink():
                    self.complete = False
                    continue
                try:
                    size = full.stat().st_size
                except OSError:
                    self.complete = False
                    continue
                if size > MAX_FILE:
                    self.complete = False
                    continue
                t = full.read_text(errors="replace")
                if "\0" in t[:2000]:
                    self.complete = False
                    continue
                if DOC_FILE.search(rel):
                    self.docs[rel] = t
                    continue
                i = len(self.files)
                self.files.append(rel)
                self.dashed |= set(DASHED.findall(t))
                if len(t) < 2_000_000 and not TEST_PATH.search(rel):
                    for w in {a or b for a, b in DEFINES.findall(t)}:
                        self.defined[w].append(i)
                for w in set(WORD.findall(t)):
                    p = self.words[w]
                    if len(p) <= POSTINGS:
                        p.append(i)

    def read(self, path: str) -> str | None:
        p = PurePosixPath(path)
        if p.is_absolute() or ".." in p.parts:
            return None
        f = self.root / path
        return f.read_text(errors="replace") if f.is_file() and not f.is_symlink() else None

    def close(self) -> None:
        if self.owned:
            shutil.rmtree(self.root, ignore_errors=True)


class CodeIndex:
    """The watched repos one docs site covers, searched together: a name missing from one may live in another."""

    def __init__(self, snaps: list[Snapshot], complete: bool = True):
        self.snaps = {s.repo: s for s in snaps}
        self.complete = complete and bool(snaps) and all(s.complete for s in snaps)
        self._norms = {norm(w) for s in snaps for w in s.words} | {norm(w) for s in snaps for w in s.dashed}
        self._consts: dict[str, dict] = {}
        self._text: dict[tuple[str, str], list[str]] = {}
        self._segs: dict[str, dict[str, set[int]]] = {}  # folder and file names
        for s in snaps:
            segs = self._segs[s.repo] = defaultdict(set)
            for i, f in enumerate(s.files):
                for seg in f.split("/"):
                    segs[norm(seg.split(".")[0])].add(i)
        self._stems = sorted({w for s in snaps for w in s.words if w.endswith("_") and len(w) >= 6})

    def has(self, name: str) -> bool:
        """The exact name, or every part of a dotted or dashed one, is somewhere in the code."""
        if DASHED.fullmatch(name.lstrip("-")):
            return any(name.lstrip("-") in s.dashed for s in self.snaps.values())
        ws = WORD.findall(name)
        return bool(ws) and all(any(w in s.words for s in self.snaps.values()) for w in ws)

    def missing(self, name: str) -> bool:
        """Certain absence: not written in any style, and not built at run time from a prefix the code holds."""
        return (self.complete and not self.has(name) and norm(name) not in self._norms
                and not any(name.startswith(p) and len(p) >= len(name) * 0.4 for p in self._stems))

    def similar(self, repo: str, names: list[str], top: int = 4) -> dict[str, list[str]]:
        """Names in the code built from the same words: what a missing one may have become."""
        want = {n: {h.lower() for h in HUMP.findall(n)} for n in names}
        found: dict[str, list[tuple[float, str]]] = {n: [] for n in names}
        every = set().union(*want.values()) if want else set()
        for w, posts in self.snaps[repo].words.items():
            if len(w) < 6 or len(posts) > POSTINGS:
                continue
            have = {h.lower() for h in HUMP.findall(w)}
            if len(have) < 2 or not have & every:
                continue
            for n, hs in want.items():
                same = len(have & hs)
                if same >= 2 and same / len(have | hs) >= 0.4:
                    found[n].append((same / len(have | hs), w))
        return {n: [w for _, w in sorted(v, key=lambda x: (-x[0], x[1]))[:top]] for n, v in found.items()}

    def files_with(self, repo: str, word: str) -> list[str]:
        s = self.snaps[repo]
        return [s.files[i] for i in s.words.get(word, [])]

    def rarity(self, repo: str, word: str) -> float:
        n = len(self.snaps[repo].words.get(word, []))
        return 0.0 if not n or n > POSTINGS else 1 / n

    def home(self, names: set[str]) -> str | None:
        """The repo a page is about: where most of its names are defined."""
        score = {r: sum(self.rarity(r, n) > 0 for n in names) for r in self.snaps}
        best = max(score, key=score.get, default=None)
        return best if best and score[best] else None

    def affinity(self, repo: str, page: str) -> dict[str, float]:
        """{file: 0..1} for files whose folder or name is the page's own subject: docs/providers/acme.md -> plugins/acme/."""
        parts = [norm(x) for x in re.sub(r"\.\w+$", "", page).split("/")]
        out: dict[str, float] = {}
        s, weight = self.snaps[repo], 1.0
        for x in reversed([q for q in parts if len(q) >= 3 and q not in GENERIC_PAGE][-3:]):
            posts = self._segs[repo].get(x, ())
            if posts and len(posts) <= 800:
                for i in posts:
                    out[s.files[i]] = min(1.0, out.get(s.files[i], 0) + weight)
            weight *= 0.65  # the file's own name says more than the folder it's in
        return out

    def _constants(self, repo: str) -> dict[str, list[tuple[frozenset[str], str]]]:
        """{word part: [(all parts, NAME)]} for constants: archiveAfterMinutes is set by DEFAULT_ARCHIVE_AFTER_MINUTES."""
        if repo not in self._consts:
            by: dict[str, list[tuple[frozenset[str], str]]] = defaultdict(list)
            for w in self.snaps[repo].words:
                if "_" in w[1:-1] and w.isupper():
                    parts = frozenset(x.lower() for x in w.split("_") if x)
                    for x in parts:
                        by[x].append((parts, w))
            self._consts[repo] = by
        return self._consts[repo]

    def definitions(self, repo: str, name: str, near: dict[str, float], top: int = 3) -> list[tuple[str, int]]:
        """(file, line) where this name gets its value, the page's own code first, following a constant one step."""
        s = self.snaps[repo]
        parts = [h.lower() for h in HUMP.findall(name)]
        spelled = [name]
        if len(parts) >= 2:
            snake, camel = "_".join(parts), parts[0] + "".join(x.title() for x in parts[1:])
            spelled = list(dict.fromkeys([name, snake, snake.upper(), camel]))
            rare = min(parts, key=lambda x: len(self._constants(repo).get(x, ())))
            want = set(parts)
            longer = sorted((len(have), w) for have, w in self._constants(repo).get(rare, ()) if want <= have and len(have) <= len(want) + 4)
            spelled += [w for _, w in longer[:6] if w not in spelled]
        found: dict[tuple[str, int], float] = {}
        follow: set[str] = set()

        def scan(words: list[str], bonus: float) -> None:
            for n, w in enumerate(words):
                posts = s.words.get(w, [])
                files = [s.files[i] for i in posts]
                if len(posts) > POSTINGS:  # a common word: only its uses in the page's own code mean anything
                    files = [f for f, v in near.items() if v >= 0.4]
                for f in sorted((f for f in files if not CI_FILE.search(f) and not TEST_PATH.search(f)), key=lambda f: -near.get(f, 0))[:40]:
                    parsed = s.symbols.file(f)
                    sure = {i: v for i, v in parsed.values.get(w, [])} if parsed else {}
                    for i, ln in self._lines_with(repo, f, w):
                        m = re.search(r"(?<![\w])" + re.escape(w) + r"""\b["'`]?\??\s*(?::[^=:\n]{1,60}=|[:=]|\)?\s*\?\?|,)\s*(.+)""", ln)
                        if not m and i not in sure:
                            continue
                        rest = sure.get(i) or m.group(1)
                        literal = re.match(r"""[\[({]?\s*(["'`]\w|-?\d|true\b|false\b)""", rest) or re.search(r"\?\?\s*(\d|[\"'`]\w|true|false)|default\(", rest)
                        const = re.findall(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b", rest)
                        if not literal and not const:
                            continue
                        if const and bonus == 0:
                            follow.update(const[:2])
                        v = bonus + 3 * near.get(f, 0) + (2 if literal else 1) + (0.5 if re.search(r"\d", rest) else 0) + (1 if CONSTANT.search(ln) else 0) - 0.15 * n
                        v += 1 if i in sure else -0.5 if parsed else 0  # the syntax tree tells code from comments and strings
                        found[(f, i)] = max(v, found.get((f, i), 0))
        scan(spelled, 0)
        if follow:
            scan(sorted(follow)[:6], 0.5)
        return [k for k, _ in sorted(found.items(), key=lambda x: (-x[1], x[0]))[:top]]

    def _lines_with(self, repo: str, path: str, word: str) -> list[tuple[int, str]]:
        k = (repo, path)
        lines = self._text.get(k)
        if lines is None:
            if len(self._text) > 400:
                self._text = {}  # replaced, not cleared: another thread may be reading it
            lines = self._text[k] = (self.snaps[repo].read(path) or "").splitlines()
        return [(i, ln) for i, ln in enumerate(lines) if word in ln and len(ln) < 2000]

    def evidence(self, repo: str, names: set[str], budget: int, extra: list[str] | None = None, max_files: int = 12,
                 page: str = "", text: str = "") -> dict[str, str]:
        """{path: excerpt} of the code a piece of documentation is about.

        First the lines where each name on the page gets its value; then, with what room is left, files that score by the
        rare names they share with the text, by being the page's own subject, and by using the text's other words. Tests
        and CI files only describe the code, so they come last."""
        s, score = self.snaps[repo], Counter()
        near = self.affinity(repo, page) if page else {}
        words = subject_words(text)
        # Names on lines that state a value are what can be wrong: look those up first.
        stated = "\n".join(ln for ln in text.splitlines() if re.search(r"\d|(?i:default|true|false)", ln))
        order = sorted(names, key=lambda n: (n not in stated, text.find(n)))
        pins: dict[str, set[int]] = defaultdict(set)
        room = budget * 0.6
        for n in order[:80]:
            for f, i in self.definitions(repo, n, near, 3 if budget < 20_000 else 6):
                room -= 40 if i in pins[f] else 260
                if room > 0:
                    pins[f].add(i)
            if room <= 0:
                break
        pins = {f: at for f, at in pins.items() if at}
        for n in names:
            r = self.rarity(repo, n)
            for p in self.files_with(repo, n) if r else []:
                score[p] += 0.3 + r
        for p, w in near.items():
            score[p] += 2.5 * w
        top = [p for p, _ in score.most_common(60)]
        for p in top:
            if near.get(p) and words:
                have = {h.lower() for w in set(WORD.findall(s.read(p) or "")) for h in HUMP.findall(w)}
                score[p] += 2 * len(have & words) / len(words)
            score[p] *= 0.1 if CI_FILE.search(p) else 0.2 if TEST_PATH.search(p) else 1
        top.sort(key=lambda p: (-score[p], p))
        best = score[top[0]] if top else 0
        asked = [p for p in extra or [] if s.read(p) is not None]
        paths = list(dict.fromkeys([*asked, *[p for p in top if p in pins or score[p] >= best * 0.12][:max_files], *pins]))
        out: dict[str, str] = {}
        need = {p: sum(len(ln) for ln in self._pinned(repo, p, pins[p])) for p in paths if p in pins}
        left = budget - sum(need.values())
        for p in paths:
            t = s.read(p) or ""
            share = need.get(p, 0) + max(0, left // 2)
            x = excerpt(t, names, share, words, pins.get(p, set())) if share > 300 or p in need else ""
            if x.strip():
                out[p] = x
                left -= max(0, len(x) - need.get(p, 0))
        return out

    def _pinned(self, repo: str, path: str, at: set[int]) -> list[str]:
        lines = (self.snaps[repo].read(path) or "").splitlines()
        return [lines[j][:200] + "\n// ..." for i in at for j in (i - 1, i, i + 1) if 0 <= j < len(lines)]

    def search(self, repo: str, text: str, near: str = "", limit: int = 8) -> list[str]:
        """"path:line: text" for lines containing `text`, the cited file's own folder first, tests last."""
        s = self.snaps[repo]
        ws = [w for w in WORD.findall(text) if len(w) > 1]
        if ws:
            posts = [s.words.get(w, []) for w in ws]
            if not all(posts):
                return []
            small = [set(p) for p in posts if len(p) <= POSTINGS]
            cand = set.intersection(*small) if small else set(min(posts, key=len))
            paths = [s.files[i] for i in cand]
        else:  # a bare number: only meaningful next to the cited code
            folder = near.rsplit("/", 1)[0] if "/" in near else ""
            paths = [p for p in s.files if p == near or (folder and p.startswith(folder + "/"))][:60]
        pkg = "/".join(near.split("/")[:2])
        paths.sort(key=lambda p: (p != near, not (pkg and p.startswith(pkg + "/")), bool(TEST_PATH.search(p)), p))
        pat = re.compile(r"(?<![\w.])" + re.escape(text) + r"(?![\w])" if re.match(r"\d", text) else re.escape(text))
        out: list[str] = []
        for p in paths[:40]:
            for i, ln in enumerate((s.read(p) or "").splitlines(), 1):
                if pat.search(ln):
                    out.append(f"{p}:{i}: {ln.strip()[:200]}")
                    if len(out) >= limit:
                        return out
                    if sum(o.startswith(p + ":") for o in out) >= 3:
                        break
        return out

    def close(self) -> None:
        for s in self.snaps.values():
            s.close()


def subject_words(text: str) -> set[str]:
    """The text's meaningful words, split the way names are, to match `MAX_DURATION_SECONDS` with "maximum duration"."""
    return {h.lower() for w in WORD.findall(text) for h in HUMP.findall(w) if len(h) >= 4} - COMMON_WORDS


def excerpt(text: str, names: set[str], budget: int, words: set[str] = frozenset(), pins: set[int] = frozenset()) -> str:
    """The whole file when it fits, else its most relevant lines with "// ..." for the gaps: lines with these names, and
    lines that set a value, above all where they share words with the documentation. `pins` are always kept."""
    if len(text) <= budget:
        return text
    lines = text.splitlines()
    value: list[tuple[float, int]] = []
    for i, ln in enumerate(lines):
        found = WORD.findall(ln)
        if not found or len(ln) > 2000:
            continue
        v = 3.0 * min(2, sum(w in names for w in set(found)))
        if words:
            same = len({h.lower() for w in found for h in HUMP.findall(w)} & words)
            v += 0.8 * min(same, 4)
            if SETS_VALUE.search(ln):
                v += 1.5 if same or CONSTANT.search(ln) else 0.3
                v += 1.5 if CONSTANT.search(ln) else 0
        if v >= 1.5:
            value.append((v, i))
    keep = {j for i in pins for j in (i - 1, i, i + 1) if 0 <= j < len(lines)}
    size = sum(min(len(lines[j]), 200) + 1 for j in keep) + 7 * len(pins)
    for _, i in sorted(value, key=lambda x: (-x[0], x[1])):
        near = [j for j in range(max(0, i - 1), min(len(lines), i + 3)) if j not in keep]
        cost = sum(min(len(lines[j]), 200) + 1 for j in near) + 7
        if size + cost > budget:
            if size > budget * 0.9:
                break
            continue
        keep.update(near)
        size += cost
    out, prev = [], -1
    for i in sorted(keep):
        if i != prev + 1:
            out.append("// ...")
        out.append(lines[i][:200])
        prev = i
    return "\n".join(out)[:budget]
