"""Manual input: lets anyone join a party without linking an account.

Accepts pasted text (one song per line) or CSV exports from tools like Exportify /
TuneMyMusic. Each line becomes a RawTrack with provider="manual"; the party later
resolves these against services that members have linked.

Supported line formats:
    Artist - Title
    Title by Artist
    1. Artist – Title (3:45)
    Artist, Title          (only via CSV with headers)
"""

from __future__ import annotations

import csv
import io
import re

from app.core.models import RawTrack

_LEADING_NUMBER = re.compile(r"^\s*\d+[\.\)]\s*")
_TRAILING_DURATION = re.compile(r"\s*[\(\[]?(\d{1,2}):(\d{2})[\)\]]?\s*$")
_DASH_SPLIT = re.compile(r"\s+[-–—]\s+")
_BY_SPLIT = re.compile(r"\s+by\s+", re.IGNORECASE)
# Only split on unambiguous markers: commas and "&" appear inside real names
# ("Tyler, The Creator", "Simon & Garfunkel"), so they stay part of the artist.
_ARTIST_SEP = re.compile(r"\s+(?:feat\.?|ft\.?|featuring)\s+", re.IGNORECASE)

_TITLE_HEADERS = ("track name", "title", "song", "track", "name")
_ARTIST_HEADERS = ("artist name(s)", "artist name", "artists", "artist")
_DURATION_HEADERS = ("duration (ms)", "duration_ms", "duration")
_ISRC_HEADERS = ("isrc",)


def _split_artists(text: str) -> tuple[str, ...]:
    return tuple(a for a in (s.strip() for s in _ARTIST_SEP.split(text)) if a)


def parse_line(line: str) -> RawTrack | None:
    text = _LEADING_NUMBER.sub("", line.strip())
    if not text or text.startswith("#"):
        return None

    duration_ms = None
    if m := _TRAILING_DURATION.search(text):
        duration_ms = (int(m.group(1)) * 60 + int(m.group(2))) * 1000
        text = text[: m.start()].strip()

    if len(parts := _DASH_SPLIT.split(text, maxsplit=1)) == 2:
        artist, title = parts
    elif len(parts := _BY_SPLIT.split(text, maxsplit=1)) == 2:
        title, artist = parts
    else:
        return None  # can't tell artist from title; UI asks the user to fix the line

    artists = _split_artists(artist)
    if not artists or not title.strip():
        return None
    return RawTrack(title=title.strip(), artists=artists, duration_ms=duration_ms)


def parse_text(text: str) -> tuple[list[RawTrack], list[str]]:
    """Returns (parsed tracks, lines that couldn't be parsed)."""
    tracks: list[RawTrack] = []
    rejected: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        if (t := parse_line(line)) is not None:
            tracks.append(t)
        elif not line.strip().startswith("#"):
            rejected.append(line.strip())
    return tracks, rejected


def _pick(row: dict[str, str], names: tuple[str, ...]) -> str | None:
    lowered = {k.strip().lower(): v for k, v in row.items() if k}
    for n in names:
        if (v := lowered.get(n)) and v.strip():
            return v.strip()
    return None


def parse_csv(content: str) -> tuple[list[RawTrack], list[str]]:
    tracks: list[RawTrack] = []
    rejected: list[str] = []
    for i, row in enumerate(csv.DictReader(io.StringIO(content)), start=2):
        title = _pick(row, _TITLE_HEADERS)
        artist = _pick(row, _ARTIST_HEADERS)
        if not title or not artist:
            rejected.append(f"row {i}")
            continue
        dur = _pick(row, _DURATION_HEADERS)
        tracks.append(
            RawTrack(
                title=title,
                artists=_split_artists(artist),
                duration_ms=int(dur) if dur and dur.isdigit() else None,
                isrc=_pick(row, _ISRC_HEADERS),
            )
        )
    return tracks, rejected
