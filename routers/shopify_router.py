"""Shopify orders endpoints."""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from config import load_accounts, save_accounts
from credentials import store_secret
from providers import shopify_provider

logger = logging.getLogger("hub")
router = APIRouter(prefix="/api/shopify", tags=["shopify"])


class StoreIn(BaseModel):
    label: str
    shop: str
    # Either a legacy shpat_ token, or a Dev Dashboard client id + secret.
    auth: str = "token"
    token: str = ""
    client_id: str = ""
    client_secret: str = ""


class StoreRef(BaseModel):
    shop: str


def _find(shop: str) -> dict | None:
    return next((s for s in load_accounts().get("shopify", [])
                 if s.get("shop") == shop), None)


@router.get("/stores")
async def stores():
    """Configured stores, without anything secret in the payload."""
    return {"stores": [{"id": s.get("id"), "label": s.get("label"),
                        "shop": s.get("shop")}
                       for s in load_accounts().get("shopify", [])]}


@router.get("/orders")
async def orders(shop: str | None = None, refresh: bool = False):
    configured = load_accounts().get("shopify", [])
    if not configured:
        return {"orders": [], "configured": False,
                "message": "No store connected yet."}

    account = _find(shop) if shop else configured[0]
    if not account:
        raise HTTPException(404, f"No store configured for {shop}.")

    if refresh:
        shopify_provider.clear_cache(account.get("shop"))

    try:
        return {**await shopify_provider.fetch_orders(account),
                "configured": True, "label": account.get("label"),
                # Adjustable per store in accounts.json without touching code.
                "hide_fulfilled_after_days":
                    account.get("hide_fulfilled_after_days", 7)}
    except shopify_provider.ShopifyError as e:
        raise HTTPException(502, str(e))


@router.post("/stores")
async def add_store(payload: StoreIn):
    shop = payload.shop.strip().lower()
    # Accept what someone would paste from the browser bar and reduce it to
    # the permanent domain the API actually answers on.
    shop = shop.replace("https://", "").replace("http://", "").strip("/")
    if "." not in shop:
        shop = f"{shop}.myshopify.com"
    if not shop.endswith(".myshopify.com"):
        raise HTTPException(
            400, "Use the permanent store domain ending in .myshopify.com, "
                 "not a custom domain — the API only answers on that one.")
    store_id = shop.split(".")[0]
    secret_ref = f"shopify-{store_id}"
    entry = {
        "id": store_id,
        "label": payload.label.strip() or store_id,
        "shop": shop,
        "secret_ref": secret_ref,
        "auth": payload.auth,
    }

    if payload.auth == "client_credentials":
        if not payload.client_id.strip() or not payload.client_secret.strip():
            raise HTTPException(400, "Enter both the Client ID and Client Secret.")
        # The client id isn't secret — it identifies the app, like a username.
        # Only the secret goes to the Keychain.
        entry["client_id"] = payload.client_id.strip()
        if not store_secret(secret_ref, payload.client_secret.strip()):
            raise HTTPException(500, "Couldn't write the secret to the Keychain.")
    else:
        if not payload.token.strip():
            raise HTTPException(400, "Paste the Admin API access token.")
        if not store_secret(secret_ref, payload.token.strip()):
            raise HTTPException(500, "Couldn't write the token to the Keychain.")

    data = load_accounts()
    data.setdefault("shopify", [])
    data["shopify"] = [s for s in data["shopify"] if s.get("shop") != shop]
    data["shopify"].append(entry)
    save_accounts(data)
    shopify_provider.clear_cache(shop)
    shopify_provider.forget_token(shop)
    return {"ok": True, "shop": shop}


@router.post("/stores/remove")
async def remove_store(payload: StoreRef):
    data = load_accounts()
    before = len(data.get("shopify", []))
    data["shopify"] = [s for s in data.get("shopify", [])
                       if s.get("shop") != payload.shop]
    if len(data["shopify"]) == before:
        raise HTTPException(404, "No such store.")
    save_accounts(data)
    shopify_provider.clear_cache(payload.shop)
    shopify_provider.forget_token(payload.shop)
    # The Keychain entry is left alone on purpose: removing a tile shouldn't
    # silently destroy a credential that's a pain to reissue.
    return {"ok": True, "note": "Keychain token left in place."}
