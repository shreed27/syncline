"""Dodo Payments: checkout sessions, subscriptions, webhook signatures."""
import base64
import hashlib
import hmac
import time
from datetime import datetime

import httpx
from fastapi import HTTPException

from . import settings


def _client() -> httpx.Client:
    if not settings.DODO_API_KEY:
        raise HTTPException(503, "Payments aren't set up yet. Add DODO_API_KEY to the backend .env.")
    return httpx.Client(base_url=settings.DODO_BASE, timeout=20, headers={"Authorization": f"Bearer {settings.DODO_API_KEY}"})


def _check(r: httpx.Response) -> dict:
    if r.status_code >= 400:
        print("Dodo error", r.status_code, r.text[:500])
        raise HTTPException(502, "The payment provider didn't respond as expected. Try again in a minute.")
    return r.json() if r.content else {}


def create_checkout(*, plan: str, workspace_id: str, uid: str, email: str, name: str) -> str:
    product = settings.PRODUCT_FOR_PLAN.get(plan)
    if not product:
        raise HTTPException(503, f"No Dodo product is set for the {plan} plan. Add DODO_PRODUCT_{plan.upper()} to the backend .env.")
    body: dict = {
        "product_cart": [{"product_id": product, "quantity": 1}],
        "customer": {"email": email, "name": name or email},
        "return_url": f"{settings.APP_URL}/?checkout=done#/start",
        "cancel_url": f"{settings.APP_URL}/?checkout=cancelled#/start",
        "metadata": {"workspaceId": workspace_id, "uid": uid, "plan": plan},
    }
    code = settings.LAUNCH_CODE_FOR_PLAN.get(plan)
    if code:
        body["discount_codes"] = [code]
    with _client() as c:
        data = _check(c.post("/checkouts", json=body))
    url = data.get("checkout_url")
    if not url:
        raise HTTPException(502, "Couldn't open the payment page. Try again.")
    return url


def get_subscription(subscription_id: str) -> dict:
    with _client() as c:
        return _check(c.get(f"/subscriptions/{subscription_id}"))


def change_plan(subscription_id: str, product_id: str, upgrade: bool, cancel_scheduled: bool = False) -> dict:
    """Upgrade now, paying only the difference for the rest of this cycle; downgrade at the next billing date."""
    body = {"product_id": product_id, "quantity": 1}
    if upgrade:
        body |= {"proration_billing_mode": "prorated_immediately_keep_cycle", "effective_at": "immediately", "on_payment_failure": "prevent_change"}
    else:
        body |= {"proration_billing_mode": "do_not_bill", "effective_at": "next_billing_date"}
    if cancel_scheduled:  # replaces a downgrade scheduled earlier
        body["cancel_scheduled_change_plan"] = True
    with _client() as c:
        r = c.post(f"/subscriptions/{subscription_id}/change-plan", json=body)
    if r.status_code >= 400:
        print("Dodo change-plan error", r.status_code, r.text[:500])
        raise HTTPException(402 if r.status_code in (402, 422) else 502, "The plan change didn't go through. Check the card on your subscription and try again.")
    return r.json() if r.content else {}


def cancel_at_period_end(subscription_id: str) -> dict:
    with _client() as c:
        return _check(c.patch(f"/subscriptions/{subscription_id}", json={"cancel_at_next_billing_date": True}))


def to_ms(iso: str | None) -> int | None:
    if not iso:
        return None
    return int(datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp() * 1000)


def verify_webhook(body: bytes, headers) -> None:
    """Standard Webhooks: HMAC-SHA256 of '{id}.{timestamp}.{body}' with the base64 key after 'whsec_'."""
    secret = settings.DODO_WEBHOOK_SECRET
    if not secret:
        raise HTTPException(503, "DODO_WEBHOOK_SECRET is not set.")
    msg_id, ts, sigs = headers.get("webhook-id"), headers.get("webhook-timestamp"), headers.get("webhook-signature", "")
    if not msg_id or not ts:
        raise HTTPException(400, "Missing webhook headers.")
    if abs(time.time() - int(ts)) > 300:
        raise HTTPException(400, "Webhook timestamp too old.")
    key = base64.b64decode(secret.removeprefix("whsec_"))
    expected = base64.b64encode(hmac.new(key, f"{msg_id}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    for part in sigs.split():
        version, _, sig = part.partition(",")
        if version == "v1" and hmac.compare_digest(sig, expected):
            return
    raise HTTPException(400, "Bad webhook signature.")
