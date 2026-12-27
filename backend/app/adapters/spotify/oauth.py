"""Spotify OAuth 2.0 authorization-code flow (confidential client, server-side secret)."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.adapters.base import AdapterError

AUTHORIZE_URL = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"

SCOPES = (
    # read taste
    "playlist-read-private",
    "playlist-read-collaborative",
    "user-library-read",
    "user-top-read",
    # export the blend
    "playlist-modify-private",
    # Party Player (Web Playback SDK + Connect)
    "streaming",
    "user-read-private",
    "user-read-playback-state",
    "user-modify-playback-state",
)


@dataclass(frozen=True, slots=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scope: str


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(SCOPES),
        "state": state,
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


async def _token_request(
    http: httpx.AsyncClient, client_id: str, client_secret: str, data: dict[str, str]
) -> TokenSet:
    basic = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    resp = await http.post(
        TOKEN_URL,
        data=data,
        headers={
            "Authorization": f"Basic {basic}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
    )
    if resp.status_code != 200:
        raise AdapterError(f"Spotify token request failed: {resp.status_code} {resp.text[:200]}")
    body = resp.json()
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token"),
        # Refresh a minute early so in-flight requests don't race expiry.
        expires_at=datetime.now(UTC) + timedelta(seconds=int(body["expires_in"]) - 60),
        scope=body.get("scope", ""),
    )


async def exchange_code(
    http: httpx.AsyncClient, client_id: str, client_secret: str, code: str, redirect_uri: str
) -> TokenSet:
    return await _token_request(
        http,
        client_id,
        client_secret,
        {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri},
    )


async def refresh(
    http: httpx.AsyncClient, client_id: str, client_secret: str, refresh_token: str
) -> TokenSet:
    tokens = await _token_request(
        http,
        client_id,
        client_secret,
        {"grant_type": "refresh_token", "refresh_token": refresh_token},
    )
    # Spotify may or may not rotate the refresh token; keep the old one if not.
    if tokens.refresh_token is None:
        tokens = TokenSet(tokens.access_token, refresh_token, tokens.expires_at, tokens.scope)
    return tokens
