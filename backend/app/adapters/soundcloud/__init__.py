"""SoundCloud, for discovery only.

SoundCloud's API terms forbid playback that mixes SoundCloud with other services and
forbid persistently storing its content, so Vibe Tribe only *searches* SoundCloud with
the group's taste and shows results on the Discover page, where each plays in
SoundCloud's own embedded player with credit to the uploader. Nothing is written to the
database; results live in memory for one request. Requires app credentials
(VT_SOUNDCLOUD_CLIENT_ID / VT_SOUNDCLOUD_CLIENT_SECRET).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from app.adapters.base import AdapterError, ProviderQuotaError

TOKEN_URL = "https://secure.soundcloud.com/oauth/token"
API = "https://api.soundcloud.com"


@dataclass(frozen=True, slots=True)
class SoundCloudTrack:
    id: str
    title: str
    artist: str
    duration_ms: int | None
    genre: str
    tags: tuple[str, ...]
    artwork_url: str | None
    permalink_url: str


def _tags(tag_list: str | None) -> tuple[str, ...]:
    # tag_list is space-separated with multi-word tags in double quotes.
    if not tag_list:
        return ()
    out: list[str] = []
    for i, part in enumerate(tag_list.split('"')):
        if i % 2:
            out.append(part.strip().lower())
        else:
            out += [t.lower() for t in part.split()]
    return tuple(t for t in dict.fromkeys(out) if t)


def parse_track(d: dict[str, Any]) -> SoundCloudTrack | None:
    if d.get("access", "playable") != "playable" or not d.get("permalink_url"):
        return None
    user = d.get("user") or {}
    genre = str(d.get("genre") or "")
    return SoundCloudTrack(
        id=str(d.get("urn") or d.get("id")),
        title=str(d.get("title") or "").strip(),
        artist=str(d.get("metadata_artist") or user.get("username") or "").strip(),
        duration_ms=int(d["duration"]) if d.get("duration") else None,
        genre=genre,
        tags=tuple(
            dict.fromkeys(([genre.lower()] if genre else []) + list(_tags(d.get("tag_list"))))
        ),
        artwork_url=d.get("artwork_url") or user.get("avatar_url"),
        permalink_url=str(d["permalink_url"]),
    )


class SoundCloud:
    """App-only (client credentials) access to public search."""

    # Token issuance is capped (50 per 12h per app), so share one token per process.
    _token: tuple[str, float] | None = None

    def __init__(self, http: httpx.AsyncClient, client_id: str, client_secret: str) -> None:
        self._http = http
        self._auth = (client_id, client_secret)

    async def _access_token(self) -> str:
        cached = SoundCloud._token
        if cached and cached[1] - 60 > time.time():
            return cached[0]
        resp = await self._http.post(
            TOKEN_URL, data={"grant_type": "client_credentials"}, auth=self._auth
        )
        if resp.status_code == 429:
            raise ProviderQuotaError("SoundCloud token limit reached")
        if resp.status_code != 200:
            raise AdapterError(f"SoundCloud sign-in failed ({resp.status_code})")
        body = resp.json()
        SoundCloud._token = (
            str(body["access_token"]),
            time.time() + int(body.get("expires_in", 3600)),
        )
        return SoundCloud._token[0]

    async def search(self, query: str, limit: int = 10) -> list[SoundCloudTrack]:
        token = await self._access_token()
        resp = await self._http.get(
            f"{API}/tracks",
            params={"q": query, "access": "playable", "limit": limit},
            headers={"Authorization": f"OAuth {token}", "Accept": "application/json"},
        )
        if resp.status_code == 401:
            SoundCloud._token = None
            raise AdapterError("SoundCloud token rejected")
        if resp.status_code == 429:
            raise ProviderQuotaError("SoundCloud rate limit reached")
        if resp.status_code != 200:
            raise AdapterError(f"SoundCloud search failed ({resp.status_code})")
        data = resp.json()
        items = data.get("collection", data) if isinstance(data, dict) else data
        return [t for t in (parse_track(d) for d in items or []) if t is not None]
