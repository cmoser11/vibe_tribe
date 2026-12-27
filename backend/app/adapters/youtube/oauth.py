"""Google OAuth 2.0 for the YouTube Data API (web server flow, offline access)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx

from app.adapters.base import AdapterError, TokenSet

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"

SCOPES = (
    "openid",
    "profile",
    # read playlists and liked videos
    "https://www.googleapis.com/auth/youtube.readonly",
    # create the exported blend playlist (sensitive scope: needs Google verification to launch)
    "https://www.googleapis.com/auth/youtube",
)


def authorize_url(client_id: str, redirect_uri: str, state: str) -> str:
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": " ".join(SCOPES),
        "state": state,
        # offline + consent: Google only returns a refresh token this way.
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
    }
    return f"{AUTHORIZE_URL}?{urlencode(query)}"


async def _token_request(http: httpx.AsyncClient, data: dict[str, str]) -> TokenSet:
    resp = await http.post(TOKEN_URL, data=data)
    if resp.status_code != 200:
        raise AdapterError(f"Google token request failed: {resp.status_code} {resp.text[:200]}")
    body = resp.json()
    return TokenSet(
        access_token=body["access_token"],
        refresh_token=body.get("refresh_token"),
        expires_at=datetime.now(UTC) + timedelta(seconds=int(body["expires_in"]) - 60),
        scope=body.get("scope", ""),
    )


async def exchange_code(
    http: httpx.AsyncClient, client_id: str, client_secret: str, code: str, redirect_uri: str
) -> TokenSet:
    return await _token_request(
        http,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": redirect_uri,
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )


async def refresh(
    http: httpx.AsyncClient, client_id: str, client_secret: str, refresh_token: str
) -> TokenSet:
    tokens = await _token_request(
        http,
        {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": client_id,
            "client_secret": client_secret,
        },
    )
    if tokens.refresh_token is None:  # Google doesn't rotate refresh tokens
        tokens = TokenSet(tokens.access_token, refresh_token, tokens.expires_at, tokens.scope)
    return tokens


async def identify(http: httpx.AsyncClient, access_token: str) -> tuple[str, str]:
    """(stable Google account id, display name)."""
    resp = await http.get(USERINFO_URL, headers={"Authorization": f"Bearer {access_token}"})
    if resp.status_code != 200:
        raise AdapterError(f"Google userinfo failed: {resp.status_code}")
    info = resp.json()
    return str(info["sub"]), str(info.get("name") or "YouTube listener")
