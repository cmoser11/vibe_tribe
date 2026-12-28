"""People's data rights and data lifecycle: export, account deletion, ending parties,
and deleting old parties.

What we hold about someone: their name, linked service accounts (encrypted tokens),
party memberships and the songs they added, a matchmaking profile if they opted in,
and invites. Export returns all of it except the tokens; deletion removes all of it.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Contribution,
    InviteStatus,
    MasterEntry,
    MasterPlaylist,
    Party,
    PartyInvite,
    PartyMember,
    PartyStatus,
    ProviderEnum,
    ServiceAccount,
    TasteProfile,
    User,
)
from app.security.crypto import get_cipher

GOOGLE_REVOKE_URL = "https://oauth2.googleapis.com/revoke"
log = logging.getLogger(__name__)


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() if dt else None


async def export_user(db: AsyncSession, user: User) -> dict[str, Any]:
    accounts = (
        await db.scalars(select(ServiceAccount).where(ServiceAccount.user_id == user.id))
    ).all()
    members = (await db.scalars(select(PartyMember).where(PartyMember.user_id == user.id))).all()
    parties = []
    for m in members:
        party = await db.get(Party, m.party_id)
        contributions = (
            await db.scalars(select(Contribution).where(Contribution.member_id == m.id))
        ).all()
        parties.append(
            {
                "party": party.name if party else None,
                "code": party.join_code if party else None,
                "role": "host" if party and party.host_id == user.id else "guest",
                "joined_at": _iso(m.joined_at),
                "display_name": m.display_name,
                "lent_services": list(m.lent_providers),
                "contributions": [
                    {
                        "label": c.label,
                        "source": c.source.value,
                        "service": c.provider.value,
                        "added_at": _iso(c.created_at),
                        "songs": [
                            {"title": t.get("title"), "artists": t.get("artists")} for t in c.tracks
                        ],
                    }
                    for c in contributions
                ],
            }
        )
    profile = await db.get(TasteProfile, user.id)
    invites = (
        await db.scalars(
            select(PartyInvite).where(
                or_(PartyInvite.to_user_id == user.id, PartyInvite.from_user_id == user.id)
            )
        )
    ).all()
    return {
        "exported_at": datetime.now(UTC).isoformat(),
        "user": {
            "id": user.id,
            "display_name": user.display_name,
            "email": user.email,
            "guest": user.is_guest,
            "created_at": _iso(user.created_at),
        },
        "linked_services": [
            {
                "service": a.provider.value,
                "account_id": a.provider_user_id,
                "scopes": a.scopes.split(),
                "premium": a.has_premium,
                "linked_at": _iso(a.created_at),
                "tokens": "stored encrypted; not included",
            }
            for a in accounts
        ],
        "parties": parties,
        "matchmaking_profile": (
            {
                "discoverable": profile.discoverable,
                "display_name": profile.display_name,
                "area": profile.area,
                "about": profile.about,
                "taste": profile.taste,
                "hidden_people": len(profile.hidden_user_ids),
                "updated_at": _iso(profile.updated_at),
            }
            if profile
            else None
        ),
        "invites": [
            {
                "direction": "received" if i.to_user_id == user.id else "sent",
                "status": i.status.value,
                "created_at": _iso(i.created_at),
            }
            for i in invites
        ],
    }


async def revoke_provider_access(http: httpx.AsyncClient, account: ServiceAccount) -> None:
    """Best effort: tell the service to drop our grant. Spotify has no revoke endpoint
    (people remove the app at spotify.com/account/apps); Google does."""
    if account.provider is not ProviderEnum.youtube:
        return
    token_enc = account.refresh_token_enc or account.access_token_enc
    if not token_enc:
        return
    try:
        token = get_cipher().decrypt(token_enc)
        await http.post(GOOGLE_REVOKE_URL, data={"token": token}, timeout=5.0)
    except (ValueError, httpx.HTTPError) as e:
        log.warning("couldn't revoke %s access: %s", account.provider.value, type(e).__name__)


async def delete_party(db: AsyncSession, party_id: str) -> None:
    """Delete a party and everything in it (no reliance on database cascades)."""
    members = select(PartyMember.id).where(PartyMember.party_id == party_id)
    playlists = select(MasterPlaylist.id).where(MasterPlaylist.party_id == party_id)
    await db.execute(delete(Contribution).where(Contribution.member_id.in_(members)))
    await db.execute(delete(MasterEntry).where(MasterEntry.playlist_id.in_(playlists)))
    await db.execute(delete(MasterPlaylist).where(MasterPlaylist.party_id == party_id))
    await db.execute(delete(PartyInvite).where(PartyInvite.party_id == party_id))
    await db.execute(delete(PartyMember).where(PartyMember.party_id == party_id))
    await db.execute(delete(Party).where(Party.id == party_id))


async def delete_user(db: AsyncSession, http: httpx.AsyncClient, user: User) -> None:
    accounts = (
        await db.scalars(select(ServiceAccount).where(ServiceAccount.user_id == user.id))
    ).all()
    for a in accounts:
        await revoke_provider_access(http, a)
        await db.delete(a)

    # Hosted parties pass to the longest-standing other member, or are deleted.
    hosted = (await db.scalars(select(Party).where(Party.host_id == user.id))).all()
    for party in hosted:
        heir = await db.scalar(
            select(PartyMember)
            .where(PartyMember.party_id == party.id, PartyMember.user_id != user.id)
            .order_by(PartyMember.joined_at)
            .limit(1)
        )
        if heir is None:
            await delete_party(db, party.id)
        else:
            party.host_id = heir.user_id

    memberships = select(PartyMember.id).where(PartyMember.user_id == user.id)
    await db.execute(delete(Contribution).where(Contribution.member_id.in_(memberships)))
    await db.execute(delete(PartyMember).where(PartyMember.user_id == user.id))
    await db.execute(
        delete(PartyInvite).where(
            or_(PartyInvite.to_user_id == user.id, PartyInvite.from_user_id == user.id)
        )
    )
    await db.execute(delete(TasteProfile).where(TasteProfile.user_id == user.id))
    for p in (await db.scalars(select(TasteProfile))).all():
        if user.id in p.hidden_user_ids:
            p.hidden_user_ids = [u for u in p.hidden_user_ids if u != user.id]
    await db.delete(user)
    await db.commit()


async def end_party(db: AsyncSession, party: Party) -> None:
    """Stop the party: lending ends (no more playback tokens) and session-only data
    becomes eligible for purge right away."""
    party.status = PartyStatus.ended
    await db.execute(
        update(PartyMember).where(PartyMember.party_id == party.id).values(lent_providers=[])
    )
    await db.execute(
        delete(PartyInvite).where(
            PartyInvite.party_id == party.id, PartyInvite.status == InviteStatus.pending
        )
    )
    await db.commit()


async def expire_parties(
    db: AsyncSession, *, max_days: int, retention_days: int, now: datetime | None = None
) -> tuple[int, int]:
    """End parties older than `max_days`; delete those older than `retention_days`."""
    now = now or datetime.now(UTC)
    stale = (
        await db.scalars(
            select(Party).where(
                Party.status != PartyStatus.ended,
                Party.created_at < now - timedelta(days=max_days),
            )
        )
    ).all()
    for party in stale:
        await end_party(db, party)
    old = (
        await db.scalars(
            select(Party.id).where(Party.created_at < now - timedelta(days=retention_days))
        )
    ).all()
    for party_id in old:
        await delete_party(db, party_id)
    await db.commit()
    return len(stale), len(old)
