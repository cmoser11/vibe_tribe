"""Group taste and suggestion ranking for Discover (pure; no network).

The group's taste is built the same way for any service: each member counts equally
(their artists and tags are normalised before averaging), and artists several members
share rank higher. Candidates fetched from open catalogues (Audius, SoundCloud search)
are then ranked by how they were found (the seed) and how well their tags fit the
group, skipping songs already in the party and capping each artist.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from app.core.models import MemberInput
from app.core.normalize import artist_key, normalize_title, strip_artist_prefix

# Audius's genre list, used to pick "trending in <genre>" seeds.
AUDIUS_GENRES = (
    "Electronic", "Rock", "Metal", "Alternative", "Hip-Hop/Rap", "Experimental", "Punk",
    "Folk", "Pop", "Ambient", "Soundtrack", "World", "Jazz", "Acoustic", "Funk", "R&B/Soul",
    "Devotional", "Classical", "Reggae", "Country", "Blues", "Latin", "Lo-Fi", "Hyperpop",
    "Dancehall", "Techno", "Trap", "House", "Tech House", "Deep House", "Disco", "Electro",
    "Jungle", "Progressive House", "Hardstyle", "Glitch Hop", "Trance", "Future Bass",
    "Future House", "Tropical House", "Downtempo", "Drum & Bass", "Dubstep", "Jersey Club",
    "Vaporwave", "Moombahton",
)  # fmt: skip
_GENRE_BY_KEY = {g.lower(): g for g in AUDIUS_GENRES}
# Common tags (Spotify genres, Last.fm tags) that name an Audius genre differently.
_GENRE_ALIASES = {
    "hip hop": "Hip-Hop/Rap", "hip-hop": "Hip-Hop/Rap", "rap": "Hip-Hop/Rap",
    "r&b": "R&B/Soul", "rnb": "R&B/Soul", "soul": "R&B/Soul", "neo soul": "R&B/Soul",
    "indie": "Alternative", "indie rock": "Alternative", "indie pop": "Alternative",
    "alt rock": "Alternative", "shoegaze": "Alternative", "lofi": "Lo-Fi", "lo-fi": "Lo-Fi",
    "lo-fi beats": "Lo-Fi", "edm": "Electronic", "electronica": "Electronic",
    "dnb": "Drum & Bass", "drum and bass": "Drum & Bass", "chillwave": "Downtempo",
    "chill": "Downtempo", "trip hop": "Downtempo", "synthwave": "Electro", "grime": "Hip-Hop/Rap",
    "emo": "Punk", "pop punk": "Punk", "singer-songwriter": "Acoustic", "bedroom pop": "Lo-Fi",
}  # fmt: skip


@dataclass(slots=True)
class GroupTaste:
    # (display name, weight 0..1 relative to the top artist, members who have them)
    artists: list[tuple[str, float, int]]
    tags: dict[str, float]  # tag -> weight (sums to 1)
    known: set[tuple[str, str]]  # (normalised title, artist key) already in the party
    known_ids: set[tuple[str, str]]  # (provider, id) already in the party
    audius_ids: list[str]  # Audius tracks members brought (seeds for "related")
    members: int

    def top_tags(self, n: int) -> list[str]:
        return [t for t, _ in sorted(self.tags.items(), key=lambda kv: -kv[1])[:n]]

    def genres(self, n: int) -> list[str]:
        score: defaultdict[str, float] = defaultdict(float)
        for tag, w in self.tags.items():
            g = _GENRE_BY_KEY.get(tag) or _GENRE_ALIASES.get(tag)
            if g is None:
                g = next((v for k, v in _GENRE_ALIASES.items() if k in tag), None)
            if g:
                score[g] += w
        return [g for g, _ in sorted(score.items(), key=lambda kv: -kv[1])[:n]]


def song_key(title: str, artists: tuple[str, ...] | list[str]) -> tuple[str, str]:
    keys = {artist_key(a) for a in artists if a.strip()}
    primary = artist_key(artists[0]) if artists else ""
    return normalize_title(strip_artist_prefix(title, keys)), primary


def group_taste(members: list[MemberInput]) -> GroupTaste:
    artist_weight: defaultdict[str, float] = defaultdict(float)
    artist_members: Counter[str] = Counter()
    display: dict[str, Counter[str]] = defaultdict(Counter)
    tag_weight: defaultdict[str, float] = defaultdict(float)
    known: set[tuple[str, str]] = set()
    known_ids: set[tuple[str, str]] = set()
    audius_ids: list[str] = []
    contributing = 0

    for m in members:
        if not m.tracks:
            continue
        contributing += 1
        artists: Counter[str] = Counter()
        tags: Counter[str] = Counter()
        for t in m.tracks:
            known.add(song_key(t.title, t.artists))
            if t.provider_id:
                known_ids.add((t.provider, t.provider_id))
                if t.provider == "audius" and t.provider_id not in audius_ids:
                    audius_ids.append(t.provider_id)
            for a in t.artists[:2]:
                if k := artist_key(a):
                    artists[k] += 1
                    display[k][a.strip()] += 1
            tags.update(tag.lower() for tag in t.tags if tag)
        a_total = sum(artists.values()) or 1
        for k, n in artists.items():
            artist_weight[k] += n / a_total
            artist_members[k] += 1
        t_total = sum(tags.values()) or 1
        for tag, n in tags.items():
            tag_weight[tag] += n / t_total

    # Shared artists first: weight scaled up by how many members have them.
    scored = {k: (w / max(contributing, 1)) * artist_members[k] for k, w in artist_weight.items()}
    top = max(scored.values(), default=0) or 1
    artists_out = sorted(
        ((display[k].most_common(1)[0][0], s / top, artist_members[k]) for k, s in scored.items()),
        key=lambda x: (-x[1], x[0]),
    )
    total_tags = sum(tag_weight.values()) or 1
    return GroupTaste(
        artists=artists_out,
        tags={t: w / total_tags for t, w in tag_weight.items()},
        known=known,
        known_ids=known_ids,
        audius_ids=audius_ids,
        members=contributing,
    )


@dataclass(slots=True)
class Candidate:
    provider: str
    id: str
    title: str
    artists: tuple[str, ...]
    reason: str
    seed_weight: float  # 0..1: how strongly the way we found it suggests a fit
    duration_ms: int | None = None
    genre: str = ""
    tags: tuple[str, ...] = ()
    artwork_url: str | None = None
    permalink_url: str = ""
    kind: str = ""  # how it was found: related, artist, similar, tag, trending
    score: float = field(default=0.0)


def tag_fit(tags: tuple[str, ...], taste: GroupTaste) -> float:
    """Cosine similarity between a song's tags (as a set) and the group's tag weights."""
    if not tags or not taste.tags:
        return 0.0
    norm = math.sqrt(sum(w * w for w in taste.tags.values()))
    dot = sum(taste.tags.get(t.lower(), 0.0) for t in set(tags))
    return dot / (math.sqrt(len(set(tags))) * norm) if norm else 0.0


def rank(
    candidates: list[Candidate],
    taste: GroupTaste,
    limit: int = 24,
    per_artist: int = 2,
    max_share: float = 0.5,
) -> list[Candidate]:
    """Best first, at most `per_artist` per artist and (while there are alternatives)
    at most `max_share` of the list found the same way, so one seed can't crowd out
    the rest."""
    best: dict[tuple[str, str], Candidate] = {}
    for c in candidates:
        if (c.provider, c.id) in taste.known_ids or song_key(c.title, c.artists) in taste.known:
            continue
        c.score = round(0.6 * c.seed_weight + 0.4 * tag_fit(c.tags, taste), 4)
        key = (c.provider, c.id)
        if key not in best or c.score > best[key].score:
            best[key] = c
    ordered = sorted(best.values(), key=lambda c: (-c.score, c.title))
    kind_cap = max(1, math.ceil(limit * max_share))
    out: list[Candidate] = []
    per: Counter[str] = Counter()
    per_kind: Counter[str] = Counter()
    seen_songs: set[tuple[str, str]] = set()
    for capped in (True, False):  # second pass fills any space the kind cap left
        for c in ordered:
            if len(out) >= limit:
                return out
            song = song_key(c.title, c.artists)
            artist = song[1]
            if song in seen_songs or (artist and per[artist] >= per_artist):
                continue
            if capped and c.kind and per_kind[c.kind] >= kind_cap:
                continue
            seen_songs.add(song)
            per[artist] += 1
            per_kind[c.kind] += 1
            out.append(c)
    return out
