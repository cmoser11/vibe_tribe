"""Builders for Spotify API payloads in their post-2026 shape."""

from typing import Any

API = "https://api.spotify.com/v1"


def track(
    tid: str,
    name: str,
    artist: str,
    artist_id: str = "",
    isrc: str | None = None,
    ms: int = 200_000,
    **extra: Any,
) -> dict[str, Any]:
    return {
        "id": tid,
        "type": "track",
        "name": name,
        "duration_ms": ms,
        "artists": [{"id": artist_id or f"art_{artist.lower()}", "name": artist}],
        "external_ids": {"isrc": isrc} if isrc else {},
        "is_local": False,
        **extra,
    }


def page(items: list[Any], next_url: str | None = None, total: int | None = None) -> dict[str, Any]:
    return {"items": items, "next": next_url, "total": total if total is not None else len(items)}
