"""Matchmaking: opt-in taste profiles, people and party matches, invites, listings.

Profiles are built only from songs people chose to add to parties, and only when they
turn matchmaking on. Audius songs are left out: Audius allows session-only storage.
Matching is mutual: only discoverable people can browse people, and hiding someone
hides you from them too.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.taste import (
    Match,
    TasteVector,
    build_vector,
    combine,
    from_json,
    similarity,
    to_json,
)
from app.db.models import (
    Contribution,
    InviteStatus,
    Party,
    PartyInvite,
    PartyMember,
    PartyStatus,
    ProviderEnum,
    TasteProfile,
    User,
)
from app.services.parties import PartyError, dict_to_raw, join_party, load_party

SESSION_ONLY = (ProviderEnum.audius,)
LISTING_MAX_AGE = timedelta(days=14)
MAX_PENDING_INVITES = 30
MIN_SCORE = 0.02  # below this there's nothing in common worth showing


def _now() -> datetime:
    return datetime.now(UTC)


async def user_vector(db: AsyncSession, user_id: str, *, session_data: bool = False) -> TasteVector:
    q = (
        select(Contribution.tracks)
        .join(PartyMember, Contribution.member_id == PartyMember.id)
        .where(PartyMember.user_id == user_id)
    )
    if not session_data:
        q = q.where(Contribution.provider.not_in(SESSION_ONLY))
    tracks = [dict_to_raw(t) for rows in (await db.scalars(q)).all() for t in rows]
    if not session_data:
        tracks = [t for t in tracks if t.provider not in SESSION_ONLY]
    return build_vector(tracks)


async def get_profile(db: AsyncSession, user_id: str) -> TasteProfile | None:
    return await db.get(TasteProfile, user_id)


async def save_profile(
    db: AsyncSession, user: User, *, discoverable: bool, display_name: str, area: str, about: str
) -> TasteProfile:
    profile = await db.get(TasteProfile, user.id)
    if profile is None:
        profile = TasteProfile(user_id=user.id, hidden_user_ids=[])
        db.add(profile)
    profile.discoverable = discoverable
    profile.display_name = (display_name.strip() or user.display_name)[:100]
    profile.area = area.strip()[:80]
    profile.about = about.strip()[:280]
    profile.taste = to_json(await user_vector(db, user.id))
    profile.updated_at = _now()
    await db.commit()
    return profile


async def refresh_profile(db: AsyncSession, user_id: str) -> None:
    """Rebuild after someone adds or removes music (no-op without a profile)."""
    profile = await db.get(TasteProfile, user_id)
    if profile is not None:
        profile.taste = to_json(await user_vector(db, user_id))
        profile.updated_at = _now()
        await db.commit()


async def delete_profile(db: AsyncSession, user_id: str) -> None:
    await db.execute(delete(TasteProfile).where(TasteProfile.user_id == user_id))
    await db.execute(
        delete(PartyInvite).where(
            PartyInvite.to_user_id == user_id, PartyInvite.status == InviteStatus.pending
        )
    )
    await db.commit()


async def hide(db: AsyncSession, me: TasteProfile, other_id: str) -> None:
    if other_id != me.user_id and other_id not in me.hidden_user_ids:
        me.hidden_user_ids = [*me.hidden_user_ids, other_id]
    await db.execute(
        delete(PartyInvite).where(
            PartyInvite.from_user_id == other_id,
            PartyInvite.to_user_id == me.user_id,
            PartyInvite.status == InviteStatus.pending,
        )
    )
    await db.commit()


def _blocked(a: TasteProfile, b: TasteProfile) -> bool:
    return b.user_id in a.hidden_user_ids or a.user_id in b.hidden_user_ids


@dataclass(slots=True)
class PersonMatch:
    profile: TasteProfile
    match: Match
    top_artists: list[str]


def require_discoverable(profile: TasteProfile | None) -> TasteProfile:
    if profile is None or not profile.discoverable:
        raise PartyError(409, "Turn on your matchmaking profile to see people")
    return profile


async def people(db: AsyncSession, me: TasteProfile, limit: int = 30) -> list[PersonMatch]:
    mine = from_json(me.taste)
    if mine.empty:
        return []
    # Fine at early-launch scale; swap for an artist inverted index as it grows.
    others = (
        await db.scalars(
            select(TasteProfile).where(
                TasteProfile.discoverable.is_(True), TasteProfile.user_id != me.user_id
            )
        )
    ).all()
    out = []
    for o in others:
        if _blocked(me, o):
            continue
        theirs = from_json(o.taste)
        m = similarity(mine, theirs)
        if m.score >= MIN_SCORE:
            out.append(PersonMatch(o, m, theirs.top_artists(3)))
    out.sort(key=lambda p: (-p.match.score, p.profile.display_name))
    return out[:limit]


def listing(party: Party) -> dict[str, Any]:
    raw = party.settings.get("listing") if party.settings else None
    return dict(raw) if isinstance(raw, dict) else {}


def is_listed(party: Party) -> bool:
    return (
        bool(listing(party).get("listed"))
        and party.status is not PartyStatus.ended
        and party.created_at.replace(tzinfo=party.created_at.tzinfo or UTC)
        > _now() - LISTING_MAX_AGE
    )


async def set_listing(
    db: AsyncSession, party: Party, *, listed: bool, note: str, area: str
) -> None:
    settings = dict(party.settings or {})
    settings["listing"] = {"listed": listed, "note": note.strip()[:200], "area": area.strip()[:80]}
    party.settings = settings
    await db.commit()


async def party_vector(db: AsyncSession, party: Party) -> TasteVector:
    # A live party may use session data (Audius) for its own fit.
    vectors = []
    for m in party.members:
        tracks = [dict_to_raw(t) for c in m.contributions for t in c.tracks]
        vectors.append(build_vector(tracks))
    return combine(vectors)


@dataclass(slots=True)
class PartyMatch:
    party: Party
    match: Match
    host_name: str


async def parties(db: AsyncSession, user: User, limit: int = 20) -> list[PartyMatch]:
    me = await db.get(TasteProfile, user.id)
    mine = from_json(me.taste) if me else await user_vector(db, user.id)
    candidates = (
        await db.scalars(
            select(Party)
            .where(Party.status != PartyStatus.ended, Party.created_at > _now() - LISTING_MAX_AGE)
            .options(selectinload(Party.members).selectinload(PartyMember.contributions))
        )
    ).all()
    out = []
    for p in candidates:
        if not is_listed(p) or any(m.user_id == user.id for m in p.members):
            continue
        host_profile = await db.get(TasteProfile, p.host_id)
        if me and host_profile and _blocked(me, host_profile):
            continue
        m = similarity(mine, await party_vector(db, p)) if not mine.empty else Match(0.0, (), ())
        host = next((x.display_name for x in p.members if x.user_id == p.host_id), "")
        out.append(PartyMatch(p, m, host))
    out.sort(key=lambda pm: (-pm.match.score, pm.party.name))
    return out[:limit]


async def invite(db: AsyncSession, party: Party, host: User, to_user_id: str) -> PartyInvite:
    if any(m.user_id == to_user_id for m in party.members):
        raise PartyError(409, "They're already in this party")
    if party.status is PartyStatus.ended:
        raise PartyError(409, "This party has ended")
    target = await db.get(TasteProfile, to_user_id)
    mine = await db.get(TasteProfile, host.id)
    if target is None or not target.discoverable or (mine and _blocked(mine, target)):
        raise PartyError(404, "That person isn't available for invites")
    existing = await db.scalar(
        select(PartyInvite).where(
            PartyInvite.party_id == party.id, PartyInvite.to_user_id == to_user_id
        )
    )
    if existing is not None:
        return existing  # don't re-ping someone who declined
    pending = await db.scalars(
        select(PartyInvite.id).where(
            PartyInvite.party_id == party.id, PartyInvite.status == InviteStatus.pending
        )
    )
    if len(pending.all()) >= MAX_PENDING_INVITES:
        raise PartyError(429, f"A party can have at most {MAX_PENDING_INVITES} open invites")
    inv = PartyInvite(party_id=party.id, from_user_id=host.id, to_user_id=to_user_id)
    db.add(inv)
    await db.commit()
    return inv


async def invite_statuses(db: AsyncSession, party_id: str) -> dict[str, str]:
    rows = await db.execute(
        select(PartyInvite.to_user_id, PartyInvite.status).where(PartyInvite.party_id == party_id)
    )
    return {uid: status.value for uid, status in rows.all()}


async def my_invites(db: AsyncSession, user_id: str) -> list[tuple[PartyInvite, Party, str]]:
    rows = (
        await db.execute(
            select(PartyInvite, Party)
            .join(Party, PartyInvite.party_id == Party.id)
            .where(
                PartyInvite.to_user_id == user_id,
                PartyInvite.status == InviteStatus.pending,
                Party.status != PartyStatus.ended,
            )
            .order_by(PartyInvite.created_at.desc())
        )
    ).all()
    out = []
    for inv, party in rows:
        sender = await db.get(User, inv.from_user_id)
        out.append((inv, party, sender.display_name if sender else "Someone"))
    return out


async def answer_invite(db: AsyncSession, user: User, invite_id: str, accept: bool) -> Party:
    inv = await db.get(PartyInvite, invite_id)
    if inv is None or inv.to_user_id != user.id or inv.status is not InviteStatus.pending:
        raise PartyError(404, "Invite not found")
    party = await db.get(Party, inv.party_id)
    if party is None or party.status is PartyStatus.ended:
        raise PartyError(410, "That party has ended")
    inv.status = InviteStatus.accepted if accept else InviteStatus.declined
    await db.commit()
    party = await load_party(db, party.join_code)
    if accept:
        await join_party(db, party, user)
    return party


async def join_listed(db: AsyncSession, user: User, code: str) -> Party:
    party = await load_party(db, code)
    if not is_listed(party):
        raise PartyError(404, "That party isn't open to matches")
    await join_party(db, party, user)
    return party
