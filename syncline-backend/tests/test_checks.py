"""Checks that need no AI: what code samples, API calls and commands get wrong, and above all when to say nothing."""
import pytest

from app.checks import Checker
from app.codeindex import CodeIndex, Snapshot
from app.symbols import read

FILES = {
    "src/acme/__init__.py": "from .client import Client, Batch\nfrom .opts import Loose, Item\nretry_policies = make()\n",
    "src/acme/client.py": '''class Base:
    def ping(self): ...

class Client(Base):
    def __init__(self, api_key, *, retries=3, timeout: float = 30):
        self.orders = Orders()
    def refund(self, charge_id, amount=None): ...

class Batch:
    def __init__(self, **kwargs): ...
''',
    "src/acme/opts.py": '''from dataclasses import dataclass
from other import Foreign

@dataclass
class Parent:
    name: str

@dataclass
class Item(Parent):
    size: int = 1

class Loose(Foreign):
    def go(self): ...
''',
    "pyproject.toml": '[project]\nname = "acme"\n[project.scripts]\nacme = "acme.cli:main"\n',
    "src/acme/cli.py": 'parser.add_argument("--dry-run")\nparser.add_argument("--region")\n',
    "js/package.json": '{"name": "@acme/sdk"}',
    "js/src/index.ts": '''export interface BaseOptions { region?: string }
export type SendOptions = BaseOptions & { to: string; retries?: number };
export class Mailer { constructor(opts: SendOptions) {} send(opts: SendOptions) {} }
export function open(o: Partial<SendOptions>) {}
''',
    "openapi.yaml": "openapi: 3.0.0\nservers: [{url: 'https://api.acme.test/v1'}]\npaths:\n  /orders/{id}: {get: {}, delete: {}}\n  /orders: {post: {}}\n",
}


@pytest.fixture(scope="module")
def checker(tmp_path_factory):
    root = tmp_path_factory.mktemp("repo")
    for p, t in FILES.items():
        (root / p).parent.mkdir(parents=True, exist_ok=True)
        (root / p).write_text(t)
    return Checker(CodeIndex([Snapshot("acme/app", root)]))


def names(checker, text):
    return [f.name for f in checker.page(text)]


def py(code, intro=""):
    return f"{intro}\n\n```python\n{code}\n```\n"


def ts(code):
    return f"```ts\n{code}\n```\n"


@pytest.mark.parametrize("text,wrong", [
    (py("from acme import Klient"), "Klient"),
    (py("from acme import Client\nClient('k', max_retry=1)"), "max_retry"),
    (py("from acme import Client\nc = Client('k')\nc.refnd('ch')"), "refnd"),
    (py("from acme import Client\nc = Client('k')\nc.refund('ch', reason='x')"), "reason"),
    (py("from acme import Item\nItem(name='a', sise=2)"), "sise"),
    (py("from acme import Client\nc = Client(retries=1)"), "Client"),  # api_key left out
    (ts('import { Maler } from "@acme/sdk";'), "Maler"),
    (ts('import { Mailer } from "@acme/sdk";\nnew Mailer({ to: "a", region: "x", retry: 1 });'), "retry"),
    ("Call `GET https://api.acme.test/v1/refunds`.", "/v1/refunds"),
    ("Call `POST /orders` then `PUT /orders/{id}`.", "PUT"),
    ("```bash\nacme deploy --detach\n```", "--detach"),
])
def test_mistakes_are_found(checker, text, wrong):
    assert names(checker, text) == [wrong]


@pytest.mark.parametrize("text", [
    py("from acme import Client, retry_policies\nc = Client('k', retries=1, timeout=2)\nc.refund('ch')\nc.ping()\nc.orders.list()"),
    py("from acme import Batch\nBatch(anything=1)"),                      # **kwargs
    py("from acme import Loose\nl = Loose(x=1)\nl.unknown()"),            # a base class from another package
    py("from stripe import Client\nClient(nope=1)"),                      # another product's
    py("from acme import Client\nClient(...)"),
    py("from acme import Klient", "Before:"),
    py("from acme import Klient", "`Klient` was removed in 2.0:"),
    py("# Before\nfrom acme import Klient"),
    ts('import { open } from "@acme/sdk";\nopen({ anything: 1 });'),      # a type we can't list
    "Call `GET https://api.other.test/v1/refunds`.",
    "Call `GET https://api.acme.test/v1/orders/42` or `DELETE /v1/orders/ord_1a2b`.",
    "```bash\nacme deploy --dry-run --no-region\nterraform apply --auto-approve\n```",
])
def test_nothing_is_said_without_proof(checker, text):
    assert names(checker, text) == []


def test_an_incomplete_index_proves_no_absence(checker):
    checker.index.complete = False
    try:
        assert names(checker, py("from acme import Klient")) == [] and names(checker, "```bash\nacme x --detach\n```") == []
    finally:
        checker.index.complete = True


def test_values_come_from_the_syntax_tree_not_from_comments():
    f = read("// limit = 5\nexport const limit = 60 * 10;\nfunction go({ size = 3 }: Opts) {}\nconst o = { rate: z.number().default(7) };\n", "typescript")
    assert f.values["limit"] == [(1, "60 * 10")] and f.values["size"][0][1] == "3" and (3, "7") in f.values["rate"]
    f = read("def go(a, b=2, *, c=3, **kw): ...\n", "python").funcs["go"][0]
    assert [(p.name, p.required, p.kind) for p in f.params] == [("a", True, "any"), ("b", False, "any"), ("c", False, "keyword"), ("kw", False, "options")]


def test_a_huge_page_is_read_in_linear_time(checker):
    import time
    t = time.time()
    checker.page("```js\nconst a = 1;\n" * 20_000)
    assert time.time() - t < 10
