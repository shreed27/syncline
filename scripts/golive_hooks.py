"""Point the Dodo and GitHub webhooks at the hosted API. Secrets are never printed.

    golive_hooks.py dodo   https://api-url   # register (or move) the Dodo webhook; save its secret to syncline-backend/.env
    golive_hooks.py github https://api-url   # point the GitHub App's webhook at the API
"""
import re
import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "syncline-backend"))
from app import github, settings  # noqa: E402

ENV = ROOT / "syncline-backend" / ".env"
mode, api = sys.argv[1], sys.argv[2].rstrip("/")


def save_env(key: str, value: str) -> None:
    text = ENV.read_text()
    line = f"{key}={value}"
    if re.search(rf"^{key}=", text, flags=re.M):
        text = re.sub(rf"^{key}=.*$", lambda _m: line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + "\n" + line + "\n"
    ENV.write_text(text)


if mode == "dodo":
    url = f"{api}/webhooks/dodo"
    with httpx.Client(base_url=settings.DODO_BASE, headers={"Authorization": f"Bearer {settings.DODO_API_KEY}"}, timeout=30) as c:
        r = c.get("/webhooks")
        r.raise_for_status()
        hooks = r.json().get("data") or r.json().get("items") or []
        hook = next((x for x in hooks if x.get("url") == url), None) or next((x for x in hooks if x.get("description") == "Syncline API"), None)
        if hook and hook.get("url") != url:
            c.patch(f"/webhooks/{hook['id']}", json={"url": url}).raise_for_status()
            print("Dodo webhook moved to", url)
        elif not hook:
            r = c.post("/webhooks", json={"url": url, "description": "Syncline API"})
            if r.status_code >= 400:
                sys.exit(f"Dodo didn't accept the webhook ({r.status_code}): {r.text[:200]}")
            hook = r.json()
            print("Dodo webhook registered:", url)
        else:
            print("Dodo webhook already at", url)
        r = c.get(f"/webhooks/{hook['id']}/secret")
        r.raise_for_status()
        secret = r.json().get("secret", "")
    if not secret:
        sys.exit("Dodo returned no signing secret.")
    save_env("DODO_WEBHOOK_SECRET", secret)
    print("Dodo signing secret saved to .env")

elif mode == "github":
    cfg = {"url": f"{api}/webhooks/github", "content_type": "json"}
    if github.WEBHOOK_SECRET:
        cfg["secret"] = github.WEBHOOK_SECRET
    r = httpx.patch("https://api.github.com/app/hook/config", json=cfg, timeout=30,
                    headers={"Authorization": f"Bearer {github._app_jwt()}", "Accept": "application/vnd.github+json"})
    if r.status_code >= 300:
        sys.exit(f"GitHub didn't update the App webhook ({r.status_code}). Set {cfg['url']} in the GitHub App settings.")
    print("GitHub App webhook ->", cfg["url"])
