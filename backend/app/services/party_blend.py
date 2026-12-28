"""Generate and edit a party's master playlist.

Generation runs in two passes so expensive cross-service lookups only happen for
songs that could make the cut:

  1. Preview blend over everyone's tracks, ignoring playability, with headroom.
  2. For preview songs no lent service can play, find them on a lent service:
     cached track_refs first, then live search (Spotify is cheap; YouTube search
     costs 100 quota units, so it's budgeted per generation). Last, the artist's own
     upload on Audius, which everyone can play without lending anything. Audius
     matches are never written to track_refs (Audius allows session caching only).
  3. Final blend with those refs, keeping only playable songs.
"""

from __future__ import annotations

import contextlib
import math
from collections import defaultdict
from dataclasses import dataclass, replace

import httpx
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.audius import AudiusAdapter
from app.adapters.base import AccountCredentials, AdapterError, ProviderQuotaError, TrackRef
from app.config import get_settings
from app.core.blend import blend
from app.core.models import BlendConfig, CanonicalTrack, MemberInput, Provider, RawTrack
from app.db.models import CanonicalTrack as CanonicalTrackRow
from app.db.models import MasterEntry, MasterPlaylist, Party, PartyStatus, ProviderEnum
from app.db.models import TrackRef as TrackRefRow
from app.services.accounts import AccountNotLinked, get_credentials
from app.services.parties import PartyError, accounts_by_user, dict_to_raw
from app.services.providers import LINKABLE, LinkableProvider, adapter_for

PREVIEW_HEADROOM = 1.5
# Cheapest first. YouTube search is 100 units of a 10,000/day quota.
RESOLVE_ORDER: tuple[LinkableProvider, ...] = ("spotify", "youtube")
RESOLVE_BUDGET: dict[str, int] = {"spotify": 200, "youtube": 30, "audius": 60}
# Providers whose ids we keep on master entries (so the player can fall back to them).
ALTERNATE_PROVIDERS = (*LINKABLE, "audius")


def open_providers() -> frozenset[Provider]:
    return frozenset({"audius"}) if get_settings().feature_audius else frozenset()


@dataclass(frozen=True, slots=True)
class BlendStats:
    resolved: int
    resolve_failed: int
    unplayable_dropped: int
    quota_hit: tuple[str, ...]


async def build_member_inputs(db: AsyncSession, party: Party) -> list[MemberInput]:
    accounts = await accounts_by_user(db, [m.user_id for m in party.members])
    inputs: list[MemberInput] = []
    for m in party.members:
        linked = {a.provider.value: a for a in accounts.get(m.user_id, [])}
        lent = frozenset(p for p in m.lent_providers if p in linked)
        premium = frozenset(p for p in lent if linked[p].has_premium)
        tracks: list[RawTrack] = [dict_to_raw(d) for c in m.contributions for d in c.tracks]
        inputs.append(MemberInput(m.id, tuple(tracks), lent, premium))  # type: ignore[arg-type]
    return inputs


async def _cached_refs(
    db: AsyncSession, canonical_ids: list[str]
) -> dict[str, dict[Provider, str]]:
    if not canonical_ids:
        return {}
    rows = (
        await db.scalars(select(TrackRefRow).where(TrackRefRow.canonical_id.in_(canonical_ids)))
    ).all()
    out: dict[str, dict[Provider, str]] = defaultdict(dict)
    for r in rows:
        out[r.canonical_id][r.provider.value] = r.provider_id
    return out


async def _save_ref(
    db: AsyncSession, track: CanonicalTrack, provider: str, provider_id: str, confidence: float
) -> None:
    await db.merge(
        CanonicalTrackRow(
            id=track.id,
            isrc=track.isrc,
            title=track.title,
            artists=list(track.artists),
            norm_title=track.norm_title,
            norm_primary_artist=track.norm_primary_artist,
            duration_ms=track.duration_ms,
            tags=sorted(track.tags),
        )
    )
    exists = await db.scalar(
        select(TrackRefRow.id).where(
            TrackRefRow.provider == ProviderEnum(provider), TrackRefRow.provider_id == provider_id
        )
    )
    if exists is None:
        db.add(
            TrackRefRow(
                canonical_id=track.id,
                provider=ProviderEnum(provider),
                provider_id=provider_id,
                confidence=confidence,
            )
        )


async def generate_blend(
    db: AsyncSession, http: httpx.AsyncClient, party: Party, cfg: BlendConfig
) -> tuple[MasterPlaylist, BlendStats]:
    inputs = await build_member_inputs(db, party)
    if not any(i.tracks for i in inputs):
        raise PartyError(422, "Nobody has added music yet")
    cfg = replace(cfg, open_providers=cfg.open_providers | open_providers())
    audius = AudiusAdapter(http, get_settings().audius_app_name) if cfg.open_providers else None

    lent: dict[str, list[str]] = defaultdict(list)  # provider -> lender member ids
    for i in inputs:
        for p in i.lent_providers:
            lent[p].append(i.member_id)
    if cfg.require_playable and not lent and not cfg.open_providers:
        raise PartyError(422, "Someone needs to lend a connected Spotify or YouTube account")
    playable_via = set(lent) | set(cfg.open_providers)

    preview = blend(
        inputs,
        replace(cfg, require_playable=False, length=math.ceil(cfg.length * PREVIEW_HEADROOM) + 5),
    )
    needs = [e.track for e in preview.entries if not any(p in e.track.refs for p in playable_via)]
    extra = await _cached_refs(db, [t.id for t in needs])

    # One set of credentials per lent provider: the first lender's.
    member_user = {m.id: m.user_id for m in party.members}
    creds: dict[str, AccountCredentials] = {}
    for provider in RESOLVE_ORDER:
        if provider in lent:
            # A lender whose token was revoked just can't help resolve; keep going.
            with contextlib.suppress(AccountNotLinked, AdapterError):
                creds[provider] = await get_credentials(
                    db, http, member_user[lent[provider][0]], ProviderEnum(provider)
                )

    resolved = failed = 0
    budget = dict(RESOLVE_BUDGET)
    quota_hit: list[str] = []
    for track in needs:
        if any(p in extra.get(track.id, {}) for p in playable_via):
            continue
        order: list[str] = [p for p in RESOLVE_ORDER if p in creds]
        if audius is not None:
            order.append("audius")
        for prov in order:
            if budget[prov] <= 0:
                continue
            budget[prov] -= 1
            ref: TrackRef | None
            try:
                if prov == "audius":
                    assert audius is not None
                    ref = await audius.resolve_track(track)
                else:
                    lp: LinkableProvider = prov  # type: ignore[assignment]
                    ref = await adapter_for(lp, http).resolve_track(creds[prov], track)
            except ProviderQuotaError:
                budget[prov] = 0
                quota_hit.append(prov)
                continue
            except AdapterError:
                continue
            if ref is not None:
                extra.setdefault(track.id, {})[prov] = ref.provider_id  # type: ignore[index]
                if prov != "audius":
                    await _save_ref(db, track, prov, ref.provider_id, ref.confidence)
                resolved += 1
                break
        else:
            failed += 1
    await db.flush()

    final = blend(inputs, cfg, extra_refs=extra)

    await db.execute(delete(MasterPlaylist).where(MasterPlaylist.party_id == party.id))
    playlist = MasterPlaylist(
        party_id=party.id,
        config={"length": cfg.length, "misery_weight": cfg.misery_weight},
    )
    db.add(playlist)
    await db.flush()
    for e in final.entries:
        db.add(
            MasterEntry(
                playlist_id=playlist.id,
                position=e.position,
                canonical_id=e.track.id,
                title=e.track.title,
                artists=list(e.track.artists),
                duration_ms=e.track.duration_ms,
                owner_member_ids=list(e.owners),
                alternates={p: pid for p, pid in e.track.refs.items() if p in ALTERNATE_PROVIDERS},
                provider=ProviderEnum(e.provider) if e.provider else None,
                provider_track_id=e.provider_track_id,
                lender_member_id=e.lender_id,
                score=e.score,
                reason=e.reason[:200],
            )
        )
    party.status = PartyStatus.ready
    await db.commit()
    stats = BlendStats(resolved, failed, final.unplayable_dropped, tuple(quota_hit))
    return playlist, stats


async def edit_blend(
    db: AsyncSession,
    playlist: MasterPlaylist,
    order: list[str] | None,
    veto: dict[str, bool] | None,
) -> None:
    entries = {e.id: e for e in playlist.entries}
    if order is not None:
        if set(order) != set(entries) or len(order) != len(entries):
            raise PartyError(422, "order must list every entry id exactly once")
        for pos, eid in enumerate(order):
            entries[eid].position = pos
    for eid, vetoed in (veto or {}).items():
        if eid not in entries:
            raise PartyError(404, f"Unknown entry {eid}")
        entries[eid].vetoed = vetoed
    await db.commit()
