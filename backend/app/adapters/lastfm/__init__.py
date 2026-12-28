"""Last.fm: open taste data (similar artists, tags). Optional; needs VT_LASTFM_API_KEY."""

from __future__ import annotations

from typing import Any

import httpx

API = "https://ws.audioscrobbler.com/2.0/"


class LastFm:
    def __init__(self, http: httpx.AsyncClient, api_key: str) -> None:
        self._http = http
        self._key = api_key

    async def _get(self, method: str, **params: Any) -> dict[str, Any]:
        try:
            resp = await self._http.get(
                API, params={"method": method, "api_key": self._key, "format": "json", **params}
            )
        except httpx.TransportError:
            return {}
        if resp.status_code != 200:
            return {}
        data: dict[str, Any] = resp.json()
        return {} if "error" in data else data

    async def similar_artists(self, artist: str, limit: int = 5) -> list[tuple[str, float]]:
        data = await self._get("artist.getsimilar", artist=artist, limit=limit, autocorrect=1)
        out: list[tuple[str, float]] = []
        for a in (data.get("similarartists") or {}).get("artist", []):
            try:
                out.append((str(a["name"]), float(a.get("match") or 0)))
            except (KeyError, ValueError):
                continue
        return out
