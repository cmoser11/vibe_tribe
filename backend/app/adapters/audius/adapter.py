"""Audius: an open, artist-first music network with a free public API.

No account is needed to read or play: anyone in a party can add an Audius profile's
uploads, favorites or playlists by handle, and every party can play Audius songs
without lending a subscription. Artists choose whether third-party apps may stream
their tracks; gated, deleted or unavailable tracks are skipped.

Audius API terms allow only session-based caching of content, so Audius data is kept
only for the life of a party (see app/services/retention.py) and never written to the
shared track_refs cache.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import httpx

from app.adapters.audius.client import JSON, AudiusClient
from app.adapters.base import PlaylistSummary, TrackRef
from app.core.matching import match_score
from app.core.models import CanonicalTrack, Provider, RawTrack
from app.core.normalize import artist_key

# Stricter than YouTube: the uploader must be the artist, so we never route a party to
# someone else's re-upload of a major-label song.
FUZZY_ACCEPT = 0.85
PAGE = 100


@dataclass(frozen=True, slots=True)
class AudiusUser:
    id: str
    handle: str
    name: str
    track_count: int
    profile_url: str


@dataclass(frozen=True, slots=True)
class AudiusTrack:
    """A playable Audius track with the extras discovery shows (artwork, link)."""

    raw: RawTrack
    genre: str
    artwork_url: str | None
    permalink_url: str
    handle: str
    ai_generated: bool = False


def stream_url(track_id: str, app_name: str) -> str:
    return f"https://api.audius.co/v1/tracks/{track_id}/stream?app_name={app_name}"


def _split_tags(value: Any) -> list[str]:
    if not value:
        return []
    parts = value if isinstance(value, list) else str(value).split(",")
    return [p.strip().lower() for p in parts if p and p.strip()]


def playable(d: JSON) -> bool:
    access = d.get("access") or {}
    return bool(
        d.get("id")
        and d.get("is_streamable", True)
        and not d.get("is_stream_gated")
        and not d.get("is_delete")
        and d.get("is_available", True)
        and access.get("stream", True)
    )


def parse_track(d: JSON) -> AudiusTrack | None:
    if not playable(d):
        return None
    user = d.get("user") or {}
    name = (user.get("name") or user.get("handle") or "").strip()
    tags = _split_tags(d.get("genre")) + _split_tags(d.get("mood")) + _split_tags(d.get("tags"))
    duration = d.get("duration")
    raw = RawTrack(
        title=str(d.get("title") or "").strip(),
        artists=(name,) if name else (),
        duration_ms=int(duration * 1000) if duration else None,
        isrc=d.get("isrc") or None,
        provider="audius",
        provider_id=str(d["id"]),
        tags=tuple(dict.fromkeys(tags)),
    )
    if not raw.title:
        return None
    artwork = d.get("artwork") or {}
    return AudiusTrack(
        raw=raw,
        genre=str(d.get("genre") or ""),
        artwork_url=artwork.get("480x480") or artwork.get("150x150"),
        permalink_url=f"https://audius.co{d.get('permalink') or ''}",
        handle=str(user.get("handle") or ""),
        ai_generated=bool(d.get("is_ai_generated")),
    )


def _parse_many(items: Any) -> list[AudiusTrack]:
    out: list[AudiusTrack] = []
    for d in items or []:
        t = parse_track(d)
        if t is not None:
            out.append(t)
    return out


class AudiusAdapter:
    id: Provider = "audius"

    def __init__(self, http: httpx.AsyncClient, app_name: str) -> None:
        self._client = AudiusClient(http, app_name)
        self._resolve_cache: dict[str, TrackRef | None] = {}

    # --- profiles (public; no login) ----------------------------------------------

    async def user_by_handle(self, handle: str) -> AudiusUser | None:
        d = await self._client.get(f"/users/handle/{handle.lstrip('@').strip()}")
        if not d:
            return None
        return AudiusUser(
            id=str(d["id"]),
            handle=str(d.get("handle") or ""),
            name=str(d.get("name") or d.get("handle") or ""),
            track_count=int(d.get("track_count") or 0),
            profile_url=f"https://audius.co/{d.get('handle') or ''}",
        )

    async def list_playlists(self, user_id: str) -> list[PlaylistSummary]:
        items = await self._client.get(f"/users/{user_id}/playlists", limit=PAGE) or []
        out: list[PlaylistSummary] = []
        for p in items:
            if p.get("is_delete") or p.get("is_private"):
                continue
            art = p.get("artwork") or {}
            out.append(
                PlaylistSummary(
                    id=str(p["id"]),
                    name=str(p.get("playlist_name") or "Untitled"),
                    track_count=int(p.get("track_count") or len(p.get("tracks") or [])),
                    image_url=art.get("480x480") or art.get("150x150"),
                    owner=(p.get("user") or {}).get("name"),
                )
            )
        return out

    async def get_playlist_tracks(self, playlist_id: str) -> list[RawTrack]:
        items = await self._client.get(f"/playlists/{playlist_id}/tracks")
        return [t.raw for t in _parse_many(items)]

    async def get_library(self, user_id: str, limit: int = 500) -> list[RawTrack]:
        """A profile's favorites plus its own uploads (artists bring their own music)."""
        tracks: list[RawTrack] = []
        offset = 0
        while len(tracks) < limit:
            page = await self._client.get(
                f"/users/{user_id}/library/tracks", type="favorite", limit=PAGE, offset=offset
            )
            if not page:
                break
            tracks += [t.raw for t in _parse_many(i.get("item") for i in page if i.get("item"))]
            if len(page) < PAGE:
                break
            offset += PAGE
        uploads = await self._client.get(f"/users/{user_id}/tracks", limit=PAGE) or []
        tracks += [t.raw for t in _parse_many(uploads)]
        unique: dict[str, RawTrack] = {}
        for t in tracks:
            unique.setdefault(t.provider_id or t.title, t)
        return list(unique.values())[:limit]

    # --- discovery ----------------------------------------------------------------

    async def search(
        self, query: str, limit: int = 10, genre: str | None = None
    ) -> list[AudiusTrack]:
        items = await self._client.get(
            "/tracks/search", query=query, limit=limit, genre=genre, sort_method="relevant"
        )
        return _parse_many(items)

    async def trending(self, genre: str | None = None, limit: int = 20) -> list[AudiusTrack]:
        return _parse_many(
            await self._client.get("/tracks/trending", genre=genre, time="month", limit=limit)
        )

    async def related(self, track_id: str, limit: int = 10) -> list[AudiusTrack]:
        return _parse_many(await self._client.get(f"/tracks/{track_id}/related", limit=limit))

    async def tracks(self, ids: list[str]) -> list[AudiusTrack]:
        if not ids:
            return []
        return _parse_many(await self._client.get("/tracks", id=ids))

    # --- cross-service matching ---------------------------------------------------

    async def resolve_track(self, track: CanonicalTrack) -> TrackRef | None:
        if track.id in self._resolve_cache:
            return self._resolve_cache[track.id]
        primary = track.artists[0] if track.artists else ""
        best: tuple[float, str] | None = None
        if primary:
            for cand in await self.search(f"{primary} {track.title}", limit=10):
                # Only the artist's own upload counts.
                if track.norm_primary_artist not in {artist_key(a) for a in cand.raw.artists}:
                    continue
                score = match_score(track, cand.raw)
                if cand.raw.provider_id and (best is None or score > best[0]):
                    best = (score, cand.raw.provider_id)
        ref = (
            TrackRef("audius", best[1], round(best[0], 3), "search")
            if best and best[0] >= FUZZY_ACCEPT
            else None
        )
        self._resolve_cache[track.id] = ref
        return ref
