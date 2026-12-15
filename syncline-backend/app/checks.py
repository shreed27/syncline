"""Mistakes in the docs that the code proves without AI.

Examples   imports, calls, options and methods in code samples, resolved against the product's own packages.
API        endpoints the docs name, against the OpenAPI files in the repos.
Commands   flags passed to the product's own command-line tools.

Nothing is run: samples are only parsed. Each check stays quiet unless it can see every place the name could come from
(a class with an unknown base, **kwargs, an index signature or a generic wrapper all mean "can't tell").
"""
import json
import re
from dataclasses import dataclass

import yaml

from . import facts
from .codeindex import CI_FILE, TEST_PATH, CodeIndex
from .symbols import FENCE_LANG, Func, Param, Type, parse, txt, walk

FENCE = re.compile(r"^(\s*)(```+|~~~+)\s*([\w+-]*)")


def blocks(lines: list[str]) -> list[tuple[int, str, str, list[str]]]:
    """(first line of code, indent, language, code lines) of each fenced block."""
    out, start = [], None
    for i, ln in enumerate(lines):
        m = FENCE.match(ln)
        if start is None and m:
            start = (i + 1, m[1], m[3].lower(), m[2])
        elif start is not None and m and m[2].startswith(start[3]) and not m[3]:
            out.append((start[0], start[1], start[2], lines[start[0]:i]))
            start = None
    return out


SHELL = {"", "bash", "sh", "shell", "console", "zsh", "text"}
OLD_BLOCK = re.compile(r"(?i)\b(before|old|legacy|deprecated|don't|do not|wrong|incorrect|previously|v\d+ \(|✗|❌)\b")
FAKE = re.compile(r"(?i)xxx|\b(my|your|foo|foobar|bar|example|some|acme|placeholder)\b")
BEFORE, AFTER = re.compile(r"(?i)(#|//|/\*)\W*(before|old|v\d+\b|wrong|bad|don't)\b"), re.compile(r"(?i)(#|//|/\*)\W*(after|new|now|good|right|correct|instead)\b")
METHODS = ("get", "post", "put", "patch", "delete", "head", "options")


@dataclass
class Finding:
    line: int  # on the page, from 0
    text: str  # the page's line
    name: str  # the piece that is wrong
    problem: str  # what the code says, as a fact
    path: str = ""  # where the code says it
    quote: str = ""
    kind: str = "example"
    gone: bool = True  # the name must not be in the fix (False when something is missing next to it)


class Checker:
    def __init__(self, index: CodeIndex):
        self.index = index
        self._packages: dict[str, tuple[str, str]] | None = None
        self._commands: set[str] | None = None
        self._specs: list[dict] | None = None

    def page(self, text: str) -> list[Finding]:
        out: list[Finding] = []
        for check in (self.examples, self.api, self.commands):
            try:
                out += check(text)
            except Exception as e:  # a sample this odd is left to the AI
                print(f"check skipped: {type(e).__name__}: {e}")
        seen, keep = set(), []
        for f in out:
            if (f.line, f.name) not in seen:
                seen.add((f.line, f.name))
                keep.append(f)
        return keep

    # ---------- What the repos publish ----------

    def packages(self) -> dict[str, tuple[str, str]]:
        """{import name: (repo, folder)} for npm and Python packages in the watched repos."""
        if self._packages is None:
            self._packages = {}
            self._commands = set()
            for repo, s in self.index.snaps.items():
                for p in s.files:
                    if TEST_PATH.search(p):
                        continue
                    folder = p.rsplit("/", 1)[0] if "/" in p else ""
                    if p.endswith("package.json"):
                        try:
                            d = json.loads(s.read(p) or "")
                        except ValueError:
                            continue
                        if isinstance(d, dict) and isinstance(d.get("name"), str):
                            self._packages[d["name"]] = (repo, folder)
                            b = d.get("bin")
                            self._commands |= set(b) if isinstance(b, dict) else {d["name"].split("/")[-1]} if isinstance(b, str) else set()
                    elif p.endswith("pyproject.toml"):
                        import tomllib
                        try:
                            d = tomllib.loads(s.read(p) or "")
                        except tomllib.TOMLDecodeError:
                            continue
                        self._commands |= set((d.get("project") or {}).get("scripts") or {}) | set(((d.get("tool") or {}).get("poetry") or {}).get("scripts") or {})
                    elif p.endswith("/__init__.py") and folder.count("/") <= (1 if folder.startswith(("src/", "lib/", "python/")) else 0):
                        self._packages.setdefault(folder.split("/")[-1], (repo, folder))
        return self._packages

    def _package(self, module: str, python: bool) -> tuple[str, str] | None:
        pk = self.packages()
        if python:
            hit = pk.get(module.split(".")[0])
            return hit if hit and self.index.snaps[hit[0]].read(f"{hit[1]}/__init__.py") is not None else None
        names = module.split("/")
        return pk.get("/".join(names[:2]) if module.startswith("@") else names[0])

    # ---------- Names ----------

    def _files(self, repo: str, name: str) -> list[str] | None:
        """Non-test files naming it; None when it's too common to look through."""
        s = self.index.snaps[repo]
        posts = s.words.get(name, [])
        return None if len(posts) > 60 else [s.files[i] for i in posts if not TEST_PATH.search(s.files[i]) and not CI_FILE.search(s.files[i])]

    def _exported(self, name: str) -> bool:
        """True unless it's certain that no file in any watched repo exports it."""
        if not self.index.complete:
            return True
        for repo, s in self.index.snaps.items():
            if name in s.defined:
                return True
            files = self._files(repo, name)
            if files is None:
                return True
            for f in files:
                parsed = s.symbols.file(f)
                if parsed is None and not f.endswith((".json", ".md", ".yaml", ".yml", ".toml", ".sh", ".html")):
                    return True  # a language we don't parse may define it
                if parsed and (name in parsed.exports or name in parsed.funcs or name in parsed.types and f.endswith(".d.ts")):
                    return True
                if parsed and re.search(rf"(exports\.|module\.exports|__all__|import[^\n]*){re.escape(name)}\b|exports\s*=\s*\{{[^}}]*\b{re.escape(name)}\b", s.read(f) or ""):
                    return True
        return False

    def _defs(self, repo: str, folder: str, name: str) -> list[tuple[str, Func | Type]] | None:
        """Every definition of a function or type in the package. None when some can't be seen."""
        s, out = self.index.snaps[repo], []
        for f in [s.files[i] for i in s.defined.get(name, [])]:
            if folder and not f.startswith(folder + "/"):
                continue
            parsed = s.symbols.file(f)
            if parsed is None:
                continue
            out += [(f, x) for x in parsed.funcs.get(name, [])] + [(f, x) for x in parsed.types.get(name, [])]
        return out

    def _whole(self, repo: str, folder: str, t: Type, depth: int = 0) -> Type | None:
        """The type with everything it inherits, or None when a base is out of sight."""
        if t.open or depth > 4:
            return None
        out = Type(t.name, t.line, [], dict(t.fields), dict(t.methods), model=t.model)
        for b in t.bases:
            ds = self._defs(repo, "", b.split(".")[-1])
            if not ds or len(ds) != 1 or not isinstance(ds[0][1], Type):
                return None
            base = self._whole(repo, folder, ds[0][1], depth + 1)
            if base is None:
                return None
            out.fields = {**base.fields, **out.fields}
            out.methods = {**base.methods, **out.methods}
            out.model = out.model or base.model
        return out

    # ---------- Code samples ----------

    def examples(self, text: str) -> list[Finding]:
        out: list[Finding] = []
        lines = text.splitlines()
        known: dict[str, dict] = {}  # what earlier samples on the page set up, by language family
        for at, indent, tag, body in blocks(lines):
            lang = FENCE_LANG.get(tag)
            if lang not in ("python", "javascript", "tsx"):
                continue
            intro = " ".join(lines[max(0, at - 4):at])
            if OLD_BLOCK.search(intro) or GONE_NEAR.search(intro):
                continue
            code = "\n".join(ln.removeprefix(indent) for ln in body)
            root = parse(code, lang)
            py = lang == "python"
            scope = known.setdefault("py" if py else "js", {})

            def add(node, name: str, problem: str, path: str = "", line: int | None = None, gone: bool = True) -> None:
                row = at + node.start_point[0]
                said = next((ln for ln in reversed(lines[at:row + 1]) if BEFORE.search(ln) or AFTER.search(ln)), "")
                if FAKE.search(name) or (said and not AFTER.search(said)):
                    return
                if row >= len(lines) or name not in lines[row] or re.search(r"(#|//).*\b(old|removed|deprecated|not supported|error)\b", lines[row], re.I):
                    return
                src = (self.index.snaps[add.repo].read(path) or "").splitlines() if path else []
                out.append(Finding(row, lines[row], name, problem, path, src[line].strip()[:300] if line is not None and line < len(src) else "", gone=gone))
            (self._python if py else self._js)(root, scope, add)
        return out

    def _import(self, scope: dict, add, node, module: str, name: str, local: str, python: bool) -> None:
        pkg = self._package(module, python)
        scope.pop(local, None)
        if not pkg:
            return
        add.repo = pkg[0]
        s = self.index.snaps[pkg[0]]
        if python and ((f"{pkg[1].rsplit('/', 1)[0] + '/' if '/' in pkg[1] else ''}{module.replace('.', '/')}/{name}.py") in s.files
                       or any(f.startswith(f"{pkg[1]}/{name}/") for f in s.files)):
            return  # a module, not a name
        if not self._exported(name):
            add(node, name, f"`{module}` has no export called `{name}`: no file in the code defines or exports it.")
            return
        ds = self._defs(*pkg, name)
        if ds and len(ds) == 1:
            scope[local] = (*pkg, *ds[0])

    # ---- Python ----

    def _python(self, root, scope: dict, add) -> None:
        for n in walk(root):
            if n.type == "import_from_statement":
                module = txt(n.child_by_field_name("module_name"))
                for c in n.children_by_field_name("name"):
                    real = c.child_by_field_name("name") or c
                    self._import(scope, add, c, module, txt(real), txt(c.child_by_field_name("alias") or real), True)
            elif n.type == "assignment":
                left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
                if left is not None and left.type == "identifier":
                    made = scope.get(txt(right.child_by_field_name("function"))) if right is not None and right.type == "call" else None
                    self._bind(scope, txt(left), made)
            elif n.type == "call":
                fn, args = n.child_by_field_name("function"), n.child_by_field_name("arguments")
                if fn is None or args is None or args.type != "argument_list":
                    continue
                target = self._target(scope, txt(fn), "__init__", add, fn)
                if not target:
                    continue
                repo, path, name, params, line = target
                add.repo = repo
                given = args.named_children
                partial = "..." in txt(args) or any(a.type in ("dictionary_splat", "list_splat", "ERROR", "ellipsis") for a in given)
                kws = {txt(a.child_by_field_name("name")): a for a in given if a.type == "keyword_argument"}
                if any(p.kind == "options" for p in params):
                    continue
                names = {p.name for p in params if p.kind != "rest"}
                for k, a in kws.items():
                    if k not in names:
                        add(a, k, f"`{name}` takes no argument called `{k}`. It takes: {', '.join(sorted(names)) or 'none'}.", path, line)
                if not partial and not any(p.kind == "rest" for p in params):
                    placed = [a for a in given if a.type not in ("keyword_argument", "comment")]
                    need = [p.name for i, p in enumerate(params) if p.required and p.name not in kws and (p.kind == "keyword" or i >= len(placed))]
                    if need and (given or name[:1].islower()):
                        add(n, txt(fn).split(".")[-1], f"`{name}` also needs {', '.join(f'`{x}`' for x in need)}, which this example leaves out.", path, line, gone=False)

    def _bind(self, scope: dict, var: str, made) -> None:
        scope.pop(var, None)
        if made and isinstance(made[3], Type):
            scope[var] = ("instance", *made)

    def _target(self, scope: dict, called: str, ctor: str, add, node):
        """(repo, path, shown name, params, line) of what a call runs, when there's only one thing it can be."""
        head, _, rest = called.partition(".")
        hit = scope.get(head)
        if not hit:
            return None
        if hit[0] != "instance":
            repo, folder, path, d = hit
            if rest:
                return None
            if isinstance(d, Func):
                return None if d.decorated else (repo, path, d.name, d.params, d.line)
            if ctor in d.methods:
                return repo, path, d.name, d.methods[ctor].params, d.methods[ctor].line
            whole = self._whole(repo, folder, d)
            if not whole:
                return None
            if ctor in whole.methods:
                return repo, path, d.name, whole.methods[ctor].params, d.line
            if whole.model and ctor == "__init__" and "__new__" not in whole.methods:
                return repo, path, d.name, [Param(k, False, kind="keyword") for k in whole.fields], d.line
            return None
        _, repo, folder, path, d = hit
        if not rest or "." in rest:
            return None
        whole = self._whole(repo, folder, d)
        if not whole:
            return None
        m = whole.methods.get(rest)
        if m:
            return None if m.decorated else (repo, path, f"{d.name}.{rest}", m.params, m.line)
        if rest not in whole.fields and not whole.model and not rest.startswith("_") and self.index.complete and not self._assigned(repo, path, d.name, rest):
            add.repo = repo
            near = [x for x in whole.methods if not x.startswith(("_", "constructor"))][:12]
            add(node, rest, f"`{d.name}` has no method called `{rest}`. It has: {', '.join(near) or 'none'}.", path, d.line)
        return None

    def _assigned(self, repo: str, path: str, cls: str, name: str) -> bool:
        """Added to the class some other way: a mixin, declaration merging, setattr, Object.assign."""
        if self.index.missing(name):
            return False  # written nowhere at all
        s = self.index.snaps[repo]
        files = self._files(repo, name)
        return (len(s.defined.get(cls, [])) != 1 or files is None
                or bool(re.search(r"setattr\(|Object\.(assign|definePropert)|\.prototype\b|\bProxy\(", s.read(path) or ""))
                or any(re.search(rf"\b{re.escape(cls)}\.(prototype|{re.escape(name)})\b", s.read(f) or "") for f in files))

    # ---- JavaScript, TypeScript ----

    def _js(self, root, scope: dict, add) -> None:
        for n in walk(root):
            if n.type == "import_statement":
                module = txt(n.child_by_field_name("source")).strip("\"'`")
                for c in walk(n):
                    if c.type == "import_specifier":
                        real = c.child_by_field_name("name")
                        self._import(scope, add, c, module, txt(real), txt(c.child_by_field_name("alias") or real), False)
            elif n.type == "variable_declarator":
                v = n.child_by_field_name("value")
                while v is not None and v.type in ("await_expression", "parenthesized_expression") and v.named_children:
                    v = v.named_children[0]
                name = n.child_by_field_name("name")
                if name is not None and name.type == "identifier":
                    self._bind(scope, txt(name), scope.get(txt(v.child_by_field_name("constructor"))) if v is not None and v.type == "new_expression" else None)
            elif n.type in ("call_expression", "new_expression"):
                fn, args = n.child_by_field_name("function") or n.child_by_field_name("constructor"), n.child_by_field_name("arguments")
                if fn is None or args is None or args.type != "arguments":
                    continue
                target = self._target(scope, txt(fn), "constructor", add, fn)
                if not target:
                    continue
                repo, path, name, params, line = target
                add.repo = repo
                for p, a in zip(params, [x for x in args.named_children if x.type != "comment"]):
                    if a.type != "object" or p.kind == "rest":
                        continue
                    allowed = self._options(repo, p)
                    if not allowed:
                        continue
                    where, names = allowed
                    for pr in a.named_children:
                        k = txt(pr.child_by_field_name("key") if pr.type == "pair" else pr if pr.type == "shorthand_property_identifier" else pr.child_by_field_name("name") if pr.type == "method_definition" else None).strip("\"'")
                        if k and re.fullmatch(r"[\w$]+", k) and k not in names:
                            add(pr, k, f"`{name}` takes no option called `{k}`. It takes: {', '.join(sorted(names)[:30])}.", where[0] or path, where[1] if where[0] else line)

    def _options(self, repo: str, p: Param) -> tuple[tuple[str, int], set[str]] | None:
        """The option names a parameter's type allows, when its type is plain and in sight."""
        t = re.sub(r"\s*\|\s*undefined$", "", p.type)
        if re.fullmatch(r"\w+", t):
            ds = self._defs(repo, "", t)
            if ds and len(ds) == 1 and isinstance(ds[0][1], Type):
                whole = self._whole(repo, "", ds[0][1])
                if whole and (whole.fields or whole.methods):
                    return (ds[0][0], ds[0][1].line), set(whole.fields) | set(whole.methods)
            return None
        if not t and p.keys and "*" not in p.keys:
            return ("", 0), set(p.keys)
        return None

    # ---------- OpenAPI ----------

    def specs(self) -> list[dict]:
        """[{path, repo, ops: {(method, path pattern)}, shown: [...], bases: [...]}] of every OpenAPI file in the repos."""
        if self._specs is None:
            self._specs = []
            for repo, s in self.index.snaps.items():
                for p in s.files:
                    if not re.search(r"(openapi|swagger)[^/]*\.(json|ya?ml)$", p, re.I) or TEST_PATH.search(p):
                        continue
                    t = s.read(p) or ""
                    try:
                        d = json.loads(t) if p.endswith("json") else yaml.load(t, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
                    except (ValueError, yaml.YAMLError):
                        continue
                    if not isinstance(d, dict) or not isinstance(d.get("paths"), dict) or not d["paths"] or not (d.get("openapi") or d.get("swagger")):
                        continue
                    ops = {}
                    for route, item in d["paths"].items():
                        if isinstance(item, dict):
                            if "$ref" in item:
                                ops = {}
                                break  # split over files we don't follow: can't say what's missing
                            ops[str(route)] = {m.upper() for m in item if m in METHODS}
                    bases = [re.sub(r"^https?://[^/]+", "", str((x or {}).get("url", ""))).rstrip("/") for x in d.get("servers") or [] if isinstance(x, dict)]
                    hosts = {h for x in d.get("servers") or [] if isinstance(x, dict) for h in re.findall(r"^https?://([^/]+)", str(x.get("url", "")))}
                    if ops:
                        self._specs.append({"repo": repo, "file": p, "ops": ops, "bases": [b for b in {*bases, str(d.get("basePath") or "").rstrip("/")} if b], "hosts": hosts})
        return self._specs

    @staticmethod
    def _shape(path: str) -> tuple[str, ...]:
        path = path.split("?")[0].split("#")[0].rstrip("/")
        return tuple("*" if re.search(r"[{}<>$:*]|^\d+$|^[a-z]+_\w*\d\w*$|^[0-9a-f-]{16,}$|^(YOUR|your|my)[_-]|^[A-Z_]{4,}$", p) else p for p in path.strip("/").split("/"))

    def _find_op(self, spec: dict, path: str) -> set[str] | None:
        """Methods the spec gives this path, or None when it has no such path."""
        tries = [self._shape(path)] + [self._shape(path[len(b):]) for b in spec["bases"] if path.startswith(b + "/")]
        found = None
        for route, methods in spec["ops"].items():
            shape = self._shape(route)
            for t in tries:
                if len(t) == len(shape) and all(a == b or a == "*" or b == "*" for a, b in zip(t, shape)):
                    found = (found or set()) | methods
        return found

    def api(self, text: str) -> list[Finding]:
        specs = self.specs()
        if not specs:
            return []
        uses: list[tuple[int, str, str, str]] = []  # line, method, path, host
        lines = text.splitlines()
        for i, ln in enumerate(lines):
            for m in re.finditer(r"(?<![A-Za-z])(GET|POST|PUT|PATCH|DELETE)\s+`?(https?://([^/\s`\"']+))?(/[\w{}<>:$.*/-]+)", ln):
                uses.append((i, m[1], m[4].rstrip(".:"), m[3] or ""))
            m = re.search(r"\bcurl\b", ln)
            if m:
                cmd, j = ln, i
                while cmd.rstrip().endswith("\\") and j + 1 < len(lines):
                    j += 1
                    cmd += "\n" + lines[j]
                url = re.search(r"https?://([^/\s\"']+)(/[^\s\"'?\\]+)", cmd)
                verb = re.search(r"(?:-X|--request)[ =]*([A-Z]+)", cmd)
                if url:
                    row = i + cmd[:url.start()].count("\n")
                    uses.append((row, verb[1] if verb else "POST" if re.search(r"\s(-d|--data\S*|--json|-F)\b", cmd) else "GET", url[2], url[1]))
        hosts = set().union(*(s["hosts"] for s in specs))
        found = [(u, next(((s, m) for s in specs if (m := self._find_op(s, u[2])) is not None), None)) for u in uses]
        right = sum(1 for _, f in found if f)
        out = []
        for (i, verb, path, host), f in found:
            ours = host in hosts if host and hosts else right >= 1 and right >= len(found) * 0.5
            if not ours or len(self._shape(path)) < 1 or GONE_NEAR.search(" ".join(lines[max(0, i - 1):i + 2])):
                continue
            if f is None:
                if self._routed(path):
                    continue
                out.append(Finding(i, lines[i], path, f"The API has no path `{path}`: it isn't in {specs[0]['file']} or any route in the code.", kind="statement"))
            elif verb not in f[1] and f[1]:
                out.append(Finding(i, lines[i], verb, f"`{path}` doesn't accept {verb}. {f[0]['file']} lists {', '.join(sorted(f[1]))}.", kind="statement", gone=False))
        return out

    def _routed(self, path: str) -> bool:
        """The spec may be behind the code: any route string in the code with the path's last fixed part counts."""
        part = next((p for p in reversed(self._shape(path)) if p != "*"), "")
        return not part or self.index.has(part)

    # ---------- Commands ----------

    def commands(self, text: str) -> list[Finding]:
        self.packages()
        tools = {c for c in self._commands or set() if len(c) >= 2}
        if not tools or not self.index.complete:
            return []
        out = []
        lines = text.splitlines()
        call = re.compile(r"(?:^|[`$>|&;(]\s*|\b(?:npx|pnpm|yarn|bunx|uvx|sudo|exec)\s+)(" + "|".join(map(re.escape, sorted(tools, key=len, reverse=True))) + r")(?=\s)([^`|;&#\n]*)")
        open_fence = ""
        going = False
        for i, ln in enumerate(lines):
            f = re.match(r"^\s*(```|~~~)\s*([\w+-]*)", ln)
            if f:
                open_fence = "" if open_fence else (f[2].lower() or "plain")
                going = False
                continue
            spans = [ln] if open_fence and (open_fence == "plain" or open_fence in SHELL) else re.findall(r"`[^`]+`", ln) if not open_fence else []
            rests = [ln] if going else []
            going = False
            for sp in spans:
                for m in call.finditer(sp):
                    rests.append(m[2])
                    going = bool(open_fence) and sp.rstrip().endswith("\\")
            for r in rests:
                r = r.split(" -- ")[0]  # what follows belongs to another program
                if rests is not None and ln.rstrip().endswith("\\") and open_fence:
                    going = True
                for flag in re.findall(r"(?<!\S)--([a-z][a-z0-9-]+)", r):
                    if not FAKE.search(flag) and not self._flag(flag) and not GONE_NEAR.search(" ".join(lines[max(0, i - 1):i + 2])):
                        out.append(Finding(i, ln, f"--{flag}", f"No command takes `--{flag}`: it appears nowhere in the code.", kind="statement"))
        return out

    def _flag(self, flag: str) -> bool:
        tries = {flag, flag.removeprefix("no-"), f"no-{flag}"}
        return any(self.index.has(t) or not self.index.missing(t) or ("-" not in t and self.index.has(t)) for t in tries)


GONE_NEAR = re.compile(r"(?i)\b(removed|removal|no longer|deprecated|renamed|replaced|used to|doesn't exist|does not exist|not supported|unsupported|planned|coming soon)\b")
