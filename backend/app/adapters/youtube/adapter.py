"""YouTube (and YouTube Music, via the YouTube Data API) implementation of MusicServiceAdapter.

There is no official YouTube Music API. YouTube Music playlists the user owns show up
as ordinary YouTube playlists, and songs liked in YouTube Music land in the "Liked
videos" playlist (id "LL"), which is what `get_library` reads.
"""

from __future__ import annotations

import re

import httpx

from app.adapters.base import (
    AccountCredentials,
    AdapterError,
    LibraryOptions,
    PlaylistSummary,
    TrackRef,
)
from app.adapters.youtube.client import JSON, MAX_PAGE, UNIT_COST, YouTubeClient
from app.adapters.youtube.parse import MUSIC_CATEGORY_ID, parse_iso8601_duration, parse_video
from app.core.matching import match_score
from app.core.models import CanonicalTrack, Provider, RawTrack

LIKED_PLAYLIST_ID = "LL"
FUZZY_ACCEPT = 0.80
OFFICIAL_AUDIO_BONUS = 0.05
# Versions people rarely mean unless they asked for them.
_ALT_VERSION = re.compile(
    r"\b(cover|karaoke|instrumental|nightcore|sped\s*up|slowed|8d|reverb|remix|live|"
    r"tutorial|lesson|reaction)\b",
    re.IGNORECASE,
)
ALT_VERSION_PENALTY = 0.25
# playlists.insert + one playlistItems.insert per song, at 50 units each.
EXPORT_MAX_TRACKS = 150


class YouTubeAdapter:
    id: Provider = "youtube"

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http
        # Search costs 100 units, so never resolve the same song twice per adapter.
        # (Resolved refs are persisted to track_refs by the party flow.)
        self._resolve_cache: dict[str, TrackRef | None] = {}

    def _client(self, acct: AccountCredentials) -> YouTubeClient:
        if acct.provider != "youtube":
            raise ValueError(f"YouTubeAdapter given {acct.provider} credentials")
        return YouTubeClient(acct.access_token, self._http)

    # --- reading taste ------------------------------------------------------------------

    async def list_playlists(self, acct: AccountCredentials) -> list[PlaylistSummary]:
        client = self._client(acct)
        out: list[PlaylistSummary] = []
        async for p in client.paginate(
            "playlists", limit=1000, part="snippet,contentDetails", mine="true"
        ):
            snippet = p.get("snippet", {})
            thumbs = snippet.get("thumbnails", {})
            thumb = (thumbs.get("medium") or thumbs.get("default") or {}).get("url")
            out.append(
                PlaylistSummary(
                    id=p["id"],
                    name=snippet.get("title") or "Untitled",
                    track_count=int(p.get("contentDetails", {}).get("itemCount", 0)),
                    image_url=thumb,
                    owner=snippet.get("channelTitle"),
                )
            )
        return out

    async def get_playlist_tracks(
        self, acct: AccountCredentials, playlist_id: str
    ) -> list[RawTrack]:
        client = self._client(acct)
        video_ids = await self._playlist_video_ids(client, playlist_id, limit=5000)
        return [raw for raw, _ in await self._videos_to_tracks(client, video_ids, music_only=False)]

    async def get_library(self, acct: AccountCredentials, opts: LibraryOptions) -> list[RawTrack]:
        """Liked videos that are music.

        YouTube exposes no "top tracks", so include_top is ignored.
        """
        if not opts.include_saved:
            return []
        client = self._client(acct)
        # Likes mix music with everything else; over-fetch, then keep category "Music".
        video_ids = await self._playlist_video_ids(client, LIKED_PLAYLIST_ID, limit=opts.limit * 2)
        tracks = await self._videos_to_tracks(client, video_ids, music_only=True)
        return [raw for raw, _ in tracks[: opts.limit]]

    # --- cross-service matching -----------------------------------------------------------

    async def resolve_track(
        self, acct: AccountCredentials, track: CanonicalTrack
    ) -> TrackRef | None:
        if track.id in self._resolve_cache:
            return self._resolve_cache[track.id]
        client = self._client(acct)
        primary = track.artists[0] if track.artists else ""
        res = await client.search(
            part="snippet",
            q=f"{primary} {track.title}".strip(),
            type="video",
            videoCategoryId=MUSIC_CATEGORY_ID,
            maxResults=10,
        )
        ids = [i["id"]["videoId"] for i in res.get("items", []) if i.get("id", {}).get("videoId")]
        candidates = await self._videos_to_tracks(client, ids, music_only=False)

        best: tuple[float, str] | None = None
        for raw, official in candidates:
            score = match_score(track, raw)
            if official:
                score += OFFICIAL_AUDIO_BONUS
            if _ALT_VERSION.search(raw.title) and not _ALT_VERSION.search(track.title):
                score -= ALT_VERSION_PENALTY
            score = min(score, 1.0)
            if raw.provider_id and (best is None or score > best[0]):
                best = (score, raw.provider_id)
        ref = (
            TrackRef("youtube", best[1], round(best[0], 3), "search")
            if best and best[0] >= FUZZY_ACCEPT
            else None
        )
        self._resolve_cache[track.id] = ref
        return ref

    # --- writing the blend back -----------------------------------------------------------

    async def export_playlist(
        self, acct: AccountCredentials, name: str, refs: list[TrackRef]
    ) -> str:
        video_ids = [r.provider_id for r in refs if r.provider == "youtube"]
        if len(video_ids) > EXPORT_MAX_TRACKS:
            units = (len(video_ids) + 1) * UNIT_COST["insert"]
            raise AdapterError(
                f"Exporting {len(video_ids)} videos would cost ~{units} of YouTube's 10,000 "
                f"daily quota units; export at most {EXPORT_MAX_TRACKS} at a time"
            )
        client = self._client(acct)
        created = await client.insert(
            "playlists",
            {
                "snippet": {"title": name, "description": "Blended by Vibe Tribe"},
                "status": {"privacyStatus": "private"},
            },
            part="snippet,status",
        )
        playlist_id: str = created["id"]
        # The API has no batch insert: one call (50 units) per video, in order.
        for vid in video_ids:
            await client.insert(
                "playlistItems",
                {
                    "snippet": {
                        "playlistId": playlist_id,
                        "resourceId": {"kind": "youtube#video", "videoId": vid},
                    }
                },
                part="snippet",
            )
        return playlist_id

    # --- helpers --------------------------------------------------------------------------

    async def _playlist_video_ids(
        self, client: YouTubeClient, playlist_id: str, limit: int
    ) -> list[str]:
        ids: list[str] = []
        async for item in client.paginate(
            "playlistItems", limit=limit, part="contentDetails,status", playlistId=playlist_id
        ):
            vid = item.get("contentDetails", {}).get("videoId")
            privacy = item.get("status", {}).get("privacyStatus")
            if vid and privacy not in ("private", "privacyStatusUnspecified"):
                ids.append(vid)
        return ids

    async def _videos_to_tracks(
        self,
        client: YouTubeClient,
        video_ids: list[str],
        *,
        music_only: bool,
    ) -> list[tuple[RawTrack, bool]]:
        """videos.list in batches of 50 (1 unit each).

        Returns (track, is_official_audio) pairs in the original order.
        """
        video_ids = list(dict.fromkeys(video_ids))  # dedupe, keep order
        videos: dict[str, JSON] = {}
        for i in range(0, len(video_ids), MAX_PAGE):
            batch = video_ids[i : i + MAX_PAGE]
            res = await client.list("videos", part="snippet,contentDetails", id=",".join(batch))
            for v in res.get("items", []):
                videos[v["id"]] = v

        out: list[tuple[RawTrack, bool]] = []
        for vid in video_ids:
            v = videos.get(vid)  # missing = deleted or unavailable
            if v is None:
                continue
            snippet = v.get("snippet", {})
            if music_only and snippet.get("categoryId") != MUSIC_CATEGORY_ID:
                continue
            parsed = parse_video(
                snippet.get("title", ""),
                snippet.get("channelTitle", ""),
                snippet.get("description", ""),
            )
            raw = RawTrack(
                title=parsed.title,
                artists=parsed.artists,
                duration_ms=parse_iso8601_duration(v.get("contentDetails", {}).get("duration")),
                provider="youtube",
                provider_id=vid,
            )
            out.append((raw, parsed.is_official_audio))
        return out
