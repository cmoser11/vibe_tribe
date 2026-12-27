"""Recover (artists, title, duration) from YouTube video metadata.

YouTube has no song fields, only a video title, a channel name and a description.
Signals, most reliable first:

1. YouTube Music auto-generated "Art Tracks" (channel "<Artist> - Topic") have a
   description like:
       Provided to YouTube by Universal Music Group
       <blank line>
       Do I Wanna Know? · Arctic Monkeys
       <blank line>
       AM
   That middle line is "Title · Artist · Artist ...".
2. "<Artist> - Topic" channel: the channel is the artist and the video title is the song.
3. "Artist - Title (Official Video)" titles.
4. VEVO channels ("ArcticMonkeysVEVO") name the artist.
5. Fallback: the channel title is the artist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_TOPIC_SUFFIX = re.compile(r"\s+-\s+Topic$", re.IGNORECASE)
_VEVO_SUFFIX = re.compile(r"VEVO$")
_CAMEL_SPLIT = re.compile(r"(?<=[a-z])(?=[A-Z])")
_TITLE_DASH = re.compile(r"\s+[-–—]\s+")
_ISO_DURATION = re.compile(r"^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")
MUSIC_CATEGORY_ID = "10"


@dataclass(frozen=True, slots=True)
class ParsedVideo:
    title: str
    artists: tuple[str, ...]
    confidence: float  # how sure we are about the artist/title split
    is_official_audio: bool  # Topic "Art Track": usually the exact studio recording


def parse_iso8601_duration(value: str | None) -> int | None:
    """'PT4M32S' -> 272000 ms."""
    if not value or not (m := _ISO_DURATION.match(value)):
        return None
    days, hours, minutes, seconds = (int(g) if g else 0 for g in m.groups())
    return ((days * 24 + hours) * 3600 + minutes * 60 + seconds) * 1000


def _from_description(description: str) -> tuple[str, tuple[str, ...]] | None:
    if not description.startswith("Provided to YouTube by"):
        return None
    paragraphs = [p.strip() for p in description.split("\n\n") if p.strip()]
    if len(paragraphs) < 2:
        return None
    parts = [p.strip() for p in paragraphs[1].split(" · ")]
    if len(parts) < 2 or not all(parts):
        return None
    return parts[0], tuple(parts[1:])


def _vevo_artist(channel: str) -> str | None:
    if not _VEVO_SUFFIX.search(channel) or channel == "VEVO":
        return None
    name = _VEVO_SUFFIX.sub("", channel).strip()
    return _CAMEL_SPLIT.sub(" ", name) if " " not in name else name


def parse_video(title: str, channel: str, description: str = "") -> ParsedVideo:
    if art := _from_description(description):
        return ParsedVideo(art[0], art[1], 1.0, True)

    if _TOPIC_SUFFIX.search(channel):
        artist = _TOPIC_SUFFIX.sub("", channel).strip()
        return ParsedVideo(title.strip(), (artist,), 0.95, True)

    parts = _TITLE_DASH.split(title, maxsplit=1)
    if len(parts) == 2 and parts[0].strip() and parts[1].strip():
        return ParsedVideo(parts[1].strip(), (parts[0].strip(),), 0.8, False)

    if vevo := _vevo_artist(channel):
        return ParsedVideo(title.strip(), (vevo,), 0.75, False)

    return ParsedVideo(title.strip(), (channel.strip(),) if channel.strip() else (), 0.5, False)
