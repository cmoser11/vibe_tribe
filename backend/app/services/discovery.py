"""Discover: suggest new music from open catalogues that fits the whole party.

Audius suggestions can be added to the party (they play for everyone, no account).
SoundCloud suggestions are shown separately and play only in SoundCloud's own player;
its API terms forbid mixing it into the party playlist or storing its content.
Results are cached in memory for a few minutes per party (session-only, never in the DB).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Literal

import httpx

from app.adapters.audius import AudiusAdapter, AudiusTrack
from app.adapters.base import AdapterError
from app.adapters.lastfm import LastFm
from app.adapters.soundcloud import SoundCloud, SoundCloudTrack
from app.config import get_settings
from app.core.discovery import Candidate, GroupTaste, group_taste, rank
from app.core.models import MemberInput
from app.core.normalize import artist_key

Source = Literal["audius", "soundcloud"]
CACHE_TTL_S = 600
CONCURRENCY = 8
JOB_TIMEOUT_S = 6.0


@dataclass(slots=True)
class Discovery:
    source: Source
    seed_artists: list[str]
    seed_tags: list[str]
    suggestions: list[Candidate]
    note: str | None = None


_cache: dict[tuple[str, Source, int], tuple[float, Discovery]] = {}


def _signature(members: list[MemberInput]) -> int:
    return hash(tuple((m.member_id, len(m.tracks)) for m in members))


def _human(tracks: list[AudiusTrack]) -> list[AudiusTrack]:
    """Discover is for artists: leave out tracks Audius labels AI-generated."""
    return [t for t in tracks if not t.ai_generated]


def _from_audius(t: AudiusTrack, reason: str, weight: float, kind: str = "") -> Candidate:
    return Candidate(
        kind=kind,
        provider="audius",
        id=t.raw.provider_id or "",
        title=t.raw.title,
        artists=t.raw.artists,
        reason=reason,
        seed_weight=weight,
        duration_ms=t.raw.duration_ms,
        genre=t.genre,
        tags=t.raw.tags,
        artwork_url=t.artwork_url,
        permalink_url=t.permalink_url,
    )


def _from_soundcloud(t: SoundCloudTrack, reason: str, weight: float, kind: str = "") -> Candidate:
    return Candidate(
        kind=kind,
        provider="soundcloud",
        id=t.id,
        title=t.title,
        artists=(t.artist,) if t.artist else (),
        reason=reason,
        seed_weight=weight,
        duration_ms=t.duration_ms,
        genre=t.genre,
        tags=t.tags,
        artwork_url=t.artwork_url,
        permalink_url=t.permalink_url,
    )


def _by_artist(tracks: list[AudiusTrack], name: str) -> list[AudiusTrack]:
    key = artist_key(name)
    return [t for t in tracks if key and key in {artist_key(a) for a in t.raw.artists}]


async def _gather(jobs: list[Callable[[], Awaitable[list[Candidate]]]]) -> list[Candidate]:
    sem = asyncio.Semaphore(CONCURRENCY)

    async def run(job: Callable[[], Awaitable[list[Candidate]]]) -> list[Candidate]:
        async with sem:
            try:
                return await asyncio.wait_for(job(), JOB_TIMEOUT_S)
            except (AdapterError, TimeoutError):
                return []

    results = await asyncio.gather(*(run(j) for j in jobs))
    return [c for batch in results for c in batch]


async def _similar(http: httpx.AsyncClient, taste: GroupTaste) -> list[tuple[str, str, float]]:
    """(similar artist, because of, weight) via Last.fm, if configured."""
    key = get_settings().lastfm_api_key
    if not key:
        return []
    lfm = LastFm(http, key)
    known = {artist_key(a) for a, _, _ in taste.artists}
    out: list[tuple[str, str, float]] = []
    for name, weight, _ in taste.artists[:3]:
        for sim, match in await lfm.similar_artists(name, limit=4):
            if artist_key(sim) not in known:
                out.append((sim, name, weight * match))
    return out[:8]


async def _audius(http: httpx.AsyncClient, taste: GroupTaste) -> list[Candidate]:
    s = get_settings()
    audius = AudiusAdapter(http, s.audius_app_name)
    jobs: list[Callable[[], Awaitable[list[Candidate]]]] = []

    for tid in taste.audius_ids[:3]:

        async def related(tid: str = tid) -> list[Candidate]:
            return [_from_audius(t, "Related to a song the group brought", 0.8, "related")
                    for t in _human(await audius.related(tid, limit=8))]  # fmt: skip

        jobs.append(related)

    for name, weight, n in taste.artists[:4]:

        async def own_uploads(
            name: str = name, weight: float = weight, n: int = n
        ) -> list[Candidate]:
            who = "the group" if n > 1 else "someone here"
            found = _human(_by_artist(await audius.search(name, limit=8), name))
            return [_from_audius(t, f"{name} (loved by {who}) is on Audius", 0.9 * weight, "artist")
                    for t in found]  # fmt: skip

        jobs.append(own_uploads)

    for sim, because, weight in await _similar(http, taste):

        async def similar(
            sim: str = sim, because: str = because, w: float = weight
        ) -> list[Candidate]:
            found = _human(_by_artist(await audius.search(sim, limit=5), sim))
            return [_from_audius(t, f"Similar to {because}", 0.75 * w, "similar") for t in found]

        jobs.append(similar)

    tag_top = max(taste.tags.values(), default=0) or 1
    for tag in taste.top_tags(3):

        async def by_tag(tag: str = tag) -> list[Candidate]:
            w = 0.5 * taste.tags[tag] / tag_top
            return [_from_audius(t, f"Matches the group's #{tag}", w, "tag")
                    for t in _human(await audius.search(tag, limit=8))]  # fmt: skip

        jobs.append(by_tag)

    for genre in taste.genres(2):

        async def trending(genre: str = genre) -> list[Candidate]:
            return [_from_audius(t, f"Trending in {genre} on Audius", 0.4, "trending")
                    for t in _human(await audius.trending(genre=genre, limit=10))]  # fmt: skip

        jobs.append(trending)

    if not jobs:  # nobody's added music yet: show what's hot

        async def hot() -> list[Candidate]:
            return [
                _from_audius(t, "Trending on Audius", 0.3)
                for t in _human(await audius.trending(limit=24))
            ]

        jobs.append(hot)
    return await _gather(jobs)


async def _soundcloud(http: httpx.AsyncClient, taste: GroupTaste) -> list[Candidate]:
    s = get_settings()
    sc = SoundCloud(http, s.soundcloud_client_id, s.soundcloud_client_secret)
    jobs: list[Callable[[], Awaitable[list[Candidate]]]] = []
    for name, weight, _ in taste.artists[:3]:

        async def artist(name: str = name, weight: float = weight) -> list[Candidate]:
            key = artist_key(name)
            found = [
                t for t in await sc.search(name, limit=8) if key and key == artist_key(t.artist)
            ]
            return [
                _from_soundcloud(t, f"{name} on SoundCloud", 0.9 * weight, "artist") for t in found
            ]

        jobs.append(artist)
    for sim, because, weight in await _similar(http, taste):

        async def similar(
            sim: str = sim, because: str = because, w: float = weight
        ) -> list[Candidate]:
            key = artist_key(sim)
            found = [t for t in await sc.search(sim, limit=5) if key == artist_key(t.artist)]
            return [
                _from_soundcloud(t, f"Similar to {because}", 0.75 * w, "similar") for t in found
            ]

        jobs.append(similar)
    tag_top = max(taste.tags.values(), default=0) or 1
    for tag in taste.top_tags(4):

        async def by_tag(tag: str = tag) -> list[Candidate]:
            w = 0.5 * taste.tags[tag] / tag_top
            return [_from_soundcloud(t, f"Matches the group's #{tag}", w, "tag")
                    for t in await sc.search(tag, limit=10)]  # fmt: skip

        jobs.append(by_tag)
    return await _gather(jobs)


async def discover(
    http: httpx.AsyncClient,
    party_code: str,
    members: list[MemberInput],
    source: Source,
    refresh: bool = False,
) -> Discovery:
    s = get_settings()
    key = (party_code, source, _signature(members))
    hit = _cache.get(key)
    if hit and not refresh and time.monotonic() - hit[0] < CACHE_TTL_S:
        return hit[1]

    taste = group_taste(members)
    seed_artists = [a for a, _, _ in taste.artists[:4]]
    seed_tags = taste.top_tags(4)
    if source == "audius":
        if not s.feature_audius:
            return Discovery(source, seed_artists, seed_tags, [], "Audius is turned off")
        found = await _audius(http, taste)
        note = None
    else:
        if not s.feature_soundcloud:
            return Discovery(
                source, seed_artists, seed_tags, [], "SoundCloud isn't connected to this app yet"
            )
        if not taste.artists and not taste.tags:
            return Discovery(source, [], [], [], "Add some music first")
        found = await _soundcloud(http, taste)
        note = "Plays in SoundCloud's player only; SoundCloud songs can't join the party mix."

    result = Discovery(source, seed_artists, seed_tags, rank(found, taste), note)
    _cache[key] = (time.monotonic(), result)
    # Keep the cache small: drop expired entries.
    for k, (t0, _) in list(_cache.items()):
        if time.monotonic() - t0 > CACHE_TTL_S:
            _cache.pop(k, None)
    return result
