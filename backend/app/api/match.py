"""Matchmaking API.

GET    /me/profile                 your matchmaking profile (or the defaults)
PUT    /me/profile                 turn matchmaking on/off, edit name/area/about
DELETE /me/profile                 delete it and its taste summary
GET    /me/parties                 parties you're in (for "invite to…")
GET    /me/invites                 pending party invites
POST   /me/invites/{id}            accept or decline
GET    /match/people?party=CODE    discoverable people ranked by taste
POST   /match/people/{id}/hide     never show them to you, or you to them
GET    /match/parties              listed parties ranked by fit
POST   /match/parties/{code}/join  join a listed party
PUT    /parties/{code}/listing     host: list the party for matches
POST   /parties/{code}/invites     host: invite a matched person
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import DB, CurrentUser
from app.core.taste import from_json
from app.db.models import Party, PartyMember, PartyStatus
from app.realtime.hub import hub
from app.services import matching
from app.services.parties import PartyError, load_party, require_host

router = APIRouter(tags=["match"])


def _err(e: PartyError) -> HTTPException:
    return HTTPException(e.status, e.message)


# --- profile --------------------------------------------------------------------------


class ProfileIn(BaseModel):
    discoverable: bool
    display_name: str = Field("", max_length=100)
    area: str = Field("", max_length=80)
    about: str = Field("", max_length=280)


class ProfileOut(BaseModel):
    exists: bool
    discoverable: bool
    display_name: str
    area: str
    about: str
    song_count: int
    top_artists: list[str]
    top_tags: list[str]
    updated_at: datetime | None


@router.get("/me/profile")
async def get_profile(db: DB, user: CurrentUser) -> ProfileOut:
    p = await matching.get_profile(db, user.id)
    taste = from_json(p.taste) if p else await matching.user_vector(db, user.id)
    return ProfileOut(
        exists=p is not None,
        discoverable=bool(p and p.discoverable),
        display_name=p.display_name if p else user.display_name,
        area=p.area if p else "",
        about=p.about if p else "",
        song_count=taste.songs,
        top_artists=taste.top_artists(8),
        top_tags=taste.top_tags(6),
        updated_at=p.updated_at if p else None,
    )


@router.put("/me/profile")
async def put_profile(body: ProfileIn, db: DB, user: CurrentUser) -> ProfileOut:
    await matching.save_profile(
        db,
        user,
        discoverable=body.discoverable,
        display_name=body.display_name,
        area=body.area,
        about=body.about,
    )
    return await get_profile(db, user)


@router.delete("/me/profile", status_code=204)
async def delete_profile(db: DB, user: CurrentUser) -> None:
    await matching.delete_profile(db, user.id)


class MyPartyOut(BaseModel):
    code: str
    name: str
    status: str
    is_host: bool


@router.get("/me/parties")
async def my_parties(db: DB, user: CurrentUser) -> list[MyPartyOut]:
    rows = (
        await db.scalars(
            select(Party)
            .join(PartyMember, PartyMember.party_id == Party.id)
            .where(PartyMember.user_id == user.id, Party.status != PartyStatus.ended)
            .order_by(Party.created_at.desc())
            .limit(50)
        )
    ).all()
    return [
        MyPartyOut(
            code=p.join_code, name=p.name, status=p.status.value, is_host=p.host_id == user.id
        )
        for p in rows
    ]


# --- people ---------------------------------------------------------------------------


class PersonOut(BaseModel):
    user_id: str
    display_name: str
    area: str
    about: str
    score: float
    shared_artists: list[str]
    shared_tags: list[str]
    top_artists: list[str]
    invite_status: str | None = None  # for ?party=CODE: pending / accepted / declined


@router.get("/match/people")
async def match_people(db: DB, user: CurrentUser, party: str | None = None) -> list[PersonOut]:
    try:
        me = matching.require_discoverable(await matching.get_profile(db, user.id))
        statuses: dict[str, str] = {}
        if party:
            p = await load_party(db, party)
            require_host(p, user.id)
            statuses = await matching.invite_statuses(db, p.id)
    except PartyError as e:
        raise _err(e) from e
    return [
        PersonOut(
            user_id=pm.profile.user_id,
            display_name=pm.profile.display_name,
            area=pm.profile.area,
            about=pm.profile.about,
            score=pm.match.score,
            shared_artists=list(pm.match.shared_artists),
            shared_tags=list(pm.match.shared_tags),
            top_artists=pm.top_artists,
            invite_status=statuses.get(pm.profile.user_id),
        )
        for pm in await matching.people(db, me)
    ]


@router.post("/match/people/{user_id}/hide", status_code=204)
async def hide_person(user_id: str, db: DB, user: CurrentUser) -> None:
    try:
        me = matching.require_discoverable(await matching.get_profile(db, user.id))
    except PartyError as e:
        raise _err(e) from e
    await matching.hide(db, me, user_id)


# --- parties --------------------------------------------------------------------------


class ListingIn(BaseModel):
    listed: bool
    note: str = Field("", max_length=200)  # "Saturday 8pm, rooftop, bring snacks"
    area: str = Field("", max_length=80)


class ListingOut(BaseModel):
    listed: bool
    note: str
    area: str


@router.put("/parties/{code}/listing")
async def put_listing(code: str, body: ListingIn, db: DB, user: CurrentUser) -> ListingOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id)
    except PartyError as e:
        raise _err(e) from e
    await matching.set_listing(db, party, listed=body.listed, note=body.note, area=body.area)
    await hub.publish(party.join_code, {"type": "party_updated"})
    return ListingOut(**{"listed": False, "note": "", "area": ""} | matching.listing(party))


class PartyMatchOut(BaseModel):
    code: str
    name: str
    host_name: str
    note: str
    area: str
    members: int
    score: float
    shared_artists: list[str]
    shared_tags: list[str]


@router.get("/match/parties")
async def match_parties(db: DB, user: CurrentUser) -> list[PartyMatchOut]:
    out = []
    for pm in await matching.parties(db, user):
        lst = matching.listing(pm.party)
        out.append(
            PartyMatchOut(
                code=pm.party.join_code,
                name=pm.party.name,
                host_name=pm.host_name,
                note=str(lst.get("note") or ""),
                area=str(lst.get("area") or ""),
                members=len(pm.party.members),
                score=pm.match.score,
                shared_artists=list(pm.match.shared_artists),
                shared_tags=list(pm.match.shared_tags),
            )
        )
    return out


class JoinedOut(BaseModel):
    code: str


@router.post("/match/parties/{code}/join")
async def join_listed(code: str, db: DB, user: CurrentUser) -> JoinedOut:
    try:
        party = await matching.join_listed(db, user, code)
    except PartyError as e:
        raise _err(e) from e
    await hub.publish(party.join_code, {"type": "party_updated"})
    return JoinedOut(code=party.join_code)


# --- invites --------------------------------------------------------------------------


class InviteIn(BaseModel):
    user_id: str = Field(max_length=36)


class InviteOut(BaseModel):
    id: str
    status: str


@router.post("/parties/{code}/invites", status_code=201)
async def send_invite(code: str, body: InviteIn, db: DB, user: CurrentUser) -> InviteOut:
    try:
        party = await load_party(db, code)
        require_host(party, user.id)
        inv = await matching.invite(db, party, user, body.user_id)
    except PartyError as e:
        raise _err(e) from e
    return InviteOut(id=inv.id, status=inv.status.value)


class MyInviteOut(BaseModel):
    id: str
    party_code: str
    party_name: str
    from_name: str
    note: str
    created_at: datetime


@router.get("/me/invites")
async def my_invites(db: DB, user: CurrentUser) -> list[MyInviteOut]:
    return [
        MyInviteOut(
            id=inv.id,
            party_code=party.join_code,
            party_name=party.name,
            from_name=sender,
            note=str(matching.listing(party).get("note") or ""),
            created_at=inv.created_at,
        )
        for inv, party, sender in await matching.my_invites(db, user.id)
    ]


class AnswerIn(BaseModel):
    accept: bool


@router.post("/me/invites/{invite_id}")
async def answer_invite(invite_id: str, body: AnswerIn, db: DB, user: CurrentUser) -> JoinedOut:
    try:
        party = await matching.answer_invite(db, user, invite_id, body.accept)
    except PartyError as e:
        raise _err(e) from e
    if body.accept:
        await hub.publish(party.join_code, {"type": "party_updated"})
    return JoinedOut(code=party.join_code)
