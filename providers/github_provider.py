"""GitHub — what moved lately, and what's waiting on you.

Two things a dashboard can answer that the website makes you click for: which
repos have been pushed to recently, and which PRs and issues are open on them.

A fine-grained token with read-only Contents, Issues, Pull requests and
Metadata is enough. A classic token with `repo` works too, but grants write as
well, which this never uses.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone

import httpx

from credentials import get_secret

logger = logging.getLogger("hub")

API = "https://api.github.com"
SECRET_REF = "github-token"
CACHE_TTL = 300
ERROR_TTL = 60

_cache: tuple[float, dict] | None = None
_cache_error: tuple[float, str] | None = None

# GitHub reports a PAT's expiry on every authenticated response. A token that
# lapses silently turns into a confusing 401 days later, so the tile warns
# while there's still time to issue a new one.
_token_expiry: str | None = None
WARN_WITHIN_DAYS = 14


class GitHubError(Exception):
    pass


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        # Pinning the API version means a future default change can't quietly
        # alter the response shape underneath this.
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "hub-dashboard",
    }


def _ago(iso: str | None) -> float | None:
    """Days since an ISO-8601 timestamp, or None if unparseable."""
    if not iso:
        return None
    try:
        when = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    return (datetime.now(timezone.utc) - when).total_seconds() / 86400


async def _get(client: httpx.AsyncClient, path: str, token: str, **params):
    global _token_expiry
    resp = await client.get(f"{API}{path}", headers=_headers(token), params=params)
    # Present for fine-grained and expiring classic tokens; absent for tokens
    # that never expire, which is a valid answer rather than a missing one.
    expiry = resp.headers.get("github-authentication-token-expiration")
    if expiry:
        _token_expiry = expiry.strip()
    if resp.status_code == 401:
        raise GitHubError("Token rejected — it may have expired or been revoked.")
    if resp.status_code == 403:
        # 403 covers both rate limiting and missing scopes; the header is what
        # tells them apart.
        if resp.headers.get("x-ratelimit-remaining") == "0":
            raise GitHubError("GitHub rate limit reached — it resets within the hour.")
        raise GitHubError("Token lacks permission for that — check its repository access.")
    if resp.status_code >= 400:
        raise GitHubError(f"GitHub returned {resp.status_code}.")
    return resp.json()


async def fetch_activity(limit: int = 12) -> dict:
    """Recently-pushed repos, with open PR and issue counts for each."""
    global _cache, _cache_error

    now = time.time()
    if _cache and now - _cache[0] < CACHE_TTL:
        return _cache[1]
    # Hold a failure briefly so a dead token doesn't mean a request per poll,
    # but not so long that fixing it leaves the tile stale.
    if _cache_error and now - _cache_error[0] < ERROR_TTL:
        raise GitHubError(_cache_error[1])

    token = get_secret(SECRET_REF)
    if not token:
        raise GitHubError("No GitHub token in the Keychain.")

    try:
        async with httpx.AsyncClient(timeout=20) as client:
            repos = await _get(client, "/user/repos", token,
                               sort="pushed", per_page=limit,
                               affiliation="owner,collaborator")

            # GitHub's repo payload counts issues and PRs together, so the PR
            # count has to come from search and be subtracted out. One search
            # for all repos at once rather than one call each.
            names = [r["full_name"] for r in repos]
            pr_counts: dict[str, int] = {}
            if names:
                query = "is:open is:pr " + " ".join(f"repo:{n}" for n in names[:20])
                try:
                    found = await _get(client, "/search/issues", token,
                                       q=query, per_page=100)
                    for item in found.get("items", []):
                        # repository_url tail is "owner/name"
                        full = "/".join(item["repository_url"].split("/")[-2:])
                        pr_counts[full] = pr_counts.get(full, 0) + 1
                except GitHubError:
                    # Search is rate-limited separately and more tightly than
                    # the REST API. Losing PR counts is worth keeping the rest.
                    pr_counts = {}
    except httpx.HTTPError as e:
        _cache_error = (now, f"Couldn't reach GitHub: {e}")
        raise GitHubError(_cache_error[1]) from e
    except GitHubError as e:
        _cache_error = (now, str(e))
        raise

    rows = []
    for repo in repos:
        full = repo["full_name"]
        prs = pr_counts.get(full, 0)
        # open_issues_count includes PRs; the remainder is real issues.
        issues = max(0, (repo.get("open_issues_count") or 0) - prs)
        rows.append({
            "name": repo["name"],
            "full_name": full,
            "private": repo.get("private", False),
            "pushed_at": repo.get("pushed_at"),
            "days": _ago(repo.get("pushed_at")),
            "language": repo.get("language") or "",
            "open_prs": prs,
            "open_issues": issues,
            "default_branch": repo.get("default_branch") or "main",
            "url": repo.get("html_url"),
            "fork": repo.get("fork", False),
        })

    expires_in = _expiry_days()
    result = {
        "repos": rows,
        "fetched_at": time.time(),
        "token_expires": _token_expiry,
        "token_expires_days": expires_in,
        # Only surface it when it's close enough to act on; a token good for
        # ten months is not news.
        "token_warning": (expires_in is not None
                          and expires_in <= WARN_WITHIN_DAYS),
    }
    _cache = (time.time(), result)
    _cache_error = None
    return result


def _expiry_days() -> float | None:
    """Days until the token expires, or None if it doesn't or we can't tell."""
    if not _token_expiry:
        return None
    raw = _token_expiry
    # GitHub sends e.g. "2026-12-28 15:04:05 UTC"; it has also used ISO-8601.
    for transform in (
        lambda v: v.replace(" UTC", "+00:00").replace(" ", "T", 1),
        lambda v: v.replace("Z", "+00:00"),
    ):
        try:
            when = datetime.fromisoformat(transform(raw))
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        return (when - datetime.now(timezone.utc)).total_seconds() / 86400
    return None


def clear_cache() -> None:
    global _cache, _cache_error
    _cache = None
    _cache_error = None
