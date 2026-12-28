"""Taste profiles and similarity for matchmaking (pure; no network, no database).

A profile is a compact summary of the songs someone has brought to parties: weighted
artists and tags. Two profiles are compared with cosine similarity, mostly on artists
(the strongest signal) and partly on tags (which catch "same scene, different artists").
A party's profile averages its members, each counting equally, so one huge library
can't define the room.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.core.discovery import song_key
from app.core.models import RawTrack
from app.core.normalize import artist_key

MAX_ARTISTS = 300
MAX_TAGS = 60
ARTIST_SHARE = 0.75  # the rest of the score comes from tags


@dataclass(slots=True)
class TasteVector:
    artists: dict[str, float] = field(default_factory=dict)  # artist key -> weight (sum 1)
    names: dict[str, str] = field(default_factory=dict)  # artist key -> display name
    tags: dict[str, float] = field(default_factory=dict)  # tag -> weight (sum 1)
    songs: int = 0

    @property
    def empty(self) -> bool:
        return not self.artists

    def top_artists(self, n: int) -> list[str]:
        ranked = sorted(self.artists.items(), key=lambda kv: (-kv[1], kv[0]))
        return [self.names.get(k, k) for k, _ in ranked[:n]]

    def top_tags(self, n: int) -> list[str]:
        return [t for t, _ in sorted(self.tags.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]


def _normalise(weights: dict[str, float], keep: int) -> dict[str, float]:
    top = sorted(weights.items(), key=lambda kv: (-kv[1], kv[0]))[:keep]
    total = sum(w for _, w in top) or 1.0
    return {k: round(w / total, 6) for k, w in top}


def build_vector(tracks: Iterable[RawTrack]) -> TasteVector:
    """Summarise someone's songs. Each song counts once however many times it was
    added; an artist's weight grows with the square root of their song count, so a
    100-track discography doesn't drown out everything else."""
    seen: set[tuple[str, str]] = set()
    artist_songs: defaultdict[str, float] = defaultdict(float)
    display: dict[str, Counter[str]] = {}
    tags: Counter[str] = Counter()
    for t in tracks:
        key = song_key(t.title, t.artists)
        if key in seen:
            continue
        seen.add(key)
        for i, a in enumerate(t.artists[:2]):
            if k := artist_key(a):
                artist_songs[k] += 1.0 if i == 0 else 0.5
                display.setdefault(k, Counter())[a.strip()] += 1
        tags.update({tag.lower().strip() for tag in t.tags if tag and tag.strip()})
    artists = _normalise({k: math.sqrt(n) for k, n in artist_songs.items()}, MAX_ARTISTS)
    return TasteVector(
        artists=artists,
        names={k: display[k].most_common(1)[0][0] for k in artists},
        tags=_normalise({t: math.sqrt(n) for t, n in tags.items()}, MAX_TAGS),
        songs=len(seen),
    )


def combine(vectors: Iterable[TasteVector]) -> TasteVector:
    """A group's taste: every non-empty member weighs the same."""
    vs = [v for v in vectors if not v.empty]
    artists: defaultdict[str, float] = defaultdict(float)
    tags: defaultdict[str, float] = defaultdict(float)
    names: dict[str, str] = {}
    for v in vs:
        for k, w in v.artists.items():
            artists[k] += w
        for t, w in v.tags.items():
            tags[t] += w
        for k, n in v.names.items():
            names.setdefault(k, n)
    a = _normalise(dict(artists), MAX_ARTISTS)
    return TasteVector(
        artists=a,
        names={k: names[k] for k in a},
        tags=_normalise(dict(tags), MAX_TAGS),
        songs=sum(v.songs for v in vs),
    )


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(w * big.get(k, 0.0) for k, w in small.items())
    na = math.sqrt(sum(w * w for w in a.values()))
    nb = math.sqrt(sum(w * w for w in b.values()))
    return dot / (na * nb) if na and nb else 0.0


@dataclass(slots=True, frozen=True)
class Match:
    score: float  # 0..1
    shared_artists: tuple[str, ...]  # display names, strongest shared first
    shared_tags: tuple[str, ...]


def similarity(a: TasteVector, b: TasteVector, show: int = 5) -> Match:
    if a.empty or b.empty:
        return Match(0.0, (), ())
    artist_sim = _cosine(a.artists, b.artists)
    if a.tags and b.tags:
        score = ARTIST_SHARE * artist_sim + (1 - ARTIST_SHARE) * _cosine(a.tags, b.tags)
    else:
        score = artist_sim
    shared = sorted(
        (k for k in a.artists.keys() & b.artists.keys()),
        key=lambda k: (-min(a.artists[k], b.artists[k]), k),
    )
    shared_tags = sorted(
        (t for t in a.tags.keys() & b.tags.keys()),
        key=lambda t: (-min(a.tags[t], b.tags[t]), t),
    )
    return Match(
        score=round(min(score, 1.0), 4),
        shared_artists=tuple(a.names.get(k) or b.names.get(k) or k for k in shared[:show]),
        shared_tags=tuple(shared_tags[:show]),
    )


def to_json(v: TasteVector) -> dict[str, object]:
    return {"artists": v.artists, "names": v.names, "tags": v.tags, "songs": v.songs}


def from_json(d: dict[str, object] | None) -> TasteVector:
    if not d:
        return TasteVector()
    return TasteVector(
        artists=dict(d.get("artists") or {}),  # type: ignore[call-overload]
        names=dict(d.get("names") or {}),  # type: ignore[call-overload]
        tags=dict(d.get("tags") or {}),  # type: ignore[call-overload]
        songs=int(d.get("songs") or 0),  # type: ignore[call-overload]
    )
