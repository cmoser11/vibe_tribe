"""Spotify implementation of MusicServiceAdapter."""

from __future__ import annotations

from typing import Any

import httpx
from rapidfuzz import fuzz

from app.adapters.base import (
    AccountCredentials,
    AdapterError,
    LibraryOptions,
    PlaylistSummary,
    TrackRef,
)
from app.adapters.spotify.client import JSON, SEARCH_MAX_LIMIT, SpotifyClient
from app.core.models import CanonicalTrack, Provider, RawTrack
from app.core.normalize import artist_key, normalize_title

ARTISTS_BATCH = 50
ADD_ITEMS_BATCH = 100
FUZZY_ACCEPT = 0.80  # minimum combined score for a text-search match


class SpotifyAdapter:
    id: Provider = "spotify"

    def __init__(self, http: httpx.AsyncClient, with_genres: bool = True) -> None:
        self._http = http
        self._with_genres = with_genres
        self._genre_cache: dict[str, tuple[str, ...]] = {}

    def _client(self, acct: AccountCredentials) -> SpotifyClient:
        if acct.provider != "spotify":
            raise ValueError(f"SpotifyAdapter given {acct.provider} credentials")
        return SpotifyClient(acct.access_token, self._http)

    # --- reading taste ------------------------------------------------------------------

    async def list_playlists(self, acct: AccountCredentials) -> list[PlaylistSummary]:
        client = self._client(acct)
        out: list[PlaylistSummary] = []
        async for p in client.paginate("/me/playlists", limit=1000):
            # Feb 2026 renamed playlist.tracks -> playlist.items; accept both.
            count_obj = p.get("items") or p.get("tracks") or {}
            images = p.get("images") or []
            out.append(
                PlaylistSummary(
                    id=p["id"],
                    name=p.get("name") or "Untitled",
                    track_count=int(count_obj.get("total", 0)),
                    image_url=images[0]["url"] if images else None,
                    owner=(p.get("owner") or {}).get("display_name"),
                )
            )
        return out

    async def get_playlist_tracks(
        self, acct: AccountCredentials, playlist_id: str
    ) -> list[RawTrack]:
        client = self._client(acct)
        tracks: list[JSON] = []
        async for entry in client.paginate(
            f"/playlists/{playlist_id}/items", limit=10_000, page_size=50, additional_types="track"
        ):
            if (t := _entry_track(entry)) is not None:
                tracks.append(t)
        return await self._to_raw(client, tracks)

    async def get_library(self, acct: AccountCredentials, opts: LibraryOptions) -> list[RawTrack]:
        client = self._client(acct)
        seen: set[str] = set()
        tracks: list[JSON] = []

        def take(t: JSON | None) -> None:
            if t is not None and t["id"] not in seen:
                seen.add(t["id"])
                tracks.append(t)

        if opts.include_top:
            for time_range in ("short_term", "medium_term"):
                async for t in client.paginate("/me/top/tracks", limit=100, time_range=time_range):
                    take(_valid_track(t))
        if opts.include_saved:
            async for entry in client.paginate("/me/tracks", limit=opts.limit):
                take(_entry_track(entry))
        return await self._to_raw(client, tracks[: opts.limit])

    # --- cross-service matching -----------------------------------------------------------

    async def resolve_track(
        self, acct: AccountCredentials, track: CanonicalTrack
    ) -> TrackRef | None:
        client = self._client(acct)
        if track.isrc:
            # isrc: search isn't officially documented after the 2026 changes, so we
            # verify the ISRC on the result ourselves and fall back to text search.
            try:
                res = await client.get("/search", q=f"isrc:{track.isrc}", type="track", limit=5)
                for item in res.get("tracks", {}).get("items", []):
                    if (item.get("external_ids") or {}).get("isrc", "").upper() == track.isrc:
                        return TrackRef("spotify", item["id"], 1.0, "isrc")
            except AdapterError:
                pass

        primary = track.artists[0] if track.artists else ""
        title = _strip_quotes(track.title)
        query = f'track:"{title}" artist:"{_strip_quotes(primary)}"' if primary else title
        res = await client.get("/search", q=query, type="track", limit=SEARCH_MAX_LIMIT)
        best: tuple[float, str] | None = None
        for item in res.get("tracks", {}).get("items", []):
            score = match_score(track, item)
            if best is None or score > best[0]:
                best = (score, item["id"])
        if best and best[0] >= FUZZY_ACCEPT:
            return TrackRef("spotify", best[1], round(best[0], 3), "search")
        return None

    # --- writing the blend back -----------------------------------------------------------

    async def export_playlist(
        self, acct: AccountCredentials, name: str, refs: list[TrackRef]
    ) -> str:
        client = self._client(acct)
        created = await client.post(
            "/me/playlists",
            {"name": name, "public": False, "description": "Blended by Vibe Tribe"},
        )
        playlist_id: str = created["id"]
        uris = [f"spotify:track:{r.provider_id}" for r in refs if r.provider == "spotify"]
        for i in range(0, len(uris), ADD_ITEMS_BATCH):
            await client.post(
                f"/playlists/{playlist_id}/items", {"uris": uris[i : i + ADD_ITEMS_BATCH]}
            )
        return playlist_id

    # --- helpers --------------------------------------------------------------------------

    async def _to_raw(self, client: SpotifyClient, tracks: list[JSON]) -> list[RawTrack]:
        if self._with_genres:
            await self._load_genres(client, tracks)
        out: list[RawTrack] = []
        for t in tracks:
            artist_ids = [a.get("id") for a in t.get("artists", []) if a.get("id")]
            genres: list[str] = []
            for aid in artist_ids:
                genres.extend(g for g in self._genre_cache.get(aid, ()) if g not in genres)
            out.append(
                RawTrack(
                    title=t["name"],
                    artists=tuple(a["name"] for a in t.get("artists", []) if a.get("name")),
                    duration_ms=t.get("duration_ms"),
                    isrc=(t.get("external_ids") or {}).get("isrc"),
                    provider="spotify",
                    provider_id=t["id"],
                    tags=tuple(genres),
                )
            )
        return out

    async def _load_genres(self, client: SpotifyClient, tracks: list[JSON]) -> None:
        """Artist genres become taste tags. Best effort: a failure just means no tags."""
        missing = sorted(
            {
                a["id"]
                for t in tracks
                for a in t.get("artists", [])
                if a.get("id") and a["id"] not in self._genre_cache
            }
        )
        for i in range(0, len(missing), ARTISTS_BATCH):
            batch = missing[i : i + ARTISTS_BATCH]
            try:
                res = await client.get("/artists", ids=",".join(batch))
            except AdapterError:
                return
            for artist in res.get("artists") or []:
                if artist:
                    self._genre_cache[artist["id"]] = tuple(artist.get("genres") or ())


def _valid_track(t: Any) -> JSON | None:
    if not isinstance(t, dict) or not t.get("id") or t.get("is_local"):
        return None
    if t.get("type", "track") != "track":  # skip podcast episodes in playlists
        return None
    return t


def _entry_track(entry: JSON) -> JSON | None:
    # Feb 2026 renamed playlist entry "track" -> "item"; /me/tracks still uses "track".
    return _valid_track(entry.get("item") or entry.get("track"))


def _strip_quotes(s: str) -> str:
    return s.replace('"', "")


def match_score(want: CanonicalTrack, item: JSON) -> float:
    """0..1 similarity of a Spotify search result to the track we're looking for."""
    title = fuzz.token_sort_ratio(want.norm_title, normalize_title(item.get("name", ""))) / 100
    item_artists = {artist_key(a.get("name", "")) for a in item.get("artists", [])}
    want_artists = set(want.norm_artists)
    if want.norm_primary_artist in item_artists:
        artist = 1.0
    elif want_artists & item_artists:
        artist = 0.8
    else:
        artist = 0.0
    if want.duration_ms and item.get("duration_ms"):
        diff = abs(want.duration_ms - item["duration_ms"])
        duration = 1.0 if diff <= 3_000 else max(0.0, 1 - (diff - 3_000) / 30_000)
        return 0.5 * title + 0.35 * artist + 0.15 * duration
    return (0.5 * title + 0.35 * artist) / 0.85
