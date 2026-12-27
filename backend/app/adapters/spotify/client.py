"""Thin async wrapper over the Spotify Web API: auth header, retries, pagination.

Reflects the Feb/Dec 2026 platform changes:
- 429s can mean either short-term rate limiting (honour Retry-After) or the
  per-developer daily quota ({"reason": "QUOTA_EXCEEDED"}), which retrying won't fix.
- GET /search accepts at most limit=10.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.adapters.base import AdapterError, ProviderAuthError, ProviderQuotaError

API_BASE = "https://api.spotify.com/v1"
MAX_RETRIES = 3
MAX_RETRY_WAIT_S = 10.0
SEARCH_MAX_LIMIT = 10

JSON = dict[str, Any]


class SpotifyAuthError(ProviderAuthError):
    """Access token expired or revoked: refresh it, or ask the user to reconnect."""


class SpotifyQuotaError(ProviderQuotaError):
    """The app's quota is used up; retrying now won't help."""


class SpotifyClient:
    def __init__(self, access_token: str, http: httpx.AsyncClient) -> None:
        self._token = access_token
        self._http = http

    async def request(self, method: str, path: str, **kwargs: Any) -> JSON:
        url = path if path.startswith("https://") else f"{API_BASE}{path}"
        headers = {"Authorization": f"Bearer {self._token}"}
        for attempt in range(MAX_RETRIES + 1):
            resp = await self._http.request(method, url, headers=headers, **kwargs)
            if resp.status_code == 429:
                if _is_quota_exceeded(resp):
                    raise SpotifyQuotaError("Spotify quota exceeded for this app; try later")
                if attempt < MAX_RETRIES:
                    await asyncio.sleep(_retry_after(resp))
                    continue
            if resp.status_code == 401:
                raise SpotifyAuthError("Spotify access token expired or revoked")
            if resp.status_code >= 400:
                raise AdapterError(
                    f"Spotify {method} {path} failed: {resp.status_code} {_error_message(resp)}"
                )
            return resp.json() if resp.content else {}
        raise AdapterError(f"Spotify {method} {path} still rate limited after retries")

    async def get(self, path: str, **params: Any) -> JSON:
        return await self.request("GET", path, params=params or None)

    async def post(self, path: str, body: JSON) -> JSON:
        return await self.request("POST", path, json=body)

    async def paginate(
        self, path: str, limit: int, page_size: int = 50, **params: Any
    ) -> AsyncIterator[JSON]:
        """Yield items across pages until `limit` items or the last page."""
        yielded = 0
        page: JSON | None = await self.get(path, limit=min(page_size, limit), **params)
        while page is not None:
            for item in page.get("items", []):
                yield item
                yielded += 1
                if yielded >= limit:
                    return
            next_url = page.get("next")
            page = await self.get(next_url) if next_url else None


def _is_quota_exceeded(resp: httpx.Response) -> bool:
    try:
        body = resp.json()
    except ValueError:
        return False
    return isinstance(body, dict) and "QUOTA_EXCEEDED" in str(body.get("reason", ""))


def _retry_after(resp: httpx.Response) -> float:
    try:
        return min(float(resp.headers.get("Retry-After", "1")), MAX_RETRY_WAIT_S)
    except ValueError:
        return 1.0


def _error_message(resp: httpx.Response) -> str:
    try:
        err = resp.json().get("error", {})
        return str(err.get("message", "")) if isinstance(err, dict) else str(err)
    except ValueError:
        return resp.text[:200]
