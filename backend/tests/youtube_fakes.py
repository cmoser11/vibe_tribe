"""Builders for YouTube Data API v3 payloads."""

from typing import Any

API = "https://www.googleapis.com/youtube/v3"


def video(
    vid: str,
    title: str,
    channel: str,
    duration: str = "PT3M20S",
    category: str = "10",
    description: str = "",
) -> dict[str, Any]:
    return {
        "id": vid,
        "snippet": {
            "title": title,
            "channelTitle": channel,
            "categoryId": category,
            "description": description,
        },
        "contentDetails": {"duration": duration},
    }


def playlist_item(vid: str, privacy: str = "public") -> dict[str, Any]:
    return {"contentDetails": {"videoId": vid}, "status": {"privacyStatus": privacy}}


def page(items: list[Any], next_token: str | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"items": items}
    if next_token:
        body["nextPageToken"] = next_token
    return body


def api_error(reason: str, code: int = 403) -> dict[str, Any]:
    return {"error": {"code": code, "errors": [{"reason": reason}]}}
