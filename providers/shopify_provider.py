"""Shopify — recent orders from a store, read-only.

Uses the REST Admin API with a custom app's access token. The token is a
long-lived store credential, so it lives in the Keychain like a mail password
and never touches accounts.json.

API version: Shopify ships a stable version each quarter and supports each for
at least 12 months, falling forward to the oldest supported version if you
target a retired one. Pinning an explicit version is what they recommend —
2026-07 is supported into mid-2027, and SHOPIFY_API_VERSION in .env moves it
without a code change when that lapses.
"""

import logging
import time

import httpx

from credentials import get_secret

logger = logging.getLogger("hub")

DEFAULT_API_VERSION = "2026-07"

# read_orders only reaches the last 60 days of orders — the wider
# read_all_orders scope needs Shopify's approval. A dashboard showing what
# came in lately never hits that edge, but it's why nothing older appears.
ORDER_WINDOW_NOTE = "Shows the last 60 days (read_orders scope)."

_cache: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 120
ERROR_TTL = 30


class ShopifyError(Exception):
    pass


def _shop_handle(domain: str) -> str:
    """classic-duos-tees.myshopify.com -> classic-duos-tees (for admin links)."""
    return domain.split(".")[0]


def _money(value, currency: str) -> str:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "—"
    symbol = {"USD": "$", "CAD": "CA$", "EUR": "€", "GBP": "£", "BRL": "R$"}
    prefix = symbol.get(currency, "")
    return f"{prefix}{amount:,.2f}" if prefix else f"{amount:,.2f} {currency}"


def _customer_name(order: dict) -> str:
    cust = order.get("customer") or {}
    name = " ".join(x for x in [cust.get("first_name"), cust.get("last_name")] if x)
    if name:
        return name
    addr = order.get("shipping_address") or order.get("billing_address") or {}
    return addr.get("name") or order.get("email") or "Guest"


def _normalize(order: dict, domain: str) -> dict:
    currency = order.get("currency") or "USD"
    items = order.get("line_items") or []
    units = sum(int(li.get("quantity") or 0) for li in items)
    # Shopify leaves fulfillment_status null rather than "unfulfilled".
    fulfillment = order.get("fulfillment_status") or "unfulfilled"
    financial = order.get("financial_status") or "unknown"
    return {
        "id": order.get("id"),
        "name": order.get("name") or f"#{order.get('order_number', '')}",
        "customer": _customer_name(order),
        "total": _money(order.get("total_price"), currency),
        "created_at": order.get("created_at"),
        "financial_status": financial,
        "fulfillment_status": fulfillment,
        "needs_action": fulfillment == "unfulfilled" and financial == "paid",
        "units": units,
        "titles": [li.get("title", "") for li in items][:3],
        "admin_url": (f"https://admin.shopify.com/store/{_shop_handle(domain)}"
                      f"/orders/{order.get('id')}"),
    }


async def fetch_orders(account: dict, limit: int = 25) -> dict:
    """Recent orders for one store. Cached briefly — this is a polled tile."""
    domain = (account.get("shop") or "").strip()
    if not domain:
        raise ShopifyError("No store domain configured.")
    if not domain.endswith(".myshopify.com"):
        # The admin vanity domain won't authenticate; the API only answers on
        # the permanent *.myshopify.com name.
        raise ShopifyError(
            f"'{domain}' isn't a .myshopify.com domain — use the permanent "
            "store domain, not the custom one.")

    cached = _cache.get(domain)
    if cached and time.time() - cached[0] < CACHE_TTL:
        return cached[1]

    token = get_secret(account.get("secret_ref", ""))
    if not token:
        raise ShopifyError(
            f"No access token in the Keychain for {account.get('secret_ref')}.")

    version = account.get("api_version") or DEFAULT_API_VERSION
    url = f"https://{domain}/admin/api/{version}/orders.json"

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(
                url,
                params={"status": "any", "limit": min(limit, 50)},
                headers={"X-Shopify-Access-Token": token,
                         "Accept": "application/json"},
            )
    except httpx.HTTPError as e:
        raise ShopifyError(f"Couldn't reach {domain}: {e}") from e

    if resp.status_code == 401:
        raise ShopifyError("Token rejected — it may have been rotated.")
    if resp.status_code == 403:
        raise ShopifyError(
            "Token lacks the read_orders scope. Add it to the app, then "
            "reinstall the app so a new token is issued with it.")
    if resp.status_code == 404:
        raise ShopifyError(f"No store at {domain}, or that API version is gone.")
    if resp.status_code == 429:
        raise ShopifyError("Shopify is rate-limiting — it'll retry shortly.")
    if resp.status_code >= 400:
        raise ShopifyError(f"Shopify returned {resp.status_code}.")

    try:
        orders = resp.json().get("orders", [])
    except ValueError as e:
        raise ShopifyError("Shopify sent back something unreadable.") from e

    rows = [_normalize(o, domain) for o in orders]
    paid = sum(1 for r in rows if r["needs_action"])
    result = {
        "orders": rows,
        "unfulfilled": paid,
        "shop": domain,
        "admin_url": f"https://admin.shopify.com/store/{_shop_handle(domain)}/orders",
        "note": ORDER_WINDOW_NOTE,
        "fetched_at": time.time(),
    }
    _cache[domain] = (time.time(), result)
    return result


def clear_cache(domain: str | None = None) -> None:
    if domain:
        _cache.pop(domain, None)
    else:
        _cache.clear()
