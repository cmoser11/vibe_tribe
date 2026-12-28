"""Persistent schema. Mirrors app.core.models; conversion lives in the repository layer."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class ProviderEnum(StrEnum):
    spotify = "spotify"
    youtube = "youtube"
    apple = "apple"
    audius = "audius"
    manual = "manual"


class PartyStatus(StrEnum):
    lobby = "lobby"  # collecting contributions
    ready = "ready"  # blend generated, editable
    playing = "playing"
    ended = "ended"  # lent tokens are revoked at this point


class ContributionSource(StrEnum):
    library = "library"
    playlist = "playlist"
    manual = "manual"
    discovery = "discovery"  # songs added from Discover


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    display_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str | None] = mapped_column(String(320), unique=True)
    # Guests join parties with just a name and pasted songs; they can link services later.
    is_guest: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    accounts: Mapped[list[ServiceAccount]] = relationship(back_populates="user")


class ServiceAccount(Base):
    __tablename__ = "service_accounts"
    __table_args__ = (UniqueConstraint("provider", "provider_user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    provider: Mapped[ProviderEnum] = mapped_column(Enum(ProviderEnum))
    provider_user_id: Mapped[str] = mapped_column(String(255))
    # Fernet-encrypted; never stored or logged in plaintext.
    refresh_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    access_token_enc: Mapped[bytes | None] = mapped_column(LargeBinary)
    access_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    scopes: Mapped[str] = mapped_column(String(1000), default="")
    has_premium: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    user: Mapped[User] = relationship(back_populates="accounts")


class CanonicalTrack(Base):
    __tablename__ = "canonical_tracks"
    id: Mapped[str] = mapped_column(String(16), primary_key=True)
    isrc: Mapped[str | None] = mapped_column(String(12), index=True)
    title: Mapped[str] = mapped_column(String(500))
    artists: Mapped[list[str]] = mapped_column(JSON)
    norm_title: Mapped[str] = mapped_column(String(500), index=True)
    norm_primary_artist: Mapped[str] = mapped_column(String(300), index=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)

    refs: Mapped[list[TrackRef]] = relationship(back_populates="track")


class TrackRef(Base):
    __tablename__ = "track_refs"
    __table_args__ = (UniqueConstraint("provider", "provider_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    canonical_id: Mapped[str] = mapped_column(
        ForeignKey("canonical_tracks.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[ProviderEnum] = mapped_column(Enum(ProviderEnum))
    provider_id: Mapped[str] = mapped_column(String(255))
    confidence: Mapped[float] = mapped_column(Float, default=1.0)

    track: Mapped[CanonicalTrack] = relationship(back_populates="refs")


class Party(Base):
    __tablename__ = "parties"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    join_code: Mapped[str] = mapped_column(String(8), unique=True, index=True)  # e.g. "K7QH2M"
    name: Mapped[str] = mapped_column(String(120))
    host_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    status: Mapped[PartyStatus] = mapped_column(Enum(PartyStatus), default=PartyStatus.lobby)
    settings: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    members: Mapped[list[PartyMember]] = relationship(
        back_populates="party", order_by="PartyMember.joined_at"
    )


class PartyMember(Base):
    __tablename__ = "party_members"
    __table_args__ = (UniqueConstraint("party_id", "user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    party_id: Mapped[str] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"))
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    display_name: Mapped[str] = mapped_column(String(100))
    # Providers this member lets the party play through (their account, their subscription).
    lent_providers: Mapped[list[str]] = mapped_column(JSON, default=list)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    party: Mapped[Party] = relationship(back_populates="members")
    contributions: Mapped[list[Contribution]] = relationship(
        back_populates="member", order_by="Contribution.created_at"
    )


class Contribution(Base):
    __tablename__ = "contributions"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    member_id: Mapped[str] = mapped_column(ForeignKey("party_members.id", ondelete="CASCADE"))
    source: Mapped[ContributionSource] = mapped_column(Enum(ContributionSource))
    provider: Mapped[ProviderEnum] = mapped_column(Enum(ProviderEnum))
    source_ref: Mapped[str | None] = mapped_column(String(255))  # playlist id, if any
    label: Mapped[str] = mapped_column(String(200))  # "Liked songs", playlist name, ...
    # RawTrack dicts as fetched. Blends re-run normalisation over these each time, so
    # improvements to matching apply to existing parties too.
    tracks: Mapped[list[dict[str, object]]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    member: Mapped[PartyMember] = relationship(back_populates="contributions")


class MasterPlaylist(Base):
    __tablename__ = "master_playlists"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    party_id: Mapped[str] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"), index=True)
    config: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    entries: Mapped[list[MasterEntry]] = relationship(
        back_populates="playlist", order_by="MasterEntry.position"
    )


class MasterEntry(Base):
    __tablename__ = "master_entries"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    playlist_id: Mapped[str] = mapped_column(
        ForeignKey("master_playlists.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)
    canonical_id: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(500))
    artists: Mapped[list[str]] = mapped_column(JSON)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    owner_member_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    # Every lent-provider ref for this song, so the player can fall back: {"youtube": "abc"}
    alternates: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    provider: Mapped[ProviderEnum | None] = mapped_column(Enum(ProviderEnum))
    provider_track_id: Mapped[str | None] = mapped_column(String(255))
    lender_member_id: Mapped[str | None] = mapped_column(String(36))
    score: Mapped[float] = mapped_column(Float)
    reason: Mapped[str] = mapped_column(String(200))
    vetoed: Mapped[bool] = mapped_column(Boolean, default=False)

    playlist: Mapped[MasterPlaylist] = relationship(back_populates="entries")


class InviteStatus(StrEnum):
    pending = "pending"
    accepted = "accepted"
    declined = "declined"


class TasteProfile(Base):
    """Opt-in matchmaking profile. The taste summary is rebuilt from the songs the user
    has added to parties (minus session-only sources like Audius) and deleted with the
    profile."""

    __tablename__ = "taste_profiles"
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    discoverable: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    display_name: Mapped[str] = mapped_column(String(100))
    area: Mapped[str] = mapped_column(String(80), default="")  # coarse, user-written
    about: Mapped[str] = mapped_column(String(280), default="")
    taste: Mapped[dict[str, object]] = mapped_column(JSON, default=dict)
    # Users this person never wants to see (and who won't see them).
    hidden_user_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PartyInvite(Base):
    __tablename__ = "party_invites"
    __table_args__ = (UniqueConstraint("party_id", "to_user_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    party_id: Mapped[str] = mapped_column(ForeignKey("parties.id", ondelete="CASCADE"))
    from_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    to_user_id: Mapped[str] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    status: Mapped[InviteStatus] = mapped_column(Enum(InviteStatus), default=InviteStatus.pending)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
