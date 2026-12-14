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

# Customer names are protected customer data. Without the Name field granted,
# Shopify omits it and the tile shows "Guest" — the orders themselves, totals
# and statuses all still come through.
PROTECTED_NAME_NOTE = "Customer names need the Name field under protected customer data."

_cache: dict[str, tuple[float, dict]] = {}
CACHE_TTL = 120
ERROR_TTL = 30

# shop -> (access_token, unix expiry). Deliberately memory-only: a token is a
# credential, and one that dies in 24h isn't worth writing to disk.
_tokens: dict[str, tuple[str, float]] = {}

# shop -> the scope string Shopify returned with the token. A scope error
# is far easier to act on when you can see what you were actually granted.
_token_scopes: dict[str, str] = {}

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


def _fulfilled_at(order: dict) -> str | None:
    """When the order was actually shipped, not when it was placed.

    An order placed three weeks ago and shipped yesterday is recent activity;
    judging age by created_at would bury it. Falls back to updated_at, then
    created_at, for orders Shopify reports as fulfilled without itemised
    fulfillment records.
    """
    stamps = [f.get("created_at") for f in (order.get("fulfillments") or [])
              if f.get("created_at")]
    if stamps:
        return max(stamps)
    return order.get("updated_at") or order.get("created_at")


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
        "fulfilled_at": _fulfilled_at(order) if fulfillment == "fulfilled" else None,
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
        # Shopify names the cause in the body, and the causes need different
        # fixes — a wrong secret and an uninstalled app both land here, and
        # "check your credentials" sends you to the wrong place for the latter.
        # `error` is the machine-readable code; `error_description` is prose
        # that may repeat it with punctuation, so key off `error` alone.
        code, detail = "", ""
        try:
            body = resp.json()
            code = (body.get("error") or "").strip()
            detail = (body.get("error_description") or code).strip()
        except ValueError:
            detail = (resp.text or "").strip()[:200]

        hint = {
            "invalid_client": (
                "Shopify doesn't recognize this app for this store — most often "
                "it means the app hasn't been installed on the store yet. In the "
                "Dev Dashboard, open the app's Home panel, find Install app, "
                "pick the store, and install it."),
            "invalid_request": (
                "Shopify rejected the request itself. If the app has 'Use legacy "
                "install flow' switched on, turn it off and release a new "
                "version — client credentials doesn't work with it."),
            "unauthorized_client": (
                "This app isn't allowed the client credentials grant. It and the "
                "store have to be in the same Shopify organization."),
        }.get(code, "")

        raise ShopifyError(
            (hint or "Shopify rejected the Client ID or Secret. Check them on "
                     "the app's Settings page, and that the app is installed "
                     "on this store.")
            + (f"  (Shopify said: {detail})" if detail else ""))
    if resp.status_code >= 400:
        body = (resp.text or "").strip()[:200]
        raise ShopifyError(
            f"Token request returned {resp.status_code}."
            + (f"  (Shopify said: {body})" if body else ""))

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
    _token_scopes[domain] = (payload.get("scope") or "").strip()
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
        # Two different gates return 403 here, and they need opposite fixes.
        # The scopes on the token say which one you've hit: if read_orders is
        # present and Shopify still refuses, the refusal is the separate
        # protected-customer-data check, not the scope.
        detail = ""
        try:
            body = resp.json()
            errors = body.get("errors")
            detail = (errors if isinstance(errors, str)
                      else str(errors) if errors else "").strip()
        except ValueError:
            detail = (resp.text or "").strip()[:300]

        granted = _token_scopes.get(domain, "")
        # write_orders subsumes read_orders, and Shopify reports only the wider
        # one, so a token with write_orders can read orders despite no
        # read_orders in the list.
        has_scope = "read_orders" in granted or "write_orders" in granted
        protected = "protected customer" in detail.lower()

        if has_scope or protected:
            raise ShopifyError(
                "The scope is fine — this is Shopify's separate protected "
                "customer data check. Orders contain personal data, so reading "
                "them needs that access as well. In the Dev Dashboard: open the "
                "app, Settings, Access requests, Protected customer data access, "
                "Manage. Tick the data you need (Name is the one this tile "
                "shows), then Request access — custom apps are granted right "
                "away, with no review."
                + (f"  (Shopify said: {detail})" if detail else ""))

        # Genuinely missing the scope — drop the token so that approving a new
        # version takes effect on the next refresh instead of in 24 hours.
        _tokens.pop(domain, None)
        _token_scopes.pop(domain, None)
        raise ShopifyError(
            "This token doesn't carry read_orders"
            + (f" — it has: {granted}" if granted else "")
            + ". In the Dev Dashboard, release a new version with read_orders "
              "in Scopes, then approve the 'New access requested' banner on the "
              "app's page in your Shopify admin. Hub has dropped the old token "
              "and will fetch a fresh one on the next refresh."
            + (f"  (Shopify said: {detail})" if detail else ""))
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
        _token_scopes.pop(domain, None)
    else:
        _tokens.clear()
        _token_scopes.clear()
