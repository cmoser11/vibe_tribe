"""Async wrapper over the YouTube Data API v3: auth, retries, pagination, quota accounting.

Every call spends units from the project's daily quota (10,000 by default):
list calls cost 1, search costs 100, and inserts cost 50. `units_used` tracks the
spend of one client so callers can log or budget it.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.adapters.base import AdapterError, ProviderAuthError, ProviderQuotaError

API_BASE = "https://www.googleapis.com/youtube/v3"
MAX_RETRIES = 3
MAX_PAGE = 50
UNIT_COST = {"search": 100, "insert": 50, "list": 1}

JSON = dict[str, Any]

_QUOTA_REASONS = {"quotaExceeded", "dailyLimitExceeded"}
_RETRY_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError"}


class YouTubeAuthError(ProviderAuthError):
    """Access token expired or revoked."""


class YouTubeQuotaError(ProviderQuotaError):
    """Daily YouTube Data API quota used up; resets at midnight Pacific time."""


class YouTubeClient:
    def __init__(self, access_token: str, http: httpx.AsyncClient) -> None:
        self._token = access_token
        self._http = http
        self.units_used = 0

    async def request(
        self,
        method: str,
        resource: str,
        *,
        cost: int,
        params: JSON | None = None,
        body: JSON | None = None,
    ) -> JSON:
        url = f"{API_BASE}/{resource}"
        headers = {"Authorization": f"Bearer {self._token}"}
        for attempt in range(MAX_RETRIES + 1):
            resp = await self._http.request(method, url, params=params, json=body, headers=headers)
            self.units_used += cost
            if resp.status_code < 400:
                return resp.json() if resp.content else {}
            reason = _reason(resp)
            if resp.status_code == 401:
                raise YouTubeAuthError("YouTube access token expired or revoked")
            if reason in _QUOTA_REASONS:
                raise YouTubeQuotaError("YouTube daily quota exceeded; try again tomorrow")
            retryable = resp.status_code in (429, 500, 503) or reason in _RETRY_REASONS
            if retryable and attempt < MAX_RETRIES:
                await asyncio.sleep(2**attempt)
                continue
            detail = reason or resp.text[:200]
            raise AdapterError(f"YouTube {method} {resource} failed: {resp.status_code} {detail}")
        raise AdapterError(f"YouTube {method} {resource} failed after retries")

    async def list(self, resource: str, **params: Any) -> JSON:
        return await self.request("GET", resource, cost=UNIT_COST["list"], params=params)

    async def search(self, **params: Any) -> JSON:
        return await self.request("GET", "search", cost=UNIT_COST["search"], params=params)

    async def insert(self, resource: str, body: JSON, part: str) -> JSON:
        return await self.request(
            "POST", resource, cost=UNIT_COST["insert"], params={"part": part}, body=body
        )

    async def paginate(self, resource: str, limit: int, **params: Any) -> AsyncIterator[JSON]:
        yielded = 0
        token: str | None = None
        while True:
            page_params = {**params, "maxResults": min(MAX_PAGE, limit - yielded)}
            if token:
                page_params["pageToken"] = token
            page = await self.list(resource, **page_params)
            for item in page.get("items", []):
                yield item
                yielded += 1
                if yielded >= limit:
                    return
            token = page.get("nextPageToken")
            if not token:
                return


def _reason(resp: httpx.Response) -> str:
    try:
        errors = resp.json().get("error", {}).get("errors", [])
        return str(errors[0].get("reason", "")) if errors else ""
    except (ValueError, AttributeError):
        return ""
