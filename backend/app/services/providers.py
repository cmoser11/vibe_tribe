"""Registry of linkable music services: how to sign in to each, and its adapter.

Adding a service (e.g. Apple Music) means one OAuth class and one adapter here; the
generic /auth/{provider} and /services/{provider} routes pick it up.
"""

from __future__ import annotations

from typing import Literal, Protocol

import httpx

from app.adapters.base import MusicServiceAdapter, TokenSet
from app.adapters.spotify import SpotifyAdapter, SpotifyClient
from app.adapters.spotify import oauth as spotify_oauth
from app.adapters.youtube import YouTubeAdapter
from app.adapters.youtube import oauth as google_oauth
from app.config import Settings, get_settings

LinkableProvider = Literal["spotify", "youtube"]
LINKABLE: tuple[LinkableProvider, ...] = ("spotify", "youtube")


class OAuthProvider(Protocol):
    name: LinkableProvider
    env_hint: str

    def configured(self) -> bool: ...
    def authorize_url(self, state: str) -> str: ...
    async def exchange(self, http: httpx.AsyncClient, code: str) -> TokenSet: ...
    async def refresh(self, http: httpx.AsyncClient, refresh_token: str) -> TokenSet: ...
    async def identify(self, http: httpx.AsyncClient, access_token: str) -> tuple[str, str]: ...


class SpotifyOAuth:
    name: LinkableProvider = "spotify"
    env_hint = "VT_SPOTIFY_CLIENT_ID / VT_SPOTIFY_CLIENT_SECRET"

    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def configured(self) -> bool:
        return bool(self.s.spotify_client_id and self.s.spotify_client_secret)

    def authorize_url(self, state: str) -> str:
        return spotify_oauth.authorize_url(
            self.s.spotify_client_id, self.s.redirect_uri("spotify"), state
        )

    async def exchange(self, http: httpx.AsyncClient, code: str) -> TokenSet:
        return await spotify_oauth.exchange_code(
            http,
            self.s.spotify_client_id,
            self.s.spotify_client_secret,
            code,
            self.s.redirect_uri("spotify"),
        )

    async def refresh(self, http: httpx.AsyncClient, refresh_token: str) -> TokenSet:
        return await spotify_oauth.refresh(
            http, self.s.spotify_client_id, self.s.spotify_client_secret, refresh_token
        )

    async def identify(self, http: httpx.AsyncClient, access_token: str) -> tuple[str, str]:
        me = await SpotifyClient(access_token, http).get("/me")
        return str(me["id"]), str(me.get("display_name") or me["id"])


class GoogleOAuth:
    name: LinkableProvider = "youtube"
    env_hint = "VT_GOOGLE_CLIENT_ID / VT_GOOGLE_CLIENT_SECRET"

    def __init__(self, settings: Settings) -> None:
        self.s = settings

    def configured(self) -> bool:
        return bool(self.s.google_client_id and self.s.google_client_secret)

    def authorize_url(self, state: str) -> str:
        return google_oauth.authorize_url(
            self.s.google_client_id, self.s.redirect_uri("youtube"), state
        )

    async def exchange(self, http: httpx.AsyncClient, code: str) -> TokenSet:
        return await google_oauth.exchange_code(
            http,
            self.s.google_client_id,
            self.s.google_client_secret,
            code,
            self.s.redirect_uri("youtube"),
        )

    async def refresh(self, http: httpx.AsyncClient, refresh_token: str) -> TokenSet:
        return await google_oauth.refresh(
            http, self.s.google_client_id, self.s.google_client_secret, refresh_token
        )

    async def identify(self, http: httpx.AsyncClient, access_token: str) -> tuple[str, str]:
        return await google_oauth.identify(http, access_token)


def oauth_for(provider: str) -> OAuthProvider:
    settings = get_settings()
    if provider == "spotify":
        return SpotifyOAuth(settings)
    if provider == "youtube":
        return GoogleOAuth(settings)
    raise KeyError(provider)


def adapter_for(provider: LinkableProvider, http: httpx.AsyncClient) -> MusicServiceAdapter:
    if provider == "spotify":
        return SpotifyAdapter(http)
    return YouTubeAdapter(http)
