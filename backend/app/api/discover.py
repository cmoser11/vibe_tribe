"""Discovery API: open catalogues (Audius) and SoundCloud search, tuned to the party.

GET  /audius/users/{handle}            public Audius profile + playlists (no sign-in)
GET  /parties/{code}/discover          suggestions (?source=audius|soundcloud)
POST /parties/{code}/discover/add      add an Audius suggestion to your music
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.adapters.audius import AudiusAdapter
from app.adapters.base import AdapterError
from app.api.deps import DB, HTTP, MaybeUser
from app.config import get_settings
from app.db.models import Contribution, ContributionSource, ProviderEnum
from app.realtime.hub import hub
from app.services.discovery import discover
from app.services.parties import (
    MAX_TRACKS_PER_CONTRIBUTION,
    PartyError,
    load_party,
    normalize_code,
    raw_to_dict,
    require_member,
)
from app.services.party_blend import build_member_inputs

router = APIRouter(tags=["discover"])


class AudiusPlaylistOut(BaseModel):
    id: str
    name: str
    track_count: int
    image_url: str | None


class AudiusUserOut(BaseModel):
    id: str
    handle: str
    name: str
    track_count: int
    profile_url: str
    playlists: list[AudiusPlaylistOut]


def _audius(http: HTTP) -> AudiusAdapter:
    s = get_settings()
    if not s.feature_audius:
        raise HTTPException(404, "Audius is turned off")
    return AudiusAdapter(http, s.audius_app_name)


@router.get("/audius/users/{handle}")
async def audius_user(handle: str, http: HTTP) -> AudiusUserOut:
    audius = _audius(http)
    try:
        user = await audius.user_by_handle(handle)
        if user is None:
            raise HTTPException(404, f"No Audius profile called @{handle.lstrip('@')}")
        playlists = await audius.list_playlists(user.id)
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e
    return AudiusUserOut(
        id=user.id,
        handle=user.handle,
        name=user.name,
        track_count=user.track_count,
        profile_url=user.profile_url,
        playlists=[
            AudiusPlaylistOut(
                id=p.id, name=p.name, track_count=p.track_count, image_url=p.image_url
            )
            for p in playlists
        ],
    )


class SuggestionOut(BaseModel):
    provider: Literal["audius", "soundcloud"]
    id: str
    title: str
    artists: list[str]
    duration_ms: int | None
    genre: str
    tags: list[str]
    artwork_url: str | None
    permalink_url: str
    reason: str
    score: float
    # Only Audius songs can join the party; SoundCloud's terms forbid mixing services.
    can_add: bool


class DiscoverOut(BaseModel):
    source: Literal["audius", "soundcloud"]
    seed_artists: list[str]
    seed_tags: list[str]
    suggestions: list[SuggestionOut]
    note: str | None
    # For building Audius stream URLs in the browser.
    audius_app_name: str | None


@router.get("/parties/{code}/discover")
async def party_discover(
    code: str,
    db: DB,
    http: HTTP,
    user: MaybeUser,
    source: Literal["audius", "soundcloud"] = "audius",
    refresh: bool = False,
) -> DiscoverOut:
    try:
        party = await load_party(db, code)
        require_member(party, user.id if user else None)
    except PartyError as e:
        raise HTTPException(e.status, e.message) from e
    members = await build_member_inputs(db, party)
    result = await discover(http, party.join_code, members, source, refresh=refresh)
    s = get_settings()
    return DiscoverOut(
        source=result.source,
        seed_artists=result.seed_artists,
        seed_tags=result.seed_tags,
        suggestions=[
            SuggestionOut(
                provider=c.provider,
                id=c.id,
                title=c.title,
                artists=list(c.artists),
                duration_ms=c.duration_ms,
                genre=c.genre,
                tags=list(c.tags[:6]),
                artwork_url=c.artwork_url,
                permalink_url=c.permalink_url,
                reason=c.reason,
                score=c.score,
                can_add=c.provider == "audius",
            )
            for c in result.suggestions
        ],
        note=result.note,
        audius_app_name=s.audius_app_name if s.feature_audius else None,
    )


class AddIn(BaseModel):
    track_id: str = Field(max_length=32)


class AddOut(BaseModel):
    title: str
    track_count: int


DISCOVERED_LABEL = "Discovered on Audius"


@router.post("/parties/{code}/discover/add", status_code=201)
async def add_discovery(code: str, body: AddIn, db: DB, http: HTTP, user: MaybeUser) -> AddOut:
    audius = _audius(http)
    try:
        party = await load_party(db, code)
        member = require_member(party, user.id if user else None)
    except PartyError as e:
        raise HTTPException(e.status, e.message) from e
    try:
        found = await audius.tracks([body.track_id])
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e
    if not found:
        raise HTTPException(404, "That song isn't available to play")
    raw = found[0].raw

    bucket = next(
        (
            c
            for c in member.contributions
            if c.source == ContributionSource.discovery and c.provider == ProviderEnum.audius
        ),
        None,
    )
    if bucket is None:
        bucket = Contribution(
            member_id=member.id,
            source=ContributionSource.discovery,
            provider=ProviderEnum.audius,
            source_ref=None,
            label=DISCOVERED_LABEL,
            tracks=[],
        )
        db.add(bucket)
    if any(t.get("provider_id") == raw.provider_id for t in bucket.tracks):
        raise HTTPException(409, "Already added")
    if len(bucket.tracks) >= MAX_TRACKS_PER_CONTRIBUTION:
        raise HTTPException(422, "That's a lot of discoveries: remove some first")
    bucket.tracks = [*bucket.tracks, raw_to_dict(raw)]  # reassign so the JSON change is saved
    await db.commit()
    await hub.publish(normalize_code(code), {"type": "party_updated"})
    return AddOut(title=raw.title, track_count=len(bucket.tracks))
