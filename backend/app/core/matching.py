"""Score how well a search result from some service matches a song we're looking for."""

from __future__ import annotations

from rapidfuzz import fuzz

from app.core.models import CanonicalTrack, RawTrack
from app.core.normalize import artist_key, normalize_title, strip_artist_prefix

DURATION_EXACT_MS = 3_000
DURATION_FALLOFF_MS = 30_000


def match_score(want: CanonicalTrack, cand: RawTrack) -> float:
    """0..1: title similarity (50%), artist overlap (35%), duration closeness (15%).

    When either duration is unknown, the score is renormalised over title + artist.
    """
    cand_artists = {artist_key(a) for a in cand.artists}
    cand_title = normalize_title(strip_artist_prefix(cand.title, cand_artists))
    title = fuzz.token_sort_ratio(want.norm_title, cand_title) / 100

    if want.norm_primary_artist and want.norm_primary_artist in cand_artists:
        artist = 1.0
    elif set(want.norm_artists) & cand_artists:
        artist = 0.8
    else:
        artist = 0.0

    if want.duration_ms and cand.duration_ms:
        diff = abs(want.duration_ms - cand.duration_ms)
        if diff <= DURATION_EXACT_MS:
            duration = 1.0
        else:
            duration = max(0.0, 1 - (diff - DURATION_EXACT_MS) / DURATION_FALLOFF_MS)
        return 0.5 * title + 0.35 * artist + 0.15 * duration
    return (0.5 * title + 0.35 * artist) / 0.85
