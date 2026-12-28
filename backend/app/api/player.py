"""Party Player API: used by the host's player page.

    GET  /parties/{code}/player              queue + who can play what
    POST /parties/{code}/player/token        short-lived Spotify token for a lender
    PUT  /parties/{code}/player/now-playing  report playback; broadcast to lobbies
    POST /parties/{code}/player/issue        report a lender's account problem

Lent Spotify access tokens go only to the party host, only for members who ticked
"play party music through my Spotify", and only the 1-hour access token (never the
refresh token). Lending can be switched off at any time from the lobby.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.adapters.base import AdapterError
from app.api.deps import DB, HTTP, MaybeUser
from app.config import get_settings
from app.db.models import PartyStatus, ProviderEnum
from app.realtime.hub import hub
from app.services.accounts import AccountNotLinked, get_account, get_credentials
from app.services.parties import (
    PartyError,
    accounts_by_user,
    latest_blend,
    load_party,
    normalize_code,
    require_host,
)

router = APIRouter(prefix="/parties", tags=["player"])


class QueueItem(BaseModel):
    entry_id: str
    position: int
    title: str
    artists: list[str]
    duration_ms: int | None
    provider: str | None
    provider_track_id: str | None
    lender_member_id: str | None
    alternates: dict[str, str]


class Lender(BaseModel):
    member_id: str
    display_name: str
    premium: bool


class NowPlaying(BaseModel):
    entry_id: str | None
    status: Literal["playing", "paused", "stopped"]
    provider: str | None = None
    position_ms: int = 0
    updated_at: float = 0.0


class PlayerOut(BaseModel):
    party_name: str
    queue: list[QueueItem]
    spotify_lenders: list[Lender]
    youtube_available: bool
    # Audius plays for everyone without an account; null when the feature is off.
    audius_app_name: str | None
    now_playing: NowPlaying | None


def _error(e: PartyError) -> HTTPException:
    return HTTPException(e.status, e.message)


@router.get("/{code}/player")
async def player_state(code: str, db: DB, user: MaybeUser) -> PlayerOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
    except PartyError as e:
        raise _error(e) from e
    playlist = await latest_blend(db, party.id)
    entries = sorted(playlist.entries, key=lambda e: e.position) if playlist else []
    accounts = await accounts_by_user(db, [m.user_id for m in party.members])

    spotify_lenders: list[Lender] = []
    youtube = False
    for m in party.members:
        linked = {a.provider.value: a for a in accounts.get(m.user_id, [])}
        if "spotify" in m.lent_providers and "spotify" in linked:
            spotify_lenders.append(
                Lender(
                    member_id=m.id,
                    display_name=m.display_name,
                    premium=linked["spotify"].has_premium,
                )
            )
        youtube = youtube or ("youtube" in m.lent_providers and "youtube" in linked)
    # Premium lenders first: the SDK only works with Premium.
    spotify_lenders.sort(key=lambda lender: not lender.premium)

    now = hub.now_playing.get(party.join_code)
    return PlayerOut(
        party_name=party.name,
        queue=[
            QueueItem(
                entry_id=e.id,
                position=e.position,
                title=e.title,
                artists=e.artists,
                duration_ms=e.duration_ms,
                provider=e.provider.value if e.provider else None,
                provider_track_id=e.provider_track_id,
                lender_member_id=e.lender_member_id,
                alternates=e.alternates,
            )
            for e in entries
            if not e.vetoed
        ],
        spotify_lenders=spotify_lenders,
        youtube_available=youtube,
        audius_app_name=get_settings().audius_app_name if get_settings().feature_audius else None,
        now_playing=NowPlaying(**now) if now else None,
    )


class TokenIn(BaseModel):
    member_id: str


class TokenOut(BaseModel):
    access_token: str
    expires_at: datetime


@router.post("/{code}/player/token")
async def spotify_token(code: str, body: TokenIn, db: DB, http: HTTP, user: MaybeUser) -> TokenOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
    except PartyError as e:
        raise _error(e) from e
    member = next((m for m in party.members if m.id == body.member_id), None)
    if member is None or "spotify" not in member.lent_providers:
        raise HTTPException(403, "That member isn't lending Spotify to this party")
    try:
        creds = await get_credentials(db, http, member.user_id, ProviderEnum.spotify)
        account = await get_account(db, member.user_id, ProviderEnum.spotify)
    except AccountNotLinked as e:
        raise HTTPException(409, "That member's Spotify isn't connected") from e
    except AdapterError as e:
        raise HTTPException(401, "That member's Spotify session expired") from e
    expires = account.access_expires_at or datetime.now(UTC)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)
    return TokenOut(access_token=creds.access_token, expires_at=expires)


class NowPlayingIn(BaseModel):
    entry_id: str | None
    status: Literal["playing", "paused", "stopped"]
    provider: Literal["spotify", "youtube", "audius"] | None = None
    position_ms: int = Field(0, ge=0)


@router.put("/{code}/player/now-playing")
async def report_now_playing(code: str, body: NowPlayingIn, db: DB, user: MaybeUser) -> NowPlaying:
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
    except PartyError as e:
        raise _error(e) from e
    state = NowPlaying(
        entry_id=body.entry_id,
        status=body.status,
        provider=body.provider,
        position_ms=body.position_ms,
        updated_at=time.time(),
    )
    hub.now_playing[party.join_code] = state.model_dump()
    new_status = PartyStatus.playing if body.status != "stopped" else PartyStatus.ready
    if party.status != new_status and party.status != PartyStatus.lobby:
        party.status = new_status
        await db.commit()
    await hub.publish(normalize_code(code), {"type": "now_playing"})
    return state


class IssueIn(BaseModel):
    member_id: str
    provider: Literal["spotify", "youtube"]
    kind: Literal["account_error", "auth_error"]


@router.post("/{code}/player/issue", status_code=204)
async def report_issue(code: str, body: IssueIn, db: DB, user: MaybeUser) -> None:
    """The SDK said this lender can't play (no Premium) or their token is bad."""
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
    except PartyError as e:
        raise _error(e) from e
    member = next((m for m in party.members if m.id == body.member_id), None)
    if member is None:
        raise HTTPException(404, "No such member")
    if body.kind == "account_error":
        try:
            account = await get_account(db, member.user_id, ProviderEnum(body.provider))
        except AccountNotLinked:
            return
        # Spotify no longer reports Premium via the API; the SDK just told us.
        account.has_premium = False
        await db.commit()
    await hub.publish(normalize_code(code), {"type": "party_updated"})
