"""Pure domain types shared by adapters, the blend engine and the API.

Nothing here talks to a database or a network: these are plain dataclasses so the
blend algorithm can be unit-tested with fixtures alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Provider = Literal["spotify", "youtube", "apple", "audius", "manual"]
PLAYABLE_PROVIDERS: tuple[Provider, ...] = ("spotify", "youtube", "apple", "audius")


@dataclass(frozen=True, slots=True)
class RawTrack:
    """A track as one service (or a manual paste) reported it, before deduping."""

    title: str
    artists: tuple[str, ...]
    duration_ms: int | None = None
    isrc: str | None = None
    provider: Provider = "manual"
    provider_id: str | None = None
    tags: tuple[str, ...] = ()

    @property
    def primary_artist(self) -> str:
        return self.artists[0] if self.artists else ""


@dataclass(slots=True)
class CanonicalTrack:
    """One song, merged across every service and member that reported it."""

    id: str
    title: str
    artists: tuple[str, ...]
    norm_title: str
    norm_artists: tuple[str, ...]
    duration_ms: int | None = None
    isrc: str | None = None
    tags: set[str] = field(default_factory=set)
    # provider -> that provider's track id, e.g. {"spotify": "4uLU6hMC...", "youtube": "dQw4..."}
    refs: dict[Provider, str] = field(default_factory=dict)

    @property
    def norm_primary_artist(self) -> str:
        return self.norm_artists[0] if self.norm_artists else ""


@dataclass(frozen=True, slots=True)
class MemberInput:
    """What one party member brings to the blend.

    tracks:            everything they contributed (library, chosen playlists, manual paste)
    lent_providers:    services they let the party play through (needs a linked account)
    premium_providers: subset of lent_providers with an ad-free / full-playback subscription
    """

    member_id: str
    tracks: tuple[RawTrack, ...]
    lent_providers: frozenset[Provider] = frozenset()
    premium_providers: frozenset[Provider] = frozenset()


@dataclass(frozen=True, slots=True)
class BlendConfig:
    length: int = 50
    # Least-misery weight: 0 = pure average, 1 = only the unhappiest member counts.
    misery_weight: float = 0.5
    # Max allowed gap between the most- and least-represented member's track counts.
    fairness_slack: int = 1
    # Drop tracks no lent provider can play. Turn off for "preview / export only" blends.
    require_playable: bool = True
    # Services anyone can play without lending an account (e.g. Audius, free and open).
    open_providers: frozenset[Provider] = frozenset()
    # Affinity signal weights (renormalised when a signal is unavailable for a track).
    w_owned: float = 0.5
    w_artist: float = 0.3
    w_tags: float = 0.2


@dataclass(frozen=True, slots=True)
class BlendEntry:
    position: int
    track: CanonicalTrack
    score: float
    owners: tuple[str, ...]  # member ids who contributed this exact track
    provider: Provider | None  # which service plays it (None in non-playable previews)
    provider_track_id: str | None
    lender_id: str | None  # whose account plays it
    reason: str


@dataclass(frozen=True, slots=True)
class BlendResult:
    entries: tuple[BlendEntry, ...]
    member_counts: dict[str, int]  # how many selected tracks each member contributed
    candidates_considered: int
    unplayable_dropped: int
