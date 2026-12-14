"""Shopify — recent orders from a store, read-only.

Two ways in, because Shopify changed this on January 1, 2026:

  legacy  — an app created in the Shopify admin before that date has a
            permanent `shpat_` token you can copy once and keep.
  client  — an app created in the Dev Dashboard (the only option for new
            apps) shows no token at all. You get a Client ID and Client
            Secret and exchange them for an access token that expires after
            24 hours.

The second kind is why `_access_token` exists. Hub fetches and re-fetches the
token itself, so a daily expiry isn't something to think about: the secret
goes in the Keychain once, and nothing needs pasting again.

API version: Shopify ships a stable version each quarter and supports each for
at least 12 months, falling forward to the oldest supported version if you
target a retired one. Pinning an explicit version is what they recommend —
2026-07 is supported into mid-2027, and api_version on the account moves it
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

# shop -> (access_token, unix expiry). Deliberately memory-only: a token is a
# credential, and one that dies in 24h isn't worth writing to disk.
_tokens: dict[str, tuple[str, float]] = {}

# Refresh this far before the stated expiry, so a request never goes out
# holding a token that lapses mid-flight.
TOKEN_SKEW = 300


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


async def _client_credentials_token(domain: str, account: dict) -> str:
    """Exchange Client ID + Secret for an access token (Dev Dashboard apps)."""
    cached = _tokens.get(domain)
    if cached and time.time() < cached[1] - TOKEN_SKEW:
        return cached[0]

    client_id = (account.get("client_id") or "").strip()
    client_secret = get_secret(account.get("secret_ref", ""))
    if not client_id:
        raise ShopifyError("No Client ID configured for this store.")
    if not client_secret:
        raise ShopifyError(
            f"No Client Secret in the Keychain for {account.get('secret_ref')}.")

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"https://{domain}/admin/oauth/access_token",
                data={"grant_type": "client_credentials",
                      "client_id": client_id,
                      "client_secret": client_secret},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
    except httpx.HTTPError as e:
        raise ShopifyError(f"Couldn't reach {domain} for a token: {e}") from e

    if resp.status_code in (400, 401):
        raise ShopifyError(
            "Shopify rejected the Client ID or Secret. Check them on the app's "
            "Settings page, and that the app is installed on this store.")
    if resp.status_code >= 400:
        raise ShopifyError(f"Token request returned {resp.status_code}.")

    try:
        payload = resp.json()
    except ValueError as e:
        raise ShopifyError("Token response wasn't readable.") from e

    token = payload.get("access_token")
    if not token:
        raise ShopifyError("Token response contained no access token.")

    # Shopify documents 24 hours; trust what it actually says when it says it.
    lifetime = float(payload.get("expires_in") or 86400)
    _tokens[domain] = (token, time.time() + lifetime)
    logger.info("Shopify: new access token for %s, good for %.0fh",
                domain, lifetime / 3600)
    return token


async def _access_token(domain: str, account: dict) -> str:
    """Whichever kind of credential this store was set up with."""
    if account.get("auth") == "client_credentials":
        return await _client_credentials_token(domain, account)
    token = get_secret(account.get("secret_ref", ""))
    if not token:
        raise ShopifyError(
            f"No access token in the Keychain for {account.get('secret_ref')}.")
    return token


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

    token = await _access_token(domain, account)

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
        _tokens.pop(domain, None)
        if account.get("auth") == "client_credentials":
            raise ShopifyError(
                "Token was rejected — fetching a fresh one on the next refresh.")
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
    """Drop cached orders. Deliberately keeps the access token.

    Pressing refresh means "fetch the orders again", not "throw away a
    credential that's good for another 23 hours" — discarding it here would
    spend a token exchange on every refresh for no gain.
    """
    if domain:
        _cache.pop(domain, None)
    else:
        _cache.clear()


def forget_token(domain: str | None = None) -> None:
    """Drop the cached access token — on rejection, or when credentials change."""
    if domain:
        _tokens.pop(domain, None)
    else:
        _tokens.clear()
