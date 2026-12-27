"""Read a signed-in user's music from any linked service, and export blends to it.

GET  /services/{provider}/playlists
GET  /services/{provider}/playlists/{id}/tracks
GET  /services/{provider}/library
POST /services/{provider}/export
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.adapters.base import (
    AccountCredentials,
    AdapterError,
    LibraryOptions,
    MusicServiceAdapter,
    ProviderAuthError,
    ProviderQuotaError,
    TrackRef,
)
from app.api.blend import TrackIn
from app.api.deps import DB, HTTP, CurrentUser
from app.core.models import RawTrack
from app.db.models import ProviderEnum
from app.services.accounts import AccountNotLinked, get_credentials
from app.services.providers import LinkableProvider, adapter_for

router = APIRouter(prefix="/services", tags=["services"])

PROVIDER_NAMES = {"spotify": "Spotify", "youtube": "YouTube"}
PLAYLIST_URLS = {
    "spotify": "https://open.spotify.com/playlist/{id}",
    "youtube": "https://music.youtube.com/playlist?list={id}",
}


async def _context(
    provider: LinkableProvider, user: CurrentUser, db: DB, http: HTTP
) -> tuple[AccountCredentials, MusicServiceAdapter]:
    name = PROVIDER_NAMES[provider]
    try:
        creds = await get_credentials(db, http, user.id, ProviderEnum(provider))
    except AccountNotLinked as e:
        raise HTTPException(409, f"Connect {name} first") from e
    except AdapterError as e:  # refresh token revoked
        raise HTTPException(401, f"{name} session expired; reconnect {name}") from e
    return creds, adapter_for(provider, http)


@asynccontextmanager
async def _errors(provider: str) -> AsyncIterator[None]:
    name = PROVIDER_NAMES.get(provider, provider)
    try:
        yield
    except ProviderAuthError as e:
        raise HTTPException(401, f"{name} session expired; reconnect {name}") from e
    except ProviderQuotaError as e:
        raise HTTPException(503, str(e)) from e
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e


class PlaylistOut(BaseModel):
    id: str
    name: str
    track_count: int
    image_url: str | None
    owner: str | None


def _tracks_out(tracks: list[RawTrack]) -> list[TrackIn]:
    return [
        TrackIn(
            title=t.title,
            artists=list(t.artists) or ["Unknown"],
            duration_ms=t.duration_ms,
            isrc=t.isrc,
            provider=t.provider,
            provider_id=t.provider_id,
            tags=list(t.tags),
        )
        for t in tracks
    ]


@router.get("/{provider}/playlists")
async def playlists(
    provider: LinkableProvider, user: CurrentUser, db: DB, http: HTTP
) -> list[PlaylistOut]:
    creds, adapter = await _context(provider, user, db, http)
    async with _errors(provider):
        items = await adapter.list_playlists(creds)
    return [
        PlaylistOut(
            id=p.id, name=p.name, track_count=p.track_count, image_url=p.image_url, owner=p.owner
        )
        for p in items
    ]


@router.get("/{provider}/playlists/{playlist_id}/tracks")
async def playlist_tracks(
    provider: LinkableProvider, playlist_id: str, user: CurrentUser, db: DB, http: HTTP
) -> list[TrackIn]:
    creds, adapter = await _context(provider, user, db, http)
    async with _errors(provider):
        return _tracks_out(await adapter.get_playlist_tracks(creds, playlist_id))


@router.get("/{provider}/library")
async def library(
    provider: LinkableProvider,
    user: CurrentUser,
    db: DB,
    http: HTTP,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    include_saved: bool = True,
    include_top: bool = True,
) -> list[TrackIn]:
    creds, adapter = await _context(provider, user, db, http)
    opts = LibraryOptions(include_saved=include_saved, include_top=include_top, limit=limit)
    async with _errors(provider):
        return _tracks_out(await adapter.get_library(creds, opts))


class ExportIn(BaseModel):
    name: str = Field("Vibe Tribe blend", min_length=1, max_length=100)
    track_ids: list[str] = Field(min_length=1, max_length=10_000)


class ExportOut(BaseModel):
    playlist_id: str
    url: str


@router.post("/{provider}/export")
async def export(
    provider: LinkableProvider, body: ExportIn, user: CurrentUser, db: DB, http: HTTP
) -> ExportOut:
    creds, adapter = await _context(provider, user, db, http)
    refs = [TrackRef(provider, tid, 1.0, "search") for tid in body.track_ids]
    async with _errors(provider):
        pid = await adapter.export_playlist(creds, body.name, refs)
    return ExportOut(playlist_id=pid, url=PLAYLIST_URLS[provider].format(id=pid))
