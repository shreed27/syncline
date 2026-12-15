"""What a source file declares, read from its syntax tree: functions and their parameters, classes, option types, exported
names, and the names that are given a value. Python, TypeScript, JavaScript and Go; other languages fall back to text."""
import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field

import tree_sitter_go
import tree_sitter_javascript
import tree_sitter_python
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

LANGS = {
    "python": Language(tree_sitter_python.language()),
    "javascript": Language(tree_sitter_javascript.language()),
    "typescript": Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
    "go": Language(tree_sitter_go.language()),
}
EXT = {"py": "python", "pyi": "python", "js": "javascript", "mjs": "javascript", "cjs": "javascript", "jsx": "javascript",
       "ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "tsx", "go": "go"}
FENCE_LANG = {"py": "python", "python": "python", "python3": "python", "js": "javascript", "javascript": "javascript", "jsx": "javascript",
              "ts": "tsx", "typescript": "tsx", "tsx": "tsx", "go": "go", "golang": "go"}
MAX_PARSE = 1_500_000


@dataclass
class Param:
    name: str
    required: bool
    default: str | None = None
    kind: str = "any"  # any | keyword | rest (*args, ...rest) | options (**kwargs)
    keys: tuple[str, ...] = ()  # a destructured options parameter's own names
    type: str = ""


@dataclass
class Func:
    name: str
    line: int
    params: list[Param]
    owner: str = ""
    decorated: bool = False


@dataclass
class Type:
    """A class, interface or object type."""
    name: str
    line: int
    bases: list[str]
    fields: dict[str, bool] = field(default_factory=dict)  # name: required
    methods: dict[str, Func] = field(default_factory=dict)
    open: bool = False  # takes names we can't see: index signature, __getattr__, a union, a mapped type
    model: bool = False  # fields are the constructor's arguments (dataclass, pydantic)


@dataclass
class File:
    funcs: dict[str, list[Func]] = field(default_factory=dict)
    types: dict[str, list[Type]] = field(default_factory=dict)
    exports: set[str] = field(default_factory=set)
    reexports: bool = False  # export * from …
    values: dict[str, list[tuple[int, str]]] = field(default_factory=dict)  # name: [(line, literal or constant it's set to)]


def parse(text: str, lang: str) -> Node:
    return Parser(LANGS[lang]).parse(text.encode()).root_node


def txt(n: Node | None) -> str:
    return n.text.decode(errors="replace") if n is not None else ""


def walk(n: Node):
    stack = [n]
    while stack:
        x = stack.pop()
        yield x
        stack.extend(reversed(x.children))


PLAIN_BASES = {"object", "ABC", "Protocol", "Generic", "BaseModel"}  # add no names of the product's own
LITERAL = {"integer", "float", "number", "string", "true", "false", "none", "null", "unary_expression", "unary_operator", "template_string",
           "int_literal", "float_literal", "interpreted_string_literal", "raw_string_literal"}


def _value(n: Node | None) -> str | None:
    """A literal, simple arithmetic on literals (30 * 60 * 1000), or a CONSTANT. None for anything computed."""
    if n is None:
        return None
    while n.type in ("parenthesized_expression", "as_expression", "satisfies_expression", "expression_list") and n.named_children:
        n = n.named_children[0]
    t = txt(n)
    if len(t) > 200:
        return None
    if n.type in LITERAL:
        return t
    if n.type in ("binary_expression", "binary_operator") and re.fullmatch(r"[\d\s_.*+()/-]+", t):
        return t
    if n.type in ("identifier", "attribute", "member_expression", "selector_expression") and re.fullmatch(r"(?:\w+\.)*[A-Z][A-Z0-9_]+", t):
        return t
    if n.type in ("array", "list", "set", "tuple") and all(c.type in LITERAL for c in n.named_children):
        return t
    return None


class _Reader:
    def __init__(self, lang: str):
        self.lang, self.f = lang, File()

    def set(self, name: str, n: Node | None, at: Node) -> None:
        v = _value(n)
        if v is not None and name:
            self.f.values.setdefault(name.strip("\"'`"), []).append((at.start_point[0], v))

    # ---- Python ----
    def py_params(self, n: Node | None) -> list[Param]:
        out, kw = [], False
        for c in n.named_children if n else []:
            t = c.type
            if t in ("list_splat_pattern",) or (t == "typed_parameter" and c.named_children[0].type == "list_splat_pattern"):
                out.append(Param(txt(c).lstrip("*").split(":")[0], False, kind="rest"))
                kw = True
            elif t == "keyword_separator":
                kw = True
            elif t == "dictionary_splat_pattern" or (t == "typed_parameter" and c.named_children[0].type == "dictionary_splat_pattern"):
                out.append(Param(txt(c).lstrip("*").split(":")[0], False, kind="options"))
            elif t == "identifier":
                out.append(Param(txt(c), True, kind="keyword" if kw else "any"))
            elif t == "typed_parameter":
                out.append(Param(txt(c.named_children[0]), True, kind="keyword" if kw else "any"))
            elif t in ("default_parameter", "typed_default_parameter"):
                name, v = txt(c.child_by_field_name("name")), c.child_by_field_name("value")
                out.append(Param(name, False, txt(v), "keyword" if kw else "any"))
                self.set(name, v, c)
                if v is not None and v.type == "call" and (args := v.child_by_field_name("arguments")) and args.named_children:
                    self.set(name, args.named_children[0], c)  # Query(20, le=100)
        return out

    def py_func(self, n: Node, owner: str = "", decorated: bool = False) -> Func:
        f = Func(txt(n.child_by_field_name("name")), n.start_point[0], self.py_params(n.child_by_field_name("parameters")), owner, decorated)
        if owner:
            f.params = f.params[1:] if f.params and f.params[0].name in ("self", "cls") else f.params
        return f

    def python(self, root: Node) -> None:
        for n in walk(root):
            if n.type == "assignment":
                left, right = n.child_by_field_name("left"), n.child_by_field_name("right")
                if left is not None and n.parent is not None and n.parent.parent is not None and n.parent.parent.type in ("module", "block"):
                    self.f.exports |= {txt(x) for x in ([left] if left.type == "identifier" else left.named_children) if x.type == "identifier"}
                if left is not None and left.type in ("identifier", "attribute"):
                    self.set(txt(left).split(".")[-1], right, n)
                    if right is not None and right.type == "call" and (args := right.child_by_field_name("arguments")):
                        for a in args.named_children:  # Field(default=…)
                            if a.type == "keyword_argument" and txt(a.child_by_field_name("name")) == "default":
                                self.set(txt(left).split(".")[-1], a.child_by_field_name("value"), n)
            elif n.type in ("import_from_statement", "import_statement"):  # a package hands on what it imports
                for c in n.children_by_field_name("name"):
                    self.f.exports.add(txt(c.child_by_field_name("alias") or c).split(".")[-1])
            elif n.type == "pair":
                k = n.child_by_field_name("key")
                if k is not None and k.type == "string":
                    self.set(txt(k), n.child_by_field_name("value"), n)
            elif n.type == "keyword_argument":
                self.set(txt(n.child_by_field_name("name")), n.child_by_field_name("value"), n)
            elif n.type == "function_definition":
                up = n.parent.parent if n.parent is not None and n.parent.type == "decorated_definition" else n.parent
                if up is not None and up.type in ("module", "if_statement", "try_statement") or (up is not None and up.type == "block" and up.parent.type != "class_definition"):
                    f = self.py_func(n, decorated=n.parent.type == "decorated_definition")
                    self.f.funcs.setdefault(f.name, []).append(f)
            elif n.type == "class_definition":
                bases = [txt(b) for b in (n.child_by_field_name("superclasses").named_children if n.child_by_field_name("superclasses") else [])]
                decorated = n.parent is not None and n.parent.type == "decorated_definition"
                deco = txt(n.parent)[:400].split("class ")[0] if decorated else ""
                bases = [re.split(r"[\[(]", b)[0] for b in bases if not b.startswith("metaclass")]
                c = Type(txt(n.child_by_field_name("name")), n.start_point[0], [b for b in bases if b.split(".")[-1] not in PLAIN_BASES],
                         model="dataclass" in deco or any(b.endswith("BaseModel") for b in bases))
                for m in n.child_by_field_name("body").named_children:
                    d = m.child_by_field_name("definition") if m.type == "decorated_definition" else m
                    if d is not None and d.type == "function_definition":
                        f = self.py_func(d, c.name, m.type == "decorated_definition")
                        c.methods[f.name] = f
                        for s in walk(d):  # self.refunds = Refunds(…)
                            if s.type == "assignment" and txt(s.child_by_field_name("left")).startswith("self."):
                                c.fields.setdefault(txt(s.child_by_field_name("left"))[5:].split(".")[0], False)
                    elif m.type == "expression_statement" and m.named_children and m.named_children[0].type == "assignment":
                        a = m.named_children[0]
                        c.fields[txt(a.child_by_field_name("left"))] = a.child_by_field_name("right") is None
                c.open = "__getattr__" in c.methods or "__getattribute__" in c.methods or (c.model and bool(re.search(r"alias\w*\s*=|\bextra\b[\"']?\s*[=:]", txt(n))))
                self.f.types.setdefault(c.name, []).append(c)
        self.f.exports |= set(self.f.funcs) | set(self.f.types) | set(self.f.values)

    # ---- JavaScript, TypeScript ----
    def js_params(self, n: Node | None) -> list[Param]:
        out = []
        if n is not None and n.type == "identifier":  # x => …
            return [Param(txt(n), True)]
        for c in n.named_children if n else []:
            pat = c.child_by_field_name("pattern") or c.child_by_field_name("left") or c
            v = c.child_by_field_name("value") or c.child_by_field_name("right")
            typ = txt(c.child_by_field_name("type")).lstrip(": ").strip()
            required = c.type != "optional_parameter" and v is None
            if pat.type == "object_pattern":
                keys = []
                for p in pat.named_children:
                    name = p.child_by_field_name("left") or p.child_by_field_name("key") or p
                    if p.type == "rest_pattern":
                        keys.append("*")
                        continue
                    keys.append(txt(name))
                    if p.type == "object_assignment_pattern":
                        self.set(txt(name), p.child_by_field_name("right"), p)
                out.append(Param("", required, keys=tuple(keys), type=typ))
            elif pat.type == "rest_pattern":
                out.append(Param(txt(pat).lstrip("."), False, kind="rest"))
            elif txt(pat) != "this" and c.type != "comment":
                out.append(Param(txt(pat).split(" ")[-1], required, txt(v) or None, type=typ))
                self.set(txt(pat), v, c)
        return out

    def js_members(self, t: Type, body: Node | None) -> None:
        for m in body.named_children if body else []:
            name = txt(m.child_by_field_name("name")).strip("\"'")
            if m.type in ("property_signature",):
                t.fields[name] = not any(c.type == "?" for c in m.children)
            elif m.type in ("public_field_definition", "field_definition"):
                name = name or txt(m.child_by_field_name("property"))
                t.fields[name] = False
                self.set(name, m.child_by_field_name("value"), m)
            elif m.type in ("method_signature", "method_definition", "abstract_method_signature"):
                f = Func(name, m.start_point[0], self.js_params(m.child_by_field_name("parameters")), t.name)
                if name in t.methods:
                    f.params = [Param("", False, kind="rest")]  # overloads: any arguments
                t.methods[name] = f
                if name == "constructor":
                    for p in (m.child_by_field_name("parameters").named_children if m.child_by_field_name("parameters") else []):
                        if any(c.type in ("accessibility_modifier", "readonly") for c in p.children):
                            t.fields[txt(p.child_by_field_name("pattern"))] = False
            elif m.type in ("index_signature", "call_signature", "construct_signature"):
                t.open = True

    def js(self, root: Node) -> None:
        for n in walk(root):
            t = n.type
            if t in ("function_declaration", "generator_function_declaration", "function_signature"):
                f = Func(txt(n.child_by_field_name("name")), n.start_point[0], self.js_params(n.child_by_field_name("parameters")))
                self.f.funcs.setdefault(f.name, []).append(f)
            elif t == "variable_declarator":
                name, v = txt(n.child_by_field_name("name")), n.child_by_field_name("value")
                self.set(name, v, n)
                if v is not None and v.type in ("arrow_function", "function_expression", "function"):
                    f = Func(name, n.start_point[0], self.js_params(v.child_by_field_name("parameters") or v.child_by_field_name("parameter")))
                    self.f.funcs.setdefault(name, []).append(f)
            elif t == "pair":
                k, v = txt(n.child_by_field_name("key")), n.child_by_field_name("value")
                self.set(k, v, n)
                self._defaulted(k, v, n)
            elif t == "object_assignment_pattern":
                self.set(txt(n.child_by_field_name("left")), n.child_by_field_name("right"), n)
            elif t == "assignment_expression":
                left = txt(n.child_by_field_name("left"))
                if re.fullmatch(r"[\w.$]+", left):
                    self.set(left.split(".")[-1], n.child_by_field_name("right"), n)
            elif t == "binary_expression" and txt(n.child_by_field_name("operator")) in ("??", "||"):
                left = re.search(r"(\w+)$", txt(n.child_by_field_name("left")))
                if left:
                    self.set(left[1], n.child_by_field_name("right"), n)
            elif t in ("class_declaration", "abstract_class_declaration", "interface_declaration"):
                heritage = [txt(h) for c in n.children if c.type in ("class_heritage", "extends_type_clause", "extends_clause") for h in
                            (c.named_children if c.type != "class_heritage" else [g for e in c.named_children for g in (e.named_children if e.type == "extends_clause" else [] if e.type == "implements_clause" else [e])])]
                c = Type(txt(n.child_by_field_name("name")), n.start_point[0], [re.split(r"[<(]", h)[0] for h in heritage if not h.startswith("<")])
                c.open = any(re.match(r"(Omit|Pick|Partial|Record|Required)<", h) for h in heritage)
                self.js_members(c, n.child_by_field_name("body"))
                self.f.types.setdefault(c.name, []).append(c)
            elif t == "type_alias_declaration":
                v = n.child_by_field_name("value")
                c = Type(txt(n.child_by_field_name("name")), n.start_point[0], [])
                sides = [v]
                while any(x is not None and x.type == "intersection_type" for x in sides):  # A & B & {…}
                    sides = [y for x in sides for y in (x.named_children if x.type == "intersection_type" else [x])]
                for x in sides:
                    if x is not None and x.type == "object_type":
                        self.js_members(c, x)
                    elif x is not None and x.type == "type_identifier" and len(sides) > 1:
                        c.bases.append(txt(x))
                    else:
                        c.open = True
                self.f.types.setdefault(c.name, []).append(c)
            elif t == "export_statement":
                if any(c.type == "*" for c in n.children):
                    self.f.reexports = True
                d = n.child_by_field_name("declaration")
                if d is not None:
                    if d.child_by_field_name("name") is not None:
                        self.f.exports.add(txt(d.child_by_field_name("name")))
                    for v in d.named_children:
                        if v.type == "variable_declarator":
                            p = v.child_by_field_name("name")
                            self.f.exports |= {txt(x) for x in walk(p) if x.type in ("identifier", "shorthand_property_identifier_pattern")}
                for c in n.named_children:
                    if c.type == "namespace_export":
                        self.f.exports |= {txt(x) for x in c.named_children}
                    if c.type == "export_clause":
                        for s in c.named_children:
                            self.f.exports.add(txt(s.child_by_field_name("alias") or s.child_by_field_name("name")))

    def _defaulted(self, key: str, v: Node | None, at: Node) -> None:
        """z.number().default(5)"""
        while v is not None and v.type == "call_expression":
            fn = v.child_by_field_name("function")
            if fn is None or fn.type != "member_expression":
                return
            if txt(fn.child_by_field_name("property")) in ("default", "prefault") and (args := v.child_by_field_name("arguments")) and args.named_children:
                return self.set(key, args.named_children[0], at)
            v = fn.child_by_field_name("object")

    # ---- Go ----
    def go(self, root: Node) -> None:
        for n in walk(root):
            if n.type in ("const_spec", "var_spec"):
                names = [txt(c) for c in n.children_by_field_name("name")]
                v = n.child_by_field_name("value")
                if len(names) == 1:
                    self.set(names[0], v, n)
            elif n.type in ("short_var_declaration", "assignment_statement"):
                self.set(txt(n.child_by_field_name("left")).split(".")[-1], n.child_by_field_name("right"), n)
            elif n.type == "keyed_element" and len(n.named_children) == 2:
                self.set(txt(n.named_children[0]), (n.named_children[1].named_children or [n.named_children[1]])[0], n)
            elif n.type in ("function_declaration", "method_declaration"):
                name = txt(n.child_by_field_name("name"))
                self.f.funcs.setdefault(name, []).append(Func(name, n.start_point[0], []))
            elif n.type == "type_spec":
                name = txt(n.child_by_field_name("name"))
                self.f.types.setdefault(name, []).append(Type(name, n.start_point[0], [], open=True))
        self.f.exports = {x for x in {*self.f.funcs, *self.f.types, *self.f.values} if x[:1].isupper()}


def read(text: str, lang: str) -> File:
    r = _Reader(lang)
    root = parse(text, lang)
    getattr(r, "js" if lang in ("javascript", "typescript", "tsx") else lang)(root)
    return r.f


class Symbols:
    """The files of one repo, parsed when first asked for."""
    KEEP = 3000

    def __init__(self, reader):
        self._read, self._files, self._lock = reader, OrderedDict(), threading.Lock()

    def file(self, path: str) -> File | None:
        lang = EXT.get(path.rsplit(".", 1)[-1].lower())
        if not lang:
            return None
        with self._lock:
            if path in self._files:
                self._files.move_to_end(path)
                return self._files[path]
        t = self._read(path) or ""
        try:
            f = read(t, lang) if t and len(t) <= MAX_PARSE else None
        except Exception:
            f = None  # an odd file is treated like a language we don't parse
        with self._lock:
            self._files[path] = f
            while len(self._files) > self.KEEP:
                self._files.popitem(last=False)
        return f
