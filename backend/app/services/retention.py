"""Keep data from session-only services for the life of a party, no longer.

Audius's API terms allow only "session-based caching": cached content or consumer data
must become unavailable when the session ends. For Vibe Tribe a session is a party, so
when a party ends, or is older than SESSION_TTL, its Audius songs are removed:
contributions from Audius are deleted, master entries playing through Audius are
dropped, and Audius ids are stripped from the rest.

SoundCloud data is never stored at all (discovery results live only in memory).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import CursorResult, delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import (
    Contribution,
    MasterEntry,
    MasterPlaylist,
    Party,
    PartyMember,
    PartyStatus,
    ProviderEnum,
)
from app.db.session import get_sessionmaker
from app.services.privacy import expire_parties

SESSION_TTL = timedelta(hours=24)
SWEEP_EVERY = timedelta(hours=1)
SESSION_ONLY = (ProviderEnum.audius,)

log = logging.getLogger(__name__)


async def purge_session_data(db: AsyncSession, now: datetime | None = None) -> int:
    """Remove session-only provider data from ended/expired parties. Returns rows touched."""
    now = now or datetime.now(UTC)
    expired = select(Party.id).where(
        or_(Party.status == PartyStatus.ended, Party.created_at < now - SESSION_TTL)
    )
    members = select(PartyMember.id).where(PartyMember.party_id.in_(expired))
    res: CursorResult[tuple[()]] = await db.execute(  # type: ignore[assignment]
        delete(Contribution).where(
            Contribution.member_id.in_(members), Contribution.provider.in_(SESSION_ONLY)
        )
    )
    touched = res.rowcount or 0

    playlists = select(MasterPlaylist.id).where(MasterPlaylist.party_id.in_(expired))
    res = await db.execute(  # type: ignore[assignment]
        delete(MasterEntry).where(
            MasterEntry.playlist_id.in_(playlists), MasterEntry.provider.in_(SESSION_ONLY)
        )
    )
    touched += res.rowcount or 0
    names = {p.value for p in SESSION_ONLY}
    rest = await db.scalars(select(MasterEntry).where(MasterEntry.playlist_id.in_(playlists)))
    for entry in rest:
        if names & entry.alternates.keys():
            entry.alternates = {k: v for k, v in entry.alternates.items() if k not in names}
            touched += 1
    await db.commit()
    return touched


async def sweep_forever() -> None:
    """Background task started by the app lifespan."""
    while True:
        with contextlib.suppress(Exception):
            async with get_sessionmaker()() as db:
                s = get_settings()
                ended, deleted = await expire_parties(
                    db, max_days=s.party_max_days, retention_days=s.party_retention_days
                )
                n = await purge_session_data(db)
                if n or ended or deleted:
                    log.info(
                        "retention: ended %d parties, deleted %d, removed %d session-only rows",
                        ended,
                        deleted,
                        n,
                    )
        await asyncio.sleep(SWEEP_EVERY.total_seconds())
