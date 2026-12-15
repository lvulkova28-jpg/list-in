"""Stripe subscription for List-In (€9.90 / month).

Needs three settings on the server (from the Stripe dashboard):
  STRIPE_SECRET_KEY      sk_live_... (or sk_test_... for testing)
  STRIPE_PRICE_ID        price_...   the monthly 9.90 EUR price
  STRIPE_WEBHOOK_SECRET  whsec_...   from the webhook pointing at  https://<site>/stripe/webhook
Until they are set, the subscribe page explains that payment is coming soon.
"""
from __future__ import annotations

import logging
import os

import accounts as A

log = logging.getLogger("list-in.billing")


def configured() -> bool:
    return bool(os.environ.get("STRIPE_SECRET_KEY") and os.environ.get("STRIPE_PRICE_ID"))


def _stripe():
    import stripe
    stripe.api_key = os.environ["STRIPE_SECRET_KEY"]
    return stripe


def _get(obj, key, default=None):
    try:
        return obj[key]
    except (KeyError, TypeError, AttributeError):
        return getattr(obj, key, default)


def checkout_url(user: dict, base_url: str) -> str:
    stripe = _stripe()
    cust = user.get("stripe_customer")
    if not cust:
        c = stripe.Customer.create(email=user["email"], metadata={"user_id": user["id"]})
        cust = c["id"]
        A.update_user(user["id"], stripe_customer=cust)
    s = stripe.checkout.Session.create(
        mode="subscription",
        customer=cust,
        client_reference_id=user["id"],
        line_items=[{"price": os.environ["STRIPE_PRICE_ID"], "quantity": 1}],
        allow_promotion_codes=True,
        billing_address_collection="required",
        tax_id_collection={"enabled": True},   # brokers can add their company VAT number for the invoice
        customer_update={"name": "auto", "address": "auto"},
        locale="bg",
        success_url=base_url + "billing/success?session_id={CHECKOUT_SESSION_ID}",
        cancel_url=base_url + "subscribe",
        subscription_data={"metadata": {"user_id": user["id"]}},
    )
    return s["url"]


def portal_url(user: dict, base_url: str) -> str:
    stripe = _stripe()
    s = stripe.billing_portal.Session.create(customer=user["stripe_customer"], return_url=base_url + "account")
    return s["url"]


def _plain(o):
    """Stripe objects -> plain dicts (newer stripe-python no longer behaves like a dict)."""
    return o.to_dict() if hasattr(o, "to_dict") else o


def _apply_subscription(sub) -> None:
    sub = _plain(sub)
    uid = (_get(sub, "metadata") or {}).get("user_id")
    if not uid:
        u = A.db.q("SELECT id FROM users WHERE stripe_customer=?", (_get(sub, "customer"),), one=True)
        uid = u and u["id"]
    if not uid:
        log.warning("subscription %s has no matching user", _get(sub, "id"))
        return
    # current_period_end moved onto the subscription items in newer Stripe API versions
    until = _get(sub, "current_period_end")
    if not until:
        items = (_get(_get(sub, "items") or {}, "data") or [])
        until = _get(items[0], "current_period_end") if items else None
    A.update_user(uid, stripe_sub=_get(sub, "id"), sub_status=_get(sub, "status"), sub_until=until,
                  stripe_customer=_get(sub, "customer"))


def sync_checkout(session_id: str) -> None:
    """Called on the success page so the broker can continue at once, without waiting for the webhook."""
    stripe = _stripe()
    s = stripe.checkout.Session.retrieve(session_id, expand=["subscription"])
    if _get(s, "subscription"):
        _apply_subscription(s["subscription"])


def handle_webhook(payload: bytes, sig: str) -> int:
    stripe = _stripe()
    try:
        event = stripe.Webhook.construct_event(payload, sig, os.environ.get("STRIPE_WEBHOOK_SECRET", ""))
    except Exception as e:
        log.warning("bad webhook: %s", e)
        return 400
    typ = event["type"]
    obj = _plain(event["data"]["object"])
    if typ == "checkout.session.completed" and _get(obj, "subscription"):
        _apply_subscription(stripe.Subscription.retrieve(obj["subscription"]))
    elif typ.startswith("customer.subscription."):
        _apply_subscription(obj)
    return 200
