"""102 more labelled cases: 17 kinds of change in 6 languages, each with its own small docs site.

These are written from templates, so they show which kinds of change and which languages work; they aren't a sample of
real-world docs. The 16 hand-written cases (cases.py) stay separate in the history. Every docs site has look-alikes: the
same number or a similar name on a line about something else, which must not be flagged.
"""
from dataclasses import dataclass


@dataclass
class Lang:
    id: str
    ext: str
    comment: str
    const: str  # {n} name, {v} value
    func: str  # {f} name, {p} parameter
    call: str  # how the docs call it
    env: str
    runtime: tuple[str, str, str, str]  # file, line with {v}, old, new
    snake: bool


LANGS = [
    Lang("python", "py", "#", "{n} = {v}", "def {f}(self, {p}=None):", "client.{f}({p}=value)", 'os.environ["{e}"]', ("pyproject.toml", 'requires-python = ">={v}"', "3.9", "3.11"), True),
    Lang("typescript", "ts", "//", "export const {n} = {v};", "  async {f}(options: {{ {p}?: string }}) {{", "client.{f}({{ {p}: value }})", "process.env.{e}", ("package.json", '  "engines": {{ "node": ">={v}" }}', "18", "22"), False),
    Lang("go", "go", "//", "const {n} = {v}", "func (c *Client) {f}({p} string) error {{", "client.{f}(value)", 'os.Getenv("{e}")', ("go.mod", "go {v}", "1.21", "1.24"), False),
    Lang("java", "java", "//", "    public static final int {n} = {v};", "    public Result {f}(String {p}) {{", "client.{f}(value)", 'System.getenv("{e}")', ("build.gradle", "    languageVersion = JavaLanguageVersion.of({v})", "11", "17"), False),
    Lang("ruby", "rb", "#", "    {n} = {v}", "    def {f}({p}: nil)", "client.{f}({p}: value)", 'ENV["{e}"]', ("acme.gemspec", '  s.required_ruby_version = ">= {v}"', "2.7", "3.2"), True),
    Lang("rust", "rs", "//", "pub const {n}: u32 = {v};", "    pub fn {f}(&self, {p}: &str) -> Result<()> {{", "client.{f}(value)", 'std::env::var("{e}")', ("Cargo.toml", 'rust-version = "{v}"', "1.70", "1.82"), True),
]

# Each language gets its own names and numbers, so no answer carries over from one case to the next.
WORDS = [
    dict(noun="invoice", page="invoices", old="archive_invoice", new="void_invoice", p_old="reason_code", p_new="void_reason", a=45, b=15, lim=250, lim2=100, port=45),
    dict(noun="shipment", page="shipments", old="track_parcel", new="track_shipment", p_old="carrier_id", p_new="carrier_code", a=12, b=25, lim=500, lim2=200, port=12),
    dict(noun="webhook", page="webhooks", old="resend_event", new="redeliver_event", p_old="target_url", p_new="endpoint_url", a=8, b=20, lim=64, lim2=32, port=8),
    dict(noun="customer", page="customers", old="merge_accounts", new="combine_accounts", p_old="source_ref", p_new="origin_ref", a=90, b=60, lim=1000, lim2=400, port=90),
    dict(noun="report", page="reports", old="export_ledger", new="download_ledger", p_old="file_kind", p_new="file_format", a=35, b=70, lim=150, lim2=75, port=35),
    dict(noun="session", page="sessions", old="renew_lease", new="extend_lease", p_old="lease_token", p_new="lease_key", a=18, b=6, lim=300, lim2=120, port=18),
]


def _camel(s: str) -> str:
    a, *b = s.split("_")
    return a + "".join(x.title() for x in b)


def _diff(path: str, old: list[str], new: list[str], before: str = "", after: str = "") -> str:
    ctx = lambda s: [f" {s}"] if s else []  # noqa: E731
    body = [*ctx(before), *[f"-{x}" for x in old], *[f"+{x}" for x in new], *ctx(after)]
    n, m = len(old) + bool(before) + bool(after), len(new) + bool(before) + bool(after)
    return f"--- {path} (modified)\n@@ -4,{n} +4,{m} @@\n" + "\n".join(body) + "\n"


def _cases(g: Lang, w: dict) -> list[dict]:
    name = (lambda s: s) if g.snake else _camel
    fn = lambda s: name(s)[0].upper() + name(s)[1:] if g.id == "go" else name(s)  # noqa: E731
    N, page, guide = w["noun"].upper(), f"docs/{w['page']}.md", "docs/guide.md"
    src = f"src/{w['page']}.{g.ext}"
    old, new, p_old, p_new = fn(w["old"]), fn(w["new"]), name(w["p_old"]), name(w["p_new"])
    env_old, env_new = f"ACME_{N}_TOKEN", f"ACME_{N}_SECRET"
    rt_file, rt_line, rt_old, rt_new = g.runtime
    flag_old, flag_new = f"--{w['noun']}-only", f"--only-{w['noun']}"
    docs = {
        page: f"""# {w['noun'].title()}s

The {w['noun']} timeout is {w['a']} seconds by default.

One request returns up to {w['lim']} {w['noun']}s.

Call `{g.call.format(f=old, p=p_old)}` to act on one {w['noun']}. `{p_old}` is optional.

List them with `GET /v1/{w['page']}/all`.

A {w['noun']} is `open`, `on_hold` or `closed`.
""",
        guide: f"""# Guide

Requires {g.id.title()} {rt_old} or later.

The client reads `{env_old}` from the environment.

Run `acme sync {flag_old}` to sync a single kind.

Most teams finish setup in {w['port']} minutes, and the sandbox holds {w['lim']} test records.
""",
        "docs/other.md": f"""# Uploads

The upload timeout is {w['a'] + 100} seconds. `upload_file` takes a path.
""",
    }
    const = lambda n, v: g.const.format(n=n, v=v)  # noqa: E731
    func = lambda f, p: g.func.format(f=f, p=p)  # noqa: E731
    timeout, limit = f"DEFAULT_{N}_TIMEOUT_SECONDS", f"MAX_{N}S_PER_PAGE"
    c = g.comment
    breaks = [
        ("default", src, [const(timeout, w["a"])], [const(timeout, w["b"])], page, f"{w['a']} seconds", [str(w["b"])], f"Change the default {w['noun']} timeout"),
        ("limit", src, [const(limit, w["lim"])], [const(limit, w["lim2"])], page, f"up to {w['lim']}", [str(w["lim2"])], f"Lower the {w['noun']} page size"),
        ("function-renamed", src, [func(old, p_old)], [func(new, p_old)], page, old, [new], f"Rename {old} to {new}"),
        ("parameter-renamed", src, [func(old, p_old)], [func(old, p_new)], page, p_old, [p_new], f"Rename {p_old} to {p_new}"),
        ("endpoint-moved", f"src/routes.{g.ext}", [f'{c} list {w["noun"]}s', f'route("GET", "/v1/{w["page"]}/all")'], [f'{c} list {w["noun"]}s', f'route("GET", "/v1/{w["page"]}")'],
         page, f"/v1/{w['page']}/all", [f"/v1/{w['page']}"], f"Move the {w['noun']} list"),
        ("enum-renamed", src, [f'STATES = ["open", "on_hold", "closed"]'], [f'STATES = ["open", "paused", "closed"]'], page, "on_hold", ["paused"], "Rename the on_hold state to paused"),
        ("env-renamed", f"src/config.{g.ext}", [f"token = {g.env.format(e=env_old)}"], [f"token = {g.env.format(e=env_new)}"], guide, env_old, [env_new], f"Read {env_new}"),
        ("flag-renamed", f"src/cli.{g.ext}", [f'option("{flag_old}", "Sync only {w["noun"]}s")'], [f'option("{flag_new}", "Sync only {w["noun"]}s")'], guide, flag_old, [flag_new], f"Rename {flag_old}"),
        ("runtime-raised", rt_file, [rt_line.format(v=rt_old)], [rt_line.format(v=rt_new)], guide, rt_old, [rt_new], f"Require {g.id} {rt_new}"),
        ("default-in-words", src, [f"{c} seconds", const(timeout, w["a"])], [f"{c} seconds. Shorter: long ones tied up workers.", const(timeout, w["b"])], page, f"{w['a']} seconds", [str(w["b"])], "Tune worker usage"),
        ("rename-among-noise", src, [f"{c} helpers", func(old, p_old), const("INTERNAL_BATCH", 7)], [f"{c} Helpers.", func(new, p_old), const("INTERNAL_BATCH", 9)], page, old, [new], "Tidy up"),
    ]
    clean = [
        ("comment-only", src, [f"{c} {w['a']} seconds is plnety"], [f"{c} {w['a']} seconds is plenty"], "Fix a typo"),
        ("private-rename", src, [const("_tmp_buffer", w["a"])], [const("_scratch", w["a"])], "Rename an internal variable"),
        ("same-number-elsewhere", f"src/pool.{g.ext}", [const("WORKER_POOL_SIZE", w["a"])], [const("WORKER_POOL_SIZE", w["b"])], "Resize the worker pool"),
        ("same-value-rewritten", src, [const(timeout, w["a"])], [const(timeout, f"{w['a']} * 1")], "Spell out the timeout"),
        ("tests-only", f"tests/{w['page']}_test.{g.ext}", [const("expected", w["lim"])], [const("expected", w["lim2"])], "Use a smaller fixture"),
        ("docs-already-right", src, [const(timeout, w["b"])], [const(timeout, w["a"])], "Bring the timeout in line with the docs"),
    ]
    out = []
    for kind, path, a, b, pg, before, after, msg in breaks:
        out.append({"id": f"{g.id}-{kind}", "repo": f"acme/acme-{g.id}", "messages": f"- {msg}", "docs": docs, "diff": _diff(path, a, b), "kind": kind, "lang": g.id,
                    "expect": [{"page": pg, "before": before, "after": after}]})
    for kind, path, a, b, msg in clean:
        out.append({"id": f"{g.id}-{kind}", "repo": f"acme/acme-{g.id}", "messages": f"- {msg}", "docs": docs, "diff": _diff(path, a, b), "kind": kind, "lang": g.id})
    return out


GENERATED = [c for g, w in zip(LANGS, WORDS) for c in _cases(g, w)]
