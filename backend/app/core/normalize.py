"""Turn messy, per-service track metadata into canonical, deduplicated songs.

Matching order (first hit wins):
  1. ISRC: exact recording id, exposed by Spotify and Apple Music.
  2. Normalised (title, primary artist), with durations within ±3 s when both are known.
  3. Fuzzy title match among tracks by the same primary artist (YouTube titles are noisy).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict

from rapidfuzz import fuzz

from app.core.models import CanonicalTrack, RawTrack

DURATION_TOLERANCE_MS = 3_000
FUZZY_TITLE_THRESHOLD = 88  # only compared within one artist, durations ±3 s

# Bracketed / dashed suffixes that don't change which song it is.
_NOISE = (
    r"feat\.?|ft\.?|featuring|with|prod\.?"
    r"|remaster(?:ed)?(?:\s+\d{4})?|\d{4}\s+remaster(?:ed)?"
    r"|official\s+(?:music\s+)?(?:video|audio|lyric\s+video|visualizer)"
    r"|lyrics?(?:\s+video)?|audio|visualizer|hd|hq|4k|explicit|clean|radio\s+edit"
    r"|mono|stereo|single\s+version|album\s+version"
)
_BRACKETED_NOISE = re.compile(rf"[\(\[]\s*(?:{_NOISE})\b[^\)\]]*[\)\]]", re.IGNORECASE)
_DASHED_NOISE = re.compile(rf"\s+-\s+(?:{_NOISE})\b.*$", re.IGNORECASE)
# Upload clutter to hide from display titles (keeps "feat." and "Remastered", which people read).
_DISPLAY_NOISE = re.compile(
    r"\s*[\(\[]\s*(?:official\s+(?:music\s+)?(?:video|audio|lyric\s+video|visualizer)"
    r"|lyrics?(?:\s+video)?|audio|visualizer|hd|hq|4k)\s*[\)\]]",
    re.IGNORECASE,
)
_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_ARTIST_SUFFIX = re.compile(r"\s*(?:-\s*topic|vevo|official)$", re.IGNORECASE)


def _ascii_fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).lower()


def normalize_title(title: str) -> str:
    t = _BRACKETED_NOISE.sub(" ", title)
    t = _DASHED_NOISE.sub("", t)
    t = _ascii_fold(t).replace("&", " and ")
    return _NON_ALNUM.sub(" ", t).strip()


def normalize_artist(artist: str) -> str:
    a = _ARTIST_SUFFIX.sub("", artist.strip())
    a = _ascii_fold(a).replace("&", " and ")
    a = _NON_ALNUM.sub(" ", a).strip()
    return a.removeprefix("the ").strip()


def artist_key(artist: str) -> str:
    """Space-free artist identity, so "ArcticMonkeysVEVO" and "Arctic Monkeys" collide."""
    return normalize_artist(artist).replace(" ", "")


_TITLE_DASH = re.compile(r"\s+[-–—]\s+")


def strip_artist_prefix(title: str, artist_keys: set[str]) -> str:
    """YouTube uploads are often titled "Artist - Song"; drop the artist part."""
    parts = _TITLE_DASH.split(title, maxsplit=1)
    if len(parts) == 2 and artist_key(parts[0]) in artist_keys:
        return parts[1]
    return title


def display_title(title: str, artist_keys: set[str]) -> str:
    """Human-facing title: no "Artist - " prefix, no "(Official Video)" clutter."""
    cleaned = _DISPLAY_NOISE.sub("", strip_artist_prefix(title, artist_keys)).strip()
    return cleaned or title


def normalize_tag(tag: str) -> str:
    return _NON_ALNUM.sub(" ", _ascii_fold(tag)).strip()


def _durations_compatible(a: int | None, b: int | None) -> bool:
    return a is None or b is None or abs(a - b) <= DURATION_TOLERANCE_MS


def _make_id(norm_title: str, norm_artist: str, isrc: str | None) -> str:
    basis = isrc or f"{norm_artist}|{norm_title}"
    return hashlib.sha1(basis.encode()).hexdigest()[:16]


class TrackIndex:
    """Accumulates RawTracks and merges duplicates into CanonicalTracks."""

    def __init__(self) -> None:
        self.tracks: dict[str, CanonicalTrack] = {}
        self._by_isrc: dict[str, str] = {}
        self._by_key: dict[tuple[str, str], list[str]] = defaultdict(list)
        self._by_artist: dict[str, list[str]] = defaultdict(list)

    def add(self, raw: RawTrack) -> CanonicalTrack:
        norm_artists = tuple(artist_key(a) for a in raw.artists if a.strip())
        norm_title = normalize_title(strip_artist_prefix(raw.title, set(norm_artists)))
        norm_primary = norm_artists[0] if norm_artists else ""
        isrc = raw.isrc.upper().strip() if raw.isrc else None

        existing = self._find(isrc, norm_title, norm_primary, raw.duration_ms)
        if existing is None:
            existing = self._create(raw, norm_title, norm_artists, isrc)
        self._merge(existing, raw, isrc)
        return existing

    def _find(
        self, isrc: str | None, norm_title: str, norm_primary: str, duration_ms: int | None
    ) -> CanonicalTrack | None:
        if isrc and isrc in self._by_isrc:
            return self.tracks[self._by_isrc[isrc]]

        for cid in self._by_key.get((norm_title, norm_primary), []):
            cand = self.tracks[cid]
            if _durations_compatible(cand.duration_ms, duration_ms) and not (
                isrc and cand.isrc and cand.isrc != isrc
            ):
                return cand

        if norm_primary and norm_title:
            for cid in self._by_artist.get(norm_primary, []):
                cand = self.tracks[cid]
                if (
                    fuzz.token_sort_ratio(cand.norm_title, norm_title) >= FUZZY_TITLE_THRESHOLD
                    and _durations_compatible(cand.duration_ms, duration_ms)
                    and not (isrc and cand.isrc and cand.isrc != isrc)
                ):
                    return cand
        return None

    def _create(
        self, raw: RawTrack, norm_title: str, norm_artists: tuple[str, ...], isrc: str | None
    ) -> CanonicalTrack:
        norm_primary = norm_artists[0] if norm_artists else ""
        cid = _make_id(norm_title, norm_primary, isrc)
        # Same song name+artist but a different recording (e.g. live, differing length).
        while cid in self.tracks:
            cid = hashlib.sha1(cid.encode()).hexdigest()[:16]
        track = CanonicalTrack(
            id=cid,
            title=display_title(raw.title, set(norm_artists)),
            artists=raw.artists,
            norm_title=norm_title,
            norm_artists=norm_artists,
            duration_ms=raw.duration_ms,
        )
        self.tracks[cid] = track
        self._by_key[(norm_title, norm_primary)].append(cid)
        if norm_primary:
            self._by_artist[norm_primary].append(cid)
        return track

    def _merge(self, track: CanonicalTrack, raw: RawTrack, isrc: str | None) -> None:
        if isrc and not track.isrc:
            track.isrc = isrc
        if isrc:
            self._by_isrc.setdefault(isrc, track.id)
        if track.duration_ms is None and raw.duration_ms is not None:
            track.duration_ms = raw.duration_ms
        track.tags.update(t for t in (normalize_tag(x) for x in raw.tags) if t)
        if raw.provider != "manual" and raw.provider_id:
            track.refs.setdefault(raw.provider, raw.provider_id)
        # Prefer the cleanest display title (shortest usually drops "(Official Video)" etc.).
        clean = display_title(raw.title, set(track.norm_artists))
        if len(clean) < len(track.title) and normalize_title(clean) == track.norm_title:
            track.title = clean
