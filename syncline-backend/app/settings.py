import json
import os
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


FIREBASE_PROJECT_ID = env("FIREBASE_PROJECT_ID")
APP_URL = env("APP_URL", "http://localhost:5173/app").rstrip("/")
def _origin(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


# Browsers send only the origin (scheme + host), so APP_URL's path (/app) is dropped here.
CORS_ORIGINS = [_origin(APP_URL)] + [_origin(o.strip()) for o in env("CORS_ORIGINS").split(",") if o.strip()]

HOSTED = APP_URL.startswith("https://")

DODO_ENV = env("DODO_ENV", "test_mode")
DODO_BASE = "https://live.dodopayments.com" if DODO_ENV == "live_mode" else "https://test.dodopayments.com"
DODO_API_KEY = env("DODO_API_KEY")
DODO_WEBHOOK_SECRET = env("DODO_WEBHOOK_SECRET")

# Plans are shared with the dashboard: syncline-frontend/shared/plans.json
PLANS_PATH = Path(env("PLANS_PATH") or ROOT.parent / "syncline-frontend" / "shared" / "plans.json")
PLANS = json.loads(PLANS_PATH.read_text())
PAID_PLANS: list[str] = PLANS["paid"]

PRODUCT_FOR_PLAN = {p: env(f"DODO_PRODUCT_{p.upper()}") for p in PAID_PLANS}
PLAN_FOR_PRODUCT = {v: k for k, v in PRODUCT_FOR_PLAN.items() if v}
LAUNCH_CODE_FOR_PLAN = {p: env(f"DODO_LAUNCH_CODE_{p.upper()}") for p in PAID_PLANS}
