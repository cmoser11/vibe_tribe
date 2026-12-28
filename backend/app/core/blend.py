"""Build one master playlist that fits a whole party.

Pipeline:
  1. normalise every member's tracks into canonical songs (dedupe across services)
  2. build a taste profile per member (artist + tag weights)
  3. score each song for each member, then combine with a least-misery rule
  4. drop songs nobody present can play
  5. pick songs greedily, forcing a turn for whoever is under-represented
  6. order for flow: crowd favourites first, no back-to-back artist, similar tags adjacent
  7. choose which service and whose account plays each song
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field

from app.core.models import (
    PLAYABLE_PROVIDERS,
    BlendConfig,
    BlendEntry,
    BlendResult,
    CanonicalTrack,
    MemberInput,
    Provider,
)
from app.core.normalize import TrackIndex


@dataclass(slots=True)
class TasteProfile:
    member_id: str
    owned: set[str] = field(default_factory=set)  # canonical track ids
    artist_counts: Counter[str] = field(default_factory=Counter)
    tag_counts: Counter[str] = field(default_factory=Counter)

    @property
    def max_artist_count(self) -> int:
        return max(self.artist_counts.values(), default=0)

    @property
    def tag_norm(self) -> float:
        return math.sqrt(sum(v * v for v in self.tag_counts.values()))


def build_profiles(members: list[MemberInput], index: TrackIndex) -> dict[str, TasteProfile]:
    profiles: dict[str, TasteProfile] = {}
    for m in members:
        p = TasteProfile(m.member_id)
        for raw in m.tracks:
            track = index.add(raw)
            if track.id in p.owned:
                continue
            p.owned.add(track.id)
            for artist in track.norm_artists:
                p.artist_counts[artist] += 1
        profiles[m.member_id] = p
    # Tags are merged across services, so count them only after every track is indexed.
    for p in profiles.values():
        for tid in p.owned:
            p.tag_counts.update(index.tracks[tid].tags)
    return profiles


def member_affinity(track: CanonicalTrack, p: TasteProfile, cfg: BlendConfig) -> float:
    """How much one member is likely to enjoy one song, in [0, 1]."""
    signals: list[tuple[float, float]] = [(cfg.w_owned, 1.0 if track.id in p.owned else 0.0)]

    if p.max_artist_count:
        best = max((p.artist_counts.get(a, 0) for a in track.norm_artists), default=0)
        artist_score = math.log1p(best) / math.log1p(p.max_artist_count)
        signals.append((cfg.w_artist, artist_score))

    if track.tags and p.tag_norm:
        dot = sum(p.tag_counts.get(t, 0) for t in track.tags)
        signals.append((cfg.w_tags, dot / (p.tag_norm * math.sqrt(len(track.tags)))))

    total_weight = sum(w for w, _ in signals)
    return sum(w * s for w, s in signals) / total_weight if total_weight else 0.0


def group_score(affinities: list[float], misery_weight: float) -> float:
    if not affinities:
        return 0.0
    mean = sum(affinities) / len(affinities)
    return (1 - misery_weight) * mean + misery_weight * min(affinities)


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


@dataclass(slots=True)
class _Candidate:
    track: CanonicalTrack
    score: float
    owners: tuple[str, ...]
    playable: tuple[Provider, ...]


def _select(
    candidates: list[_Candidate], member_ids: list[str], cfg: BlendConfig
) -> tuple[list[tuple[_Candidate, str]], Counter[str]]:
    """Greedy pick by score, but give the least-represented member a turn when the
    representation gap exceeds the slack."""
    remaining = sorted(candidates, key=lambda c: (-c.score, c.track.id))
    counts: Counter[str] = Counter({m: 0 for m in member_ids})
    picked: list[tuple[_Candidate, str]] = []

    while remaining and len(picked) < cfg.length:
        # Only members who still have their own songs left can be "owed" a turn.
        eligible = {o for c in remaining for o in c.owners}
        owed = [m for m in member_ids if m in eligible]
        choice: _Candidate | None = None
        reason = "top group score"
        if owed:
            lowest = min(owed, key=lambda m: (counts[m], member_ids.index(m)))
            if max(counts.values()) - counts[lowest] >= cfg.fairness_slack:
                choice = next(c for c in remaining if lowest in c.owners)
                reason = f"fairness turn for {lowest}"
        if choice is None:
            choice = remaining[0]
            if len(choice.owners) > 1:
                reason = f"shared by {len(choice.owners)} members"
        remaining.remove(choice)
        counts.update(choice.owners)
        picked.append((choice, reason))
    return picked, counts


def _sequence(picked: list[tuple[_Candidate, str]]) -> list[tuple[_Candidate, str]]:
    """Open with the most-shared songs, then chain by tag similarity, avoiding repeat artists."""
    if not picked:
        return []
    pool = sorted(picked, key=lambda p: (-len(p[0].owners), -p[0].score, p[0].track.id))
    ordered = [pool.pop(0)]
    while pool:
        prev = ordered[-1][0].track

        def flow(item: tuple[_Candidate, str], prev: CanonicalTrack = prev) -> tuple[int, float]:
            c = item[0]
            same_artist = int(c.track.norm_primary_artist == prev.norm_primary_artist)
            return (same_artist, -(0.6 * _jaccard(c.track.tags, prev.tags) + 0.4 * c.score))

        nxt = min(pool, key=flow)
        pool.remove(nxt)
        ordered.append(nxt)
    return ordered


def _assign_provider(
    cand: _Candidate,
    lenders: dict[Provider, list[str]],
    premium: dict[Provider, set[str]],
    load: Counter[str],
    open_providers: frozenset[Provider] = frozenset(),
) -> tuple[Provider | None, str | None, str | None]:
    """Pick the service + account to play a song: a lender's premium account first, then
    an open service (free, ad-free, no account), then other lenders, spreading load."""
    options: list[tuple[int, int, int, Provider, str]] = []
    for prov in cand.playable:
        rank = PLAYABLE_PROVIDERS.index(prov)
        if prov in open_providers:
            options.append((1, 0, rank, prov, ""))
        for lender in lenders.get(prov, []):
            is_premium = lender in premium.get(prov, set())
            options.append((0 if is_premium else 2, load[lender], rank, prov, lender))
    if not options:
        return None, None, None
    *_, prov, lender = min(options)
    if not lender:
        return prov, cand.track.refs[prov], None
    load[lender] += 1
    return prov, cand.track.refs[prov], lender


def blend(
    members: list[MemberInput],
    cfg: BlendConfig | None = None,
    extra_refs: Mapping[str, Mapping[Provider, str]] | None = None,
) -> BlendResult:
    """extra_refs: canonical id -> {provider: provider track id} found by cross-service
    matching (e.g. the Spotify id for a song a guest only had on YouTube). Canonical ids
    are deterministic for the same input, so ids from an earlier pass line up."""
    cfg = cfg or BlendConfig()
    if not members:
        return BlendResult((), {}, 0, 0)

    index = TrackIndex()
    profiles = build_profiles(members, index)
    for cid, refs in (extra_refs or {}).items():
        if (track := index.tracks.get(cid)) is not None:
            for prov, pid in refs.items():
                track.refs.setdefault(prov, pid)
    member_ids = [m.member_id for m in members]

    lenders: dict[Provider, list[str]] = defaultdict(list)
    premium: dict[Provider, set[str]] = defaultdict(set)
    for m in members:
        for prov in m.lent_providers:
            if prov in PLAYABLE_PROVIDERS:
                lenders[prov].append(m.member_id)
        for prov in m.premium_providers & m.lent_providers:
            premium[prov].add(m.member_id)

    candidates: list[_Candidate] = []
    dropped = 0
    for track in index.tracks.values():
        playable = tuple(
            p
            for p in PLAYABLE_PROVIDERS
            if p in track.refs and (lenders.get(p) or p in cfg.open_providers)
        )
        if cfg.require_playable and not playable:
            dropped += 1
            continue
        affinities = [member_affinity(track, profiles[mid], cfg) for mid in member_ids]
        owners = tuple(mid for mid in member_ids if track.id in profiles[mid].owned)
        candidates.append(
            _Candidate(track, group_score(affinities, cfg.misery_weight), owners, playable)
        )

    picked, counts = _select(candidates, member_ids, cfg)
    ordered = _sequence(picked)

    load: Counter[str] = Counter()
    entries: list[BlendEntry] = []
    for pos, (cand, reason) in enumerate(ordered):
        chosen, prov_id, lender = _assign_provider(cand, lenders, premium, load, cfg.open_providers)
        entries.append(
            BlendEntry(
                position=pos,
                track=cand.track,
                score=round(cand.score, 4),
                owners=cand.owners,
                provider=chosen,
                provider_track_id=prov_id,
                lender_id=lender,
                reason=reason,
            )
        )
    return BlendResult(tuple(entries), dict(counts), len(index.tracks), dropped)
