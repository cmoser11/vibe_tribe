"""Party flow API.

POST   /parties                              create (guests give a display name)
GET    /parties/{code}                       lobby state (+ blend once generated)
POST   /parties/{code}/join                  join (guests give a display name)
POST   /parties/{code}/contributions         add library / playlist / pasted songs
DELETE /parties/{code}/contributions/{id}
PUT    /parties/{code}/me                    choose which services you lend for playback
POST   /parties/{code}/blend                 host: generate the master playlist
PATCH  /parties/{code}/blend                 host: reorder / veto
POST   /parties/{code}/blend/export          save the blend to your own service
POST   /parties/{code}/end                   host: end the party (lending stops)
WS     /parties/{code}/ws                    "party_updated" pings for live lobbies
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.adapters.audius import AudiusAdapter
from app.adapters.base import AdapterError, LibraryOptions, ProviderAuthError, TrackRef
from app.adapters.manual import parse_csv, parse_text
from app.api.deps import DB, HTTP, MaybeUser
from app.config import get_settings
from app.core.models import BlendConfig, RawTrack
from app.db.models import ContributionSource, MasterPlaylist, Party, ProviderEnum, User
from app.realtime.hub import hub
from app.services.accounts import AccountNotLinked, get_credentials
from app.services.matching import listing, refresh_profile
from app.services.parties import (
    PartyError,
    accounts_by_user,
    add_contribution,
    create_guest,
    create_party,
    join_party,
    latest_blend,
    load_party,
    member_of,
    normalize_code,
    remove_contribution,
    require_host,
    require_member,
    require_open,
    set_lent_providers,
)
from app.services.party_blend import edit_blend, generate_blend, open_providers
from app.services.privacy import end_party
from app.services.providers import LinkableProvider, adapter_for
from app.services.retention import purge_session_data

router = APIRouter(prefix="/parties", tags=["parties"])

PROVIDER_LABEL = {"spotify": "Spotify", "youtube": "YouTube"}


def _http_error(e: PartyError) -> HTTPException:
    return HTTPException(e.status, e.message)


async def _user_or_guest(request: Request, db: DB, user: User | None, name: str | None) -> User:
    if user is not None:
        return user
    if not name or not name.strip():
        raise HTTPException(422, "display_name is required when you're not signed in")
    guest = await create_guest(db, name)
    request.session["user_id"] = guest.id
    return guest


async def _notify(code: str) -> None:
    await hub.publish(normalize_code(code), {"type": "party_updated"})


# --- response models ----------------------------------------------------------------


class ContributionOut(BaseModel):
    id: str
    source: str
    provider: str
    label: str
    track_count: int


class MemberOut(BaseModel):
    id: str
    display_name: str
    is_host: bool
    is_guest: bool
    linked_providers: list[str]
    lent_providers: list[str]
    premium_providers: list[str]
    contributions: list[ContributionOut]
    track_count: int


class EntryOut(BaseModel):
    id: str
    position: int
    title: str
    artists: list[str]
    duration_ms: int | None
    owners: list[str]  # member ids
    provider: str | None
    provider_track_id: str | None
    lender_member_id: str | None
    alternates: dict[str, str]
    score: float
    reason: str
    vetoed: bool


class BlendOut(BaseModel):
    id: str
    created_at: datetime
    length: int
    entries: list[EntryOut]


class MeOut(BaseModel):
    member_id: str
    is_host: bool


class NowPlayingOut(BaseModel):
    entry_id: str | None
    status: str
    provider: str | None = None


class ListingOut(BaseModel):
    listed: bool = False
    note: str = ""
    area: str = ""


class PartyOut(BaseModel):
    id: str
    code: str
    name: str
    status: str
    host_member_id: str
    me: MeOut | None
    members: list[MemberOut]
    blend: BlendOut | None
    listeners: int
    # Host-set matchmaking listing: {listed, note, area}.
    listing: ListingOut | None = None
    # Services anyone can play without lending an account (e.g. "audius").
    open_providers: list[str] = []
    now_playing: NowPlayingOut | None = None


def _blend_out(playlist: MasterPlaylist | None) -> BlendOut | None:
    if playlist is None:
        return None
    entries = sorted(playlist.entries, key=lambda e: e.position)
    return BlendOut(
        id=playlist.id,
        created_at=playlist.created_at,
        length=int(str(playlist.config.get("length", len(entries)))),
        entries=[
            EntryOut(
                id=e.id,
                position=e.position,
                title=e.title,
                artists=e.artists,
                duration_ms=e.duration_ms,
                owners=e.owner_member_ids,
                provider=e.provider.value if e.provider else None,
                provider_track_id=e.provider_track_id,
                lender_member_id=e.lender_member_id,
                alternates=e.alternates,
                score=e.score,
                reason=e.reason,
                vetoed=e.vetoed,
            )
            for e in entries
        ],
    )


async def _party_out(db: DB, party: Party, user: User | None) -> PartyOut:
    accounts = await accounts_by_user(db, [m.user_id for m in party.members])
    users = {m.user_id: await db.get(User, m.user_id) for m in party.members}
    host = next(m for m in party.members if m.user_id == party.host_id)
    me = member_of(party, user.id if user else None)
    members = []
    for m in party.members:
        accts = accounts.get(m.user_id, [])
        linked = sorted(a.provider.value for a in accts)
        u = users.get(m.user_id)
        members.append(
            MemberOut(
                id=m.id,
                display_name=m.display_name,
                is_host=m.user_id == party.host_id,
                is_guest=bool(u and u.is_guest),
                linked_providers=linked,
                lent_providers=[p for p in m.lent_providers if p in linked],
                premium_providers=sorted(a.provider.value for a in accts if a.has_premium),
                contributions=[
                    ContributionOut(
                        id=c.id,
                        source=c.source.value,
                        provider=c.provider.value,
                        label=c.label,
                        track_count=len(c.tracks),
                    )
                    for c in m.contributions
                ],
                track_count=sum(len(c.tracks) for c in m.contributions),
            )
        )
    return PartyOut(
        id=party.id,
        code=party.join_code,
        name=party.name,
        status=party.status.value,
        host_member_id=host.id,
        me=MeOut(member_id=me.id, is_host=me.user_id == party.host_id) if me else None,
        members=members,
        blend=_blend_out(await latest_blend(db, party.id)),
        listeners=hub.listeners(party.join_code),
        open_providers=sorted(open_providers()),
        listing=ListingOut.model_validate(listing(party)),
        now_playing=_now_playing(party.join_code),
    )


def _now_playing(code: str) -> NowPlayingOut | None:
    state = hub.now_playing.get(code)
    if not state:
        return None
    return NowPlayingOut(
        entry_id=state.get("entry_id"), status=str(state["status"]), provider=state.get("provider")
    )


# --- lifecycle ----------------------------------------------------------------------


class CreateIn(BaseModel):
    name: str = Field("Party", max_length=120)
    display_name: str | None = Field(None, max_length=100)


@router.post("", status_code=201)
async def create(body: CreateIn, request: Request, db: DB, user: MaybeUser) -> PartyOut:
    host = await _user_or_guest(request, db, user, body.display_name)
    party = await create_party(db, host, body.name)
    return await _party_out(db, party, host)


@router.get("/{code}")
async def get(code: str, db: DB, user: MaybeUser) -> PartyOut:
    try:
        party = await load_party(db, code)
    except PartyError as e:
        raise _http_error(e) from e
    return await _party_out(db, party, user)


class JoinIn(BaseModel):
    display_name: str | None = Field(None, max_length=100)


@router.post("/{code}/join")
async def join(code: str, body: JoinIn, request: Request, db: DB, user: MaybeUser) -> PartyOut:
    try:
        party = await load_party(db, code)
        joiner = await _user_or_guest(request, db, user, body.display_name)
        await join_party(db, party, joiner)
        party = await load_party(db, code)
    except PartyError as e:
        raise _http_error(e) from e
    await _notify(code)
    return await _party_out(db, party, joiner)


# --- contributions ------------------------------------------------------------------


class ContributeIn(BaseModel):
    source: Literal["library", "playlist", "manual"]
    provider: LinkableProvider | Literal["audius"] | None = None
    # Audius needs no sign-in: name the public profile instead.
    audius_user_id: str | None = Field(None, max_length=32)
    audius_handle: str | None = Field(None, max_length=64)
    playlist_id: str | None = None
    playlist_name: str | None = Field(None, max_length=200)
    text: str | None = Field(None, max_length=200_000)
    csv: str | None = Field(None, max_length=2_000_000)


class ContributeOut(BaseModel):
    contribution: ContributionOut
    rejected_lines: list[str]


@router.post("/{code}/contributions", status_code=201)
async def contribute(
    code: str, body: ContributeIn, db: DB, http: HTTP, user: MaybeUser
) -> ContributeOut:
    try:
        party = await load_party(db, code)
        member = require_member(party, user.id if user else None)
        require_open(party)
    except PartyError as e:
        raise _http_error(e) from e
    assert user is not None

    rejected: list[str] = []
    tracks: list[RawTrack]
    if body.source == "manual":
        tracks = []
        if body.text:
            parsed, bad = parse_text(body.text)
            tracks += parsed
            rejected += bad
        if body.csv:
            parsed, bad = parse_csv(body.csv)
            tracks += parsed
            rejected += bad
        provider = ProviderEnum.manual
        label = "Pasted songs"
        source_ref = None
    elif body.provider == "audius":
        if not get_settings().feature_audius:
            raise HTTPException(404, "Audius is turned off")
        audius = AudiusAdapter(http, get_settings().audius_app_name)
        who = f"@{body.audius_handle}" if body.audius_handle else "Audius"
        try:
            if body.source == "library":
                if not body.audius_user_id:
                    raise HTTPException(422, "audius_user_id is required")
                tracks = await audius.get_library(body.audius_user_id)
                label = f"Audius · {who}"
                source_ref = body.audius_user_id
            else:
                if not body.playlist_id:
                    raise HTTPException(422, "playlist_id is required")
                tracks = await audius.get_playlist_tracks(body.playlist_id)
                label = body.playlist_name or f"Audius playlist by {who}"
                source_ref = body.playlist_id
        except AdapterError as e:
            raise HTTPException(502, str(e)) from e
        provider = ProviderEnum.audius
    else:
        if body.provider is None:
            raise HTTPException(422, "provider is required for library/playlist")
        if body.source == "playlist" and not body.playlist_id:
            raise HTTPException(422, "playlist_id is required")
        name = PROVIDER_LABEL[body.provider]
        try:
            creds = await get_credentials(db, http, user.id, ProviderEnum(body.provider))
            adapter = adapter_for(body.provider, http)
            if body.source == "library":
                tracks = await adapter.get_library(creds, LibraryOptions(limit=500))
                label = f"{name} library"
                source_ref = None
            else:
                assert body.playlist_id is not None
                tracks = await adapter.get_playlist_tracks(creds, body.playlist_id)
                label = body.playlist_name or f"{name} playlist"
                source_ref = body.playlist_id
        except AccountNotLinked as e:
            raise HTTPException(409, f"Connect {name} first") from e
        except ProviderAuthError as e:
            raise HTTPException(401, f"{name} session expired; reconnect {name}") from e
        except AdapterError as e:
            raise HTTPException(502, str(e)) from e
        provider = ProviderEnum(body.provider)

    try:
        c = await add_contribution(
            db,
            member,
            source=ContributionSource(body.source),
            provider=provider,
            label=label,
            tracks=tracks,
            source_ref=source_ref,
        )
    except PartyError as e:
        raise _http_error(e) from e
    await refresh_profile(db, member.user_id)
    await _notify(code)
    return ContributeOut(
        contribution=ContributionOut(
            id=c.id,
            source=c.source.value,
            provider=c.provider.value,
            label=c.label,
            track_count=len(c.tracks),
        ),
        rejected_lines=rejected,
    )


@router.delete("/{code}/contributions/{contribution_id}", status_code=204)
async def uncontribute(code: str, contribution_id: str, db: DB, user: MaybeUser) -> None:
    try:
        party = await load_party(db, code)
        member = require_member(party, user.id if user else None)
        await remove_contribution(db, member, contribution_id)
    except PartyError as e:
        raise _http_error(e) from e
    await refresh_profile(db, member.user_id)
    await _notify(code)


class MePatch(BaseModel):
    lent_providers: list[LinkableProvider]


@router.put("/{code}/me")
async def update_me(code: str, body: MePatch, db: DB, user: MaybeUser) -> PartyOut:
    try:
        party = await load_party(db, code)
        member = require_member(party, user.id if user else None)
        require_open(party)
        accounts = await accounts_by_user(db, [member.user_id])
        linked = {a.provider.value for a in accounts[member.user_id]}
        await set_lent_providers(db, member, list(body.lent_providers), linked)
        party = await load_party(db, code)
    except PartyError as e:
        raise _http_error(e) from e
    await _notify(code)
    return await _party_out(db, party, user)


# --- blend --------------------------------------------------------------------------


class BlendIn(BaseModel):
    length: int = Field(40, ge=5, le=300)
    misery_weight: float = Field(0.5, ge=0, le=1)
    # Off = build the playlist even if nobody lends playback (for export-only parties).
    require_playable: bool = True


class BlendStatsOut(BaseModel):
    resolved: int
    resolve_failed: int
    unplayable_dropped: int
    quota_hit: list[str]


class BlendResultOut(BaseModel):
    party: PartyOut
    stats: BlendStatsOut


@router.post("/{code}/blend")
async def make_blend(
    code: str, body: BlendIn, db: DB, http: HTTP, user: MaybeUser
) -> BlendResultOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
        require_open(party)
        _, stats = await generate_blend(
            db,
            http,
            party,
            BlendConfig(
                length=body.length,
                misery_weight=body.misery_weight,
                require_playable=body.require_playable,
            ),
        )
        party = await load_party(db, code)
    except PartyError as e:
        raise _http_error(e) from e
    await _notify(code)
    return BlendResultOut(
        party=await _party_out(db, party, user),
        stats=BlendStatsOut(
            resolved=stats.resolved,
            resolve_failed=stats.resolve_failed,
            unplayable_dropped=stats.unplayable_dropped,
            quota_hit=list(stats.quota_hit),
        ),
    )


class BlendPatch(BaseModel):
    order: list[str] | None = None  # every entry id, in the new order
    veto: dict[str, bool] | None = None  # entry id -> vetoed


@router.patch("/{code}/blend")
async def patch_blend(code: str, body: BlendPatch, db: DB, user: MaybeUser) -> PartyOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
        playlist = await latest_blend(db, party.id)
        if playlist is None:
            raise PartyError(404, "Generate a blend first")
        await edit_blend(db, playlist, body.order, body.veto)
    except PartyError as e:
        raise _http_error(e) from e
    await _notify(code)
    return await _party_out(db, party, user)


class ExportIn(BaseModel):
    provider: LinkableProvider
    name: str | None = Field(None, max_length=100)


class ExportOut(BaseModel):
    playlist_id: str
    url: str
    exported: int
    skipped: int  # songs with no known id on that service


EXPORT_URLS = {
    "spotify": "https://open.spotify.com/playlist/{id}",
    "youtube": "https://music.youtube.com/playlist?list={id}",
}


@router.post("/{code}/blend/export")
async def export_blend(code: str, body: ExportIn, db: DB, http: HTTP, user: MaybeUser) -> ExportOut:
    try:
        party = await load_party(db, code)
        require_member(party, user.id if user else None)
        playlist = await latest_blend(db, party.id)
        if playlist is None:
            raise PartyError(404, "Generate a blend first")
    except PartyError as e:
        raise _http_error(e) from e
    assert user is not None
    entries = [e for e in sorted(playlist.entries, key=lambda e: e.position) if not e.vetoed]
    refs = [
        TrackRef(body.provider, e.alternates[body.provider], 1.0, "search")
        for e in entries
        if body.provider in e.alternates
    ]
    if not refs:
        raise HTTPException(422, f"No songs in this blend are known on {body.provider}")
    name = PROVIDER_LABEL[body.provider]
    try:
        creds = await get_credentials(db, http, user.id, ProviderEnum(body.provider))
        pid = await adapter_for(body.provider, http).export_playlist(
            creds, body.name or f"{party.name} · Vibe Tribe", refs
        )
    except AccountNotLinked as e:
        raise HTTPException(409, f"Connect {name} first") from e
    except ProviderAuthError as e:
        raise HTTPException(401, f"{name} session expired; reconnect {name}") from e
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e
    return ExportOut(
        playlist_id=pid,
        url=EXPORT_URLS[body.provider].format(id=pid),
        exported=len(refs),
        skipped=len(entries) - len(refs),
    )


# --- realtime -----------------------------------------------------------------------


@router.post("/{code}/end")
async def end(code: str, db: DB, user: MaybeUser) -> PartyOut:
    """Host: end the party. Lending stops and session-only data is purged."""
    try:
        party = await load_party(db, code)
        require_host(party, user.id if user else None)
    except PartyError as e:
        raise _http_error(e) from e
    await end_party(db, party)
    await purge_session_data(db)
    await _notify(code)
    return await _party_out(db, await load_party(db, code), user)


@router.websocket("/{code}/ws")
async def party_socket(ws: WebSocket, code: str) -> None:
    key = normalize_code(code)
    await hub.connect(key, ws)
    await hub.publish(key, {"type": "presence"})
    try:
        while True:
            await ws.receive_text()  # clients send pings; we only push
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(key, ws)
        await hub.publish(key, {"type": "presence"})
