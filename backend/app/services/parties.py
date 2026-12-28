"""Party lifecycle: create/join, contributions, lending services for playback."""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.models import RawTrack
from app.db.models import (
    Contribution,
    ContributionSource,
    MasterPlaylist,
    Party,
    PartyMember,
    PartyStatus,
    ProviderEnum,
    ServiceAccount,
    User,
)

# No 0/O, 1/I/L: codes get read aloud and typed on phones.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
MAX_TRACKS_PER_CONTRIBUTION = 2000
MAX_MEMBERS = 50


class PartyError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def new_join_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(code: str) -> str:
    return code.strip().upper().replace("-", "").replace(" ", "")


def raw_to_dict(t: RawTrack) -> dict[str, Any]:
    return {
        "title": t.title,
        "artists": list(t.artists),
        "duration_ms": t.duration_ms,
        "isrc": t.isrc,
        "provider": t.provider,
        "provider_id": t.provider_id,
        "tags": list(t.tags),
    }


def dict_to_raw(d: dict[str, Any]) -> RawTrack:
    return RawTrack(
        title=str(d["title"]),
        artists=tuple(d.get("artists") or ()),
        duration_ms=d.get("duration_ms"),
        isrc=d.get("isrc"),
        provider=d.get("provider", "manual"),
        provider_id=d.get("provider_id"),
        tags=tuple(d.get("tags") or ()),
    )


async def create_guest(db: AsyncSession, display_name: str) -> User:
    user = User(display_name=display_name.strip()[:100], is_guest=True)
    db.add(user)
    await db.flush()
    return user


async def load_party(db: AsyncSession, code: str) -> Party:
    party = await db.scalar(
        select(Party)
        .where(Party.join_code == normalize_code(code))
        .options(selectinload(Party.members).selectinload(PartyMember.contributions))
        .execution_options(populate_existing=True)
    )
    if party is None:
        raise PartyError(404, "No party with that code")
    return party


async def latest_blend(db: AsyncSession, party_id: str) -> MasterPlaylist | None:
    playlist: MasterPlaylist | None = await db.scalar(
        select(MasterPlaylist)
        .where(MasterPlaylist.party_id == party_id)
        .order_by(MasterPlaylist.created_at.desc())
        .options(selectinload(MasterPlaylist.entries))
        .execution_options(populate_existing=True)
        .limit(1)
    )
    return playlist


async def accounts_by_user(
    db: AsyncSession, user_ids: list[str]
) -> dict[str, list[ServiceAccount]]:
    rows = (
        await db.scalars(
            select(ServiceAccount).where(
                ServiceAccount.user_id.in_(user_ids), ServiceAccount.access_token_enc.is_not(None)
            )
        )
    ).all()
    out: dict[str, list[ServiceAccount]] = {uid: [] for uid in user_ids}
    for a in rows:
        out[a.user_id].append(a)
    return out


def member_of(party: Party, user_id: str | None) -> PartyMember | None:
    return next((m for m in party.members if m.user_id == user_id), None) if user_id else None


def require_member(party: Party, user_id: str | None) -> PartyMember:
    if (m := member_of(party, user_id)) is None:
        raise PartyError(403, "Join the party first")
    return m


def require_host(party: Party, user_id: str | None) -> PartyMember:
    m = require_member(party, user_id)
    if party.host_id != m.user_id:
        raise PartyError(403, "Only the host can do that")
    return m


def require_open(party: Party) -> None:
    if party.status is PartyStatus.ended:
        raise PartyError(409, "This party has ended")


async def create_party(db: AsyncSession, host: User, name: str) -> Party:
    for _ in range(10):
        code = new_join_code()
        if await db.scalar(select(Party.id).where(Party.join_code == code)) is None:
            break
    else:  # pragma: no cover - 31^6 codes; practically unreachable
        raise PartyError(503, "Couldn't allocate a party code; try again")
    party = Party(join_code=code, name=name.strip()[:120] or "Party", host_id=host.id)
    db.add(party)
    await db.flush()
    db.add(PartyMember(party_id=party.id, user_id=host.id, display_name=host.display_name))
    await db.commit()
    return await load_party(db, code)


async def join_party(db: AsyncSession, party: Party, user: User) -> PartyMember:
    if (existing := member_of(party, user.id)) is not None:
        return existing
    require_open(party)
    if len(party.members) >= MAX_MEMBERS:
        raise PartyError(409, f"Parties are limited to {MAX_MEMBERS} people")
    member = PartyMember(party_id=party.id, user_id=user.id, display_name=user.display_name)
    db.add(member)
    await db.commit()
    return member


async def add_contribution(
    db: AsyncSession,
    member: PartyMember,
    *,
    source: ContributionSource,
    provider: ProviderEnum,
    label: str,
    tracks: list[RawTrack],
    source_ref: str | None = None,
) -> Contribution:
    if not tracks:
        raise PartyError(422, "No songs found to add")
    # Re-adding the same playlist/library replaces it instead of double-counting.
    if source is not ContributionSource.manual:
        for c in list(member.contributions):
            if c.source == source and c.provider == provider and c.source_ref == source_ref:
                await db.delete(c)
    contribution = Contribution(
        member_id=member.id,
        source=source,
        provider=provider,
        source_ref=source_ref,
        label=label[:200],
        tracks=[raw_to_dict(t) for t in tracks[:MAX_TRACKS_PER_CONTRIBUTION]],
    )
    db.add(contribution)
    await db.commit()
    return contribution


async def remove_contribution(db: AsyncSession, member: PartyMember, contribution_id: str) -> None:
    c = next((c for c in member.contributions if c.id == contribution_id), None)
    if c is None:
        raise PartyError(404, "Contribution not found")
    await db.delete(c)
    await db.commit()


async def set_lent_providers(
    db: AsyncSession, member: PartyMember, providers: list[str], linked: set[str]
) -> None:
    missing = set(providers) - linked
    if missing:
        raise PartyError(409, f"Connect {', '.join(sorted(missing))} before lending it")
    member.lent_providers = sorted(set(providers))
    await db.commit()
