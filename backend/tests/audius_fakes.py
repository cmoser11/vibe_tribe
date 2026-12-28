"""Builders for Audius API payloads (shapes taken from live api.audius.co responses)."""

from __future__ import annotations

from typing import Any

import httpx

BASE = "https://api.audius.co/v1"


def atrack(
    tid: str,
    title: str,
    artist: str,
    *,
    handle: str | None = None,
    genre: str = "Electronic",
    mood: str = "",
    tags: str = "",
    duration: int = 200,
    **extra: Any,
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": tid,
        "title": title,
        "genre": genre,
        "mood": mood,
        "tags": tags,
        "duration": duration,
        "isrc": None,
        "permalink": f"/{handle or artist.lower()}/{tid}",
        "artwork": {"480x480": f"https://img.example/{tid}.jpg"},
        "is_streamable": True,
        "is_stream_gated": False,
        "is_delete": False,
        "is_available": True,
        "access": {"stream": True, "download": False},
        "user": {"id": f"u_{artist}", "name": artist, "handle": handle or artist.lower()},
    }
    d.update(extra)
    return d


def data(items: Any) -> dict[str, Any]:
    return {"data": items}


def search_router(results: dict[str, list[dict[str, Any]]]) -> Any:
    """respx side effect: /tracks/search answers by (lowercased) query."""

    def handler(request: httpx.Request) -> httpx.Response:
        q = request.url.params.get("query", "").lower()
        for key, items in results.items():
            if key.lower() == q:
                return httpx.Response(200, json=data(items))
        return httpx.Response(200, json=data([]))

    return handler
