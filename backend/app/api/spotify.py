"""Read a signed-in user's Spotify music, and export blends to Spotify."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.adapters.base import AccountCredentials, AdapterError, LibraryOptions, TrackRef
from app.adapters.spotify import SpotifyAdapter, SpotifyAuthError, SpotifyQuotaError
from app.api.blend import TrackIn
from app.api.deps import DB, HTTP, CurrentUser
from app.core.models import RawTrack
from app.db.models import ProviderEnum
from app.services.accounts import AccountNotLinked, get_credentials

router = APIRouter(prefix="/services/spotify", tags=["spotify"])


async def spotify_creds(user: CurrentUser, db: DB, http: HTTP) -> AccountCredentials:
    try:
        return await get_credentials(db, http, user.id, ProviderEnum.spotify)
    except AccountNotLinked as e:
        raise HTTPException(409, "Connect Spotify first") from e
    except AdapterError as e:  # refresh token revoked
        raise HTTPException(401, "Spotify session expired; reconnect Spotify") from e


Creds = Annotated[AccountCredentials, Depends(spotify_creds)]


def get_adapter(http: HTTP) -> SpotifyAdapter:
    return SpotifyAdapter(http)


Adapter = Annotated[SpotifyAdapter, Depends(get_adapter)]


@asynccontextmanager
async def _errors() -> AsyncIterator[None]:
    try:
        yield
    except SpotifyAuthError as e:
        raise HTTPException(401, "Spotify session expired; reconnect Spotify") from e
    except SpotifyQuotaError as e:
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


@router.get("/playlists")
async def playlists(creds: Creds, adapter: Adapter) -> list[PlaylistOut]:
    async with _errors():
        items = await adapter.list_playlists(creds)
    return [
        PlaylistOut(
            id=p.id, name=p.name, track_count=p.track_count, image_url=p.image_url, owner=p.owner
        )
        for p in items
    ]


@router.get("/playlists/{playlist_id}/tracks")
async def playlist_tracks(playlist_id: str, creds: Creds, adapter: Adapter) -> list[TrackIn]:
    async with _errors():
        return _tracks_out(await adapter.get_playlist_tracks(creds, playlist_id))


@router.get("/library")
async def library(
    creds: Creds,
    adapter: Adapter,
    limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    include_saved: bool = True,
    include_top: bool = True,
) -> list[TrackIn]:
    async with _errors():
        tracks = await adapter.get_library(
            creds, LibraryOptions(include_saved=include_saved, include_top=include_top, limit=limit)
        )
    return _tracks_out(tracks)


class ExportIn(BaseModel):
    name: str = Field("Vibe Tribe blend", min_length=1, max_length=100)
    track_ids: list[str] = Field(min_length=1, max_length=10_000)


class ExportOut(BaseModel):
    playlist_id: str
    url: str


@router.post("/export")
async def export(body: ExportIn, creds: Creds, adapter: Adapter) -> ExportOut:
    refs = [TrackRef("spotify", tid, 1.0, "isrc") for tid in body.track_ids]
    async with _errors():
        pid = await adapter.export_playlist(creds, body.name, refs)
    return ExportOut(playlist_id=pid, url=f"https://open.spotify.com/playlist/{pid}")
