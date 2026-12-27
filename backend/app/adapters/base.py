"""The contract every music service integration implements.

Adding a service = one class satisfying MusicServiceAdapter. The blend engine never
imports a concrete adapter; it only sees RawTracks and CanonicalTracks.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from app.core.models import CanonicalTrack, Provider, RawTrack


@dataclass(frozen=True, slots=True)
class AccountCredentials:
    """Decrypted, short-lived credentials for one linked service account."""

    provider: Provider
    access_token: str
    account_id: str
    has_premium: bool = False


@dataclass(frozen=True, slots=True)
class PlaylistSummary:
    id: str
    name: str
    track_count: int
    image_url: str | None = None
    owner: str | None = None


@dataclass(frozen=True, slots=True)
class LibraryOptions:
    include_saved: bool = True
    include_top: bool = True
    limit: int = 500


@dataclass(frozen=True, slots=True)
class TrackRef:
    provider: Provider
    provider_id: str
    confidence: float  # 1.0 for ISRC hits, lower for fuzzy search matches
    matched_by: Literal["isrc", "search"]


@dataclass(frozen=True, slots=True)
class TokenSet:
    """OAuth tokens from any provider. expires_at is already shortened by a safety margin."""

    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scope: str


class AdapterError(Exception):
    """Raised for provider failures the API should surface to the user (expired auth, quota)."""


class ProviderAuthError(AdapterError):
    """Access token expired or revoked: refresh it, or ask the user to reconnect."""


class ProviderQuotaError(AdapterError):
    """The provider's API quota for this app is used up; retrying now won't help."""


@runtime_checkable
class MusicServiceAdapter(Protocol):
    id: Provider

    async def list_playlists(self, acct: AccountCredentials) -> list[PlaylistSummary]: ...

    async def get_playlist_tracks(
        self, acct: AccountCredentials, playlist_id: str
    ) -> list[RawTrack]: ...

    async def get_library(
        self, acct: AccountCredentials, opts: LibraryOptions
    ) -> list[RawTrack]: ...

    async def resolve_track(
        self, acct: AccountCredentials, track: CanonicalTrack
    ) -> TrackRef | None: ...

    async def export_playlist(
        self, acct: AccountCredentials, name: str, refs: list[TrackRef]
    ) -> str: ...
