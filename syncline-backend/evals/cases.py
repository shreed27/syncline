"""Labelled cases for the accuracy eval.

One docs site (DOCS) for a fictional product, Acme. Each case is one code change (a diff in the same shape the
check builds from GitHub) plus what a correct run must do:

- `expect`: the breakages it must flag. Each names the page, text the flagged line must contain (`before`) and text
  the fix must contain (`after`). `undocumented: True` means a new public thing no page covers yet.
- no `expect`: the change breaks no docs, so any flag is a false alarm.
- `agent`: a task a coding agent does from the docs alone, checked by regex. Run once on the stale page and once on
  the page with Syncline's fixes applied: the before/after agent success rate.

Each fact appears on exactly one page and line, so a flag either matches one expected breakage or is extra.
"""

DOCS = {
    "docs/index.md": """# Acme developer docs

Acme lets you take payments and manage orders from your code.

- [Install](install.md) · [Authentication](auth.md) · [Configuration](configuration.md)
- [Payments](payments.md) · [Orders API](orders-api.md) · [Rate limits](limits.md)
- [CLI](cli.md) · [TypeScript SDK](sdk-typescript.md)
""",
    "docs/install.md": """# Install

Requires Python 3.8 or later.

```bash
pip install acme
```

Then set your key as described in [Authentication](auth.md).
""",
    "docs/auth.md": """# Authentication

The Python client reads your secret key from the `ACME_TOKEN` environment variable.

When you call the REST API directly, send the key in the `X-Api-Key` header:

```bash
curl https://api.acme.dev/v1/orders -H "X-Api-Key: $KEY"
```
""",
    "docs/configuration.md": """# Configuration

| Setting | Default | Notes |
|---|---|---|
| Timeout | 30 seconds | Pass `timeout=` to `Client` to change it. |
| Retries | 3 | Failed requests are retried with backoff. |
""",
    "docs/payments.md": """# Payments

## Create a charge

Send `POST /v1/charges` with `amount` (in cents) and `currency`.

## Refunds

To refund a payment, call `client.refund(payment_id)`.
""",
    "docs/orders-api.md": """# Orders API

`GET /v1/orders` lists your orders, newest first.

| Query parameter | Default | Notes |
|---|---|---|
| `limit` | 20 | How many orders to return, up to 100. |
| `status` | (all) | One of `pending`, `paid` or `shipped`. |
""",
    "docs/limits.md": """# Rate limits

Each API key can make 60 requests per minute. Requests over the limit get a `429` response.
""",
    "docs/cli.md": """# CLI

`acme deploy` publishes your webhook handlers.

Add `--dry-run` to see what would change without deploying anything.
""",
    "docs/sdk-typescript.md": """# TypeScript SDK

```ts
import { Client } from "@acme/sdk";
const client = new Client({ apiKey: process.env.ACME_KEY! });
```

| Option | Default | Notes |
|---|---|---|
| `apiKey` | required | Your secret key. |
| `region` | `"us"` | `"us"` or `"eu"`. |
""",
}

CASES = [
    # ---------------- changes that break the docs ----------------
    {
        "id": "default-value",
        "repo": "acme/acme-python",
        "messages": "- Lower default timeout",
        "diff": """--- acme/config.py (modified)
@@ -1,3 +1,3 @@
-DEFAULT_TIMEOUT = 30  # seconds
+DEFAULT_TIMEOUT = 10  # seconds
 MAX_RETRIES = 3
""",
        "expect": [{"page": "docs/configuration.md", "before": "30 seconds", "after": ["10"]}],
        "agent": {"page": "docs/configuration.md",
                  "task": "Write one line of Python that creates `client = Client(...)` with a timeout of exactly twice the library's default, written as a number of seconds.",
                  "must": [r"timeout\s*=\s*20\b"]},
    },
    {
        "id": "method-renamed",
        "repo": "acme/acme-python",
        "messages": "- refund_payment replaces refund and needs a reason",
        "diff": """--- acme/client.py (modified)
@@ -40,5 +40,6 @@ class Client:
-    def refund(self, payment_id: str) -> dict:
-        return self._post(f"/v1/payments/{payment_id}/refund", {})
+    def refund_payment(self, payment_id: str, reason: str) -> dict:
+        \"\"\"reason: duplicate, fraudulent or requested_by_customer.\"\"\"
+        return self._post(f"/v1/payments/{payment_id}/refund", {"reason": reason})
""",
        "expect": [{"page": "docs/payments.md", "before": "client.refund(payment_id)", "after": ["refund_payment", "reason"]}],
        "agent": {"page": "docs/payments.md",
                  "task": "Write one line of Python that refunds payment 'pay_1' with the existing `client`, because it was charged twice.",
                  "must": [r"refund_payment\(", r"duplicate"]},
    },
    {
        "id": "query-param-renamed",
        "repo": "acme/acme-api",
        "messages": "- page_size replaces limit on order listing",
        "diff": """--- api/orders.py (modified)
@@ -8,4 +8,4 @@ router = APIRouter()
 @router.get("/v1/orders")
-def list_orders(limit: int = Query(20, le=100), status: str | None = None):
-    return db.orders(limit=limit, status=status)
+def list_orders(page_size: int = Query(20, le=100), status: str | None = None):
+    return db.orders(limit=page_size, status=status)
""",
        "expect": [{"page": "docs/orders-api.md", "before": "`limit`", "after": ["page_size"]}],
        "agent": {"page": "docs/orders-api.md",
                  "task": "Write only the request path with query string (no host) that lists 50 orders.",
                  "must": [r"page_size=50"]},
    },
    {
        "id": "endpoint-moved",
        "repo": "acme/acme-api",
        "messages": "- Charges move to /v2/payments",
        "diff": """--- api/payments.py (modified)
@@ -12,4 +12,4 @@ router = APIRouter()
-@router.post("/v1/charges")
+@router.post("/v2/payments")
 def create_charge(body: ChargeIn):
     return charges.create(body.amount, body.currency)
""",
        "expect": [{"page": "docs/payments.md", "before": "/v1/charges", "after": ["/v2/payments"]}],
        "agent": {"page": "docs/payments.md",
                  "task": "Write a curl command that creates a charge of 500 cents in usd against https://api.acme.dev (leave out auth).",
                  "must": [r"/v2/payments"]},
    },
    {
        "id": "enum-value-renamed",
        "repo": "acme/acme-api",
        "messages": "- Rename shipped status to fulfilled",
        "diff": """--- api/orders.py (modified)
@@ -3,3 +3,3 @@ from fastapi import APIRouter, Query
-STATUSES = ("pending", "paid", "shipped")
+STATUSES = ("pending", "paid", "fulfilled")
""",
        "expect": [{"page": "docs/orders-api.md", "before": "`shipped`", "after": ["fulfilled"]}],
        "agent": {"page": "docs/orders-api.md",
                  "task": "Write only the request path with query string (no host) that lists orders that have already been sent to the customer.",
                  "must": [r"status=fulfilled"]},
    },
    {
        "id": "env-var-renamed",
        "repo": "acme/acme-python",
        "messages": "- Read the key from ACME_API_KEY",
        "diff": """--- acme/client.py (modified)
@@ -12,3 +12,3 @@ class Client:
     def __init__(self, api_key: str | None = None, timeout: int = DEFAULT_TIMEOUT):
-        self.api_key = api_key or os.environ["ACME_TOKEN"]
+        self.api_key = api_key or os.environ["ACME_API_KEY"]
""",
        "expect": [{"page": "docs/auth.md", "before": "ACME_TOKEN", "after": ["ACME_API_KEY"]}],
        "agent": {"page": "docs/auth.md",
                  "task": "Write the single bash export line that makes the Python client pick up the key sk_test_1.",
                  "must": [r"export\s+ACME_API_KEY=\"?sk_test_1"]},
    },
    {
        "id": "cli-flag-renamed",
        "repo": "acme/acme-cli",
        "messages": "- --plan replaces --dry-run",
        "diff": """--- cli/deploy.py (modified)
@@ -20,3 +20,3 @@ def add_deploy(sub):
     d = sub.add_parser("deploy")
-    d.add_argument("--dry-run", action="store_true", help="show changes without deploying")
+    d.add_argument("--plan", action="store_true", help="show changes without deploying")
""",
        "expect": [{"page": "docs/cli.md", "before": "--dry-run", "after": ["--plan"]}],
        "agent": {"page": "docs/cli.md",
                  "task": "Write the shell command that shows what `acme deploy` would change without deploying anything.",
                  "must": [r"acme deploy\s+--plan"]},
    },
    {
        "id": "sdk-default-and-new-option",
        "repo": "acme/acme-js",
        "messages": "- EU is the default region\n- Add maxRetries",
        "diff": """--- src/client.ts (modified)
@@ -3,10 +3,13 @@ export type Region = "us" | "eu";
 export interface ClientOptions {
   apiKey: string;
   region?: Region;
+  /** How many times a failed request is retried. Default 2. */
+  maxRetries?: number;
 }

-const DEFAULT_REGION: Region = "us";
+const DEFAULT_REGION: Region = "eu";

 export class Client {
   constructor(private opts: ClientOptions) {
     this.region = opts.region ?? DEFAULT_REGION;
+    this.maxRetries = opts.maxRetries ?? 2;
""",
        "expect": [{"page": "docs/sdk-typescript.md", "before": "`region`", "after": ['"eu"']},
                   {"page": "docs/sdk-typescript.md", "undocumented": True, "after": ["maxRetries"]}],
        "agent": {"page": "docs/sdk-typescript.md",
                  "task": "Write one line of TypeScript that creates `client` so that its requests go to the US region (key from process.env.ACME_KEY!).",
                  "must": [r"region\s*:\s*[\"']us[\"']"]},
    },
    {
        "id": "auth-header-changed",
        "repo": "acme/acme-api",
        "messages": "- Accept keys as bearer tokens only",
        "diff": """--- api/auth.py (modified)
@@ -5,5 +5,6 @@ from fastapi import Header, HTTPException
-def api_key(x_api_key: str = Header(...)) -> str:
-    return check(x_api_key)
+def api_key(authorization: str = Header(...)) -> str:
+    if not authorization.startswith("Bearer "):
+        raise HTTPException(401, "Send Authorization: Bearer <key>")
+    return check(authorization.removeprefix("Bearer "))
""",
        # Two passages break: the sentence naming the header and the curl example that sends it.
        "expect": [{"page": "docs/auth.md", "before": "header:", "after": ["Authorization", "Bearer"]},
                   {"page": "docs/auth.md", "before": "curl https://api.acme.dev/v1/orders", "after": ["Authorization", "Bearer"]}],
        "agent": {"page": "docs/auth.md",
                  "task": "Write only the curl -H argument (including -H) that authenticates a REST request with the key k1.",
                  "must": [r"Authorization:\s*Bearer k1"]},
    },
    {
        "id": "python-version",
        "repo": "acme/acme-python",
        "messages": "- Drop Python 3.8 and 3.9",
        "diff": """--- pyproject.toml (modified)
@@ -4,3 +4,3 @@ name = "acme"
 version = "3.0.0"
-requires-python = ">=3.8"
+requires-python = ">=3.10"
""",
        "expect": [{"page": "docs/install.md", "before": "3.8", "after": ["3.10"]}],
        "agent": {"page": "docs/install.md",
                  "task": "What is the oldest Python version this library supports? Answer with just the version, like 3.x.",
                  "must": [r"^\W*3\.10\W*$"]},
    },
    # ---------------- changes that break nothing: any flag is a false alarm ----------------
    {
        "id": "refactor-only",
        "repo": "acme/acme-python",
        "messages": "- Extract request signing helper",
        "diff": """--- acme/client.py (modified)
@@ -60,6 +60,9 @@ class Client:
     def _post(self, path: str, body: dict) -> dict:
-        sig = hmac.new(self.api_key.encode(), json.dumps(body).encode(), "sha256").hexdigest()
-        return self._send("POST", path, body, {"X-Signature": sig})
+        return self._send("POST", path, body, {"X-Signature": self._sign(body)})
+
+    def _sign(self, body: dict) -> str:
+        return hmac.new(self.api_key.encode(), json.dumps(body).encode(), "sha256").hexdigest()
""",
    },
    {
        "id": "tests-only",
        "repo": "acme/acme-python",
        "messages": "- Test refunds",
        "diff": """--- tests/test_refunds.py (added)
@@ -0,0 +1,6 @@
+from acme import Client
+
+
+def test_refund_calls_endpoint(httpx_mock):
+    httpx_mock.add_response(json={"id": "re_1"})
+    assert Client(api_key="k").refund("pay_1")["id"] == "re_1"
""",
    },
    {
        "id": "comment-typo",
        "repo": "acme/acme-api",
        "messages": "- Fix typo",
        "diff": """--- api/orders.py (modified)
@@ -9,2 +9,2 @@ router = APIRouter()
 def list_orders(limit: int = Query(20, le=100), status: str | None = None):
-    \"\"\"Newest frist.\"\"\"
+    \"\"\"Newest first.\"\"\"
""",
    },
    {
        "id": "dependency-bump",
        "repo": "acme/acme-python",
        "messages": "- Bump httpx",
        "diff": """--- requirements.txt (modified)
@@ -1,2 +1,2 @@
-httpx==0.27.0
+httpx==0.28.1
 pydantic==2.9.2
""",
    },
    {
        "id": "docs-already-right",
        "repo": "acme/acme-api",
        "messages": "- Lower rate limit to 60/min (docs updated in #212)",
        "diff": """--- api/limits.py (modified)
@@ -1,2 +1,2 @@
-REQUESTS_PER_MINUTE = 100
+REQUESTS_PER_MINUTE = 60
""",
    },
    {
        "id": "internal-constant",
        "repo": "acme/acme-api",
        "messages": "- Cache order lookups longer",
        "diff": """--- api/cache.py (modified)
@@ -1,2 +1,2 @@
-CACHE_TTL_SECONDS = 300
+CACHE_TTL_SECONDS = 600
""",
    },
]
