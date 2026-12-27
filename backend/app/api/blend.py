"""Stateless blend preview: send everyone's tracks, get the master playlist back.

This works before accounts and parties exist, so the frontend and manual-paste flow
can be built and demoed right away. The party flow (milestone 6) will call the same
core `blend()` with tracks loaded from the database instead.
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.adapters.manual import parse_csv, parse_text
from app.core.blend import blend
from app.core.models import BlendConfig, MemberInput, Provider, RawTrack

router = APIRouter(prefix="/blend", tags=["blend"])

PlayableProvider = Literal["spotify", "youtube", "apple"]


class TrackIn(BaseModel):
    title: str
    artists: list[str] = Field(min_length=1)
    duration_ms: int | None = None
    isrc: str | None = None
    provider: Provider = "manual"
    provider_id: str | None = None
    tags: list[str] = []


class MemberIn(BaseModel):
    member_id: str
    tracks: list[TrackIn] = []
    pasted_text: str | None = Field(None, description="One 'Artist - Title' per line")
    csv_content: str | None = Field(None, description="CSV export with title/artist columns")
    lent_providers: list[PlayableProvider] = []
    premium_providers: list[PlayableProvider] = []


class BlendRequest(BaseModel):
    members: list[MemberIn] = Field(min_length=1, max_length=50)
    length: int = Field(50, ge=1, le=500)
    misery_weight: float = Field(0.5, ge=0, le=1)
    fairness_slack: int = Field(1, ge=0)
    require_playable: bool = True


class EntryOut(BaseModel):
    position: int
    track_id: str
    title: str
    artists: list[str]
    score: float
    owners: list[str]
    provider: Provider | None
    provider_track_id: str | None
    lender_id: str | None
    reason: str


class BlendResponse(BaseModel):
    entries: list[EntryOut]
    member_counts: dict[str, int]
    candidates_considered: int
    unplayable_dropped: int
    rejected_lines: dict[str, list[str]]


@router.post("/preview")
def preview(req: BlendRequest) -> BlendResponse:
    if len({m.member_id for m in req.members}) != len(req.members):
        raise HTTPException(422, "member_id values must be unique")

    members: list[MemberInput] = []
    rejected: dict[str, list[str]] = {}
    for m in req.members:
        tracks = [
            RawTrack(
                title=t.title,
                artists=tuple(t.artists),
                duration_ms=t.duration_ms,
                isrc=t.isrc,
                provider=t.provider,
                provider_id=t.provider_id,
                tags=tuple(t.tags),
            )
            for t in m.tracks
        ]
        bad: list[str] = []
        if m.pasted_text:
            parsed, errs = parse_text(m.pasted_text)
            tracks += parsed
            bad += errs
        if m.csv_content:
            parsed, errs = parse_csv(m.csv_content)
            tracks += parsed
            bad += errs
        if bad:
            rejected[m.member_id] = bad
        members.append(
            MemberInput(
                member_id=m.member_id,
                tracks=tuple(tracks),
                lent_providers=frozenset(m.lent_providers),
                premium_providers=frozenset(m.premium_providers),
            )
        )

    result = blend(
        members,
        BlendConfig(
            length=req.length,
            misery_weight=req.misery_weight,
            fairness_slack=req.fairness_slack,
            require_playable=req.require_playable,
        ),
    )
    return BlendResponse(
        entries=[
            EntryOut(
                position=e.position,
                track_id=e.track.id,
                title=e.track.title,
                artists=list(e.track.artists),
                score=e.score,
                owners=list(e.owners),
                provider=e.provider,
                provider_track_id=e.provider_track_id,
                lender_id=e.lender_id,
                reason=e.reason,
            )
            for e in result.entries
        ],
        member_counts=result.member_counts,
        candidates_considered=result.candidates_considered,
        unplayable_dropped=result.unplayable_dropped,
        rejected_lines=rejected,
    )
