"""Thin async client for the public Audius API (https://api.audius.co/v1).

Reading public data needs no login: every request just names the app (`app_name`).
The free plan allows 10 requests/second and 500k/month.
"""

from __future__ import annotations

import asyncio
from typing import Any

import httpx

from app.adapters.base import AdapterError, ProviderQuotaError

BASE_URL = "https://api.audius.co/v1"
JSON = dict[str, Any]


class AudiusQuotaError(ProviderQuotaError):
    pass


class AudiusClient:
    def __init__(self, http: httpx.AsyncClient, app_name: str) -> None:
        self._http = http
        self._app_name = app_name

    async def get(self, path: str, **params: Any) -> Any:
        query = {k: v for k, v in params.items() if v is not None}
        query["app_name"] = self._app_name
        for attempt in range(3):
            try:
                resp = await self._http.get(f"{BASE_URL}{path}", params=query)
            except httpx.TransportError as e:
                if attempt == 2:
                    raise AdapterError(f"Audius unreachable: {e}") from e
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            if resp.status_code == 429:
                raise AudiusQuotaError("Audius rate limit reached; try again shortly")
            if resp.status_code >= 500 and attempt < 2:
                await asyncio.sleep(0.5 * (attempt + 1))
                continue
            if resp.status_code == 404:
                return None
            if resp.status_code >= 400:
                raise AdapterError(f"Audius error {resp.status_code}")
            return resp.json().get("data")
        raise AdapterError("Audius unavailable")
