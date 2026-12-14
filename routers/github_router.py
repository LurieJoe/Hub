"""GitHub activity endpoints."""

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from credentials import store_secret
from providers import github_provider

logger = logging.getLogger("hub")
router = APIRouter(prefix="/api/github", tags=["github"])


class TokenIn(BaseModel):
    token: str


@router.get("/activity")
async def activity(refresh: bool = False):
    if refresh:
        github_provider.clear_cache()
    try:
        return {**await github_provider.fetch_activity(), "configured": True}
    except github_provider.GitHubError as e:
        message = str(e)
        if "No GitHub token" in message:
            return {"repos": [], "configured": False,
                    "message": "No GitHub token saved yet."}
        raise HTTPException(502, message)


@router.post("/token")
async def set_token(payload: TokenIn):
    token = payload.token.strip()
    if not token:
        raise HTTPException(400, "Paste a token.")
    # Fine-grained tokens start github_pat_, classic ones ghp_. Anything else
    # is probably a different credential pasted by mistake.
    if not token.startswith(("github_pat_", "ghp_", "gho_", "ghs_")):
        raise HTTPException(
            400, "That doesn't look like a GitHub token — they start with "
                 "github_pat_ (fine-grained) or ghp_ (classic).")
    if not store_secret(github_provider.SECRET_REF, token):
        raise HTTPException(500, "Couldn't write the token to the Keychain.")
    github_provider.clear_cache()
    return {"ok": True}
