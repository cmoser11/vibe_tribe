"""Sign in with a music service, and manage linked accounts."""

from __future__ import annotations

import secrets
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.adapters.base import AdapterError
from app.adapters.spotify import SpotifyClient
from app.adapters.spotify import oauth as spotify_oauth
from app.api.deps import DB, HTTP, CurrentUser
from app.config import get_settings
from app.db.models import ProviderEnum, ServiceAccount
from app.services.accounts import AccountNotLinked, get_account, link_account

router = APIRouter(prefix="/auth", tags=["auth"])

LinkableProvider = Literal["spotify", "youtube", "apple"]


def _safe_return_path(path: str | None) -> str:
    # Only same-site relative paths: never redirect to an attacker-supplied host.
    if path and path.startswith("/") and not path.startswith("//"):
        return path
    return "/"


@router.get("/spotify/login")
def spotify_login(request: Request, return_to: str | None = None) -> RedirectResponse:
    settings = get_settings()
    if not settings.spotify_client_id or not settings.spotify_client_secret:
        raise HTTPException(503, "Spotify isn't configured: set VT_SPOTIFY_CLIENT_ID/SECRET")
    state = secrets.token_urlsafe(24)
    request.session["oauth_state"] = state
    request.session["return_to"] = _safe_return_path(return_to)
    url = spotify_oauth.authorize_url(
        settings.spotify_client_id, settings.spotify_redirect_uri, state
    )
    return RedirectResponse(url, status_code=302)


@router.get("/spotify/callback")
async def spotify_callback(
    request: Request,
    db: DB,
    http: HTTP,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    expected = request.session.pop("oauth_state", None)
    return_to = request.session.pop("return_to", "/")
    if error:
        return RedirectResponse(f"{settings.frontend_origin}{return_to}?spotify_error={error}")
    if not code or not state or not expected or not secrets.compare_digest(state, expected):
        raise HTTPException(400, "Invalid OAuth state; please try signing in again")

    try:
        tokens = await spotify_oauth.exchange_code(
            http,
            settings.spotify_client_id,
            settings.spotify_client_secret,
            code,
            settings.spotify_redirect_uri,
        )
        me = await SpotifyClient(tokens.access_token, http).get("/me")
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e

    user = await link_account(
        db,
        provider=ProviderEnum.spotify,
        provider_user_id=me["id"],
        display_name=me.get("display_name") or me["id"],
        tokens=tokens,
        current_user_id=request.session.get("user_id"),
    )
    request.session["user_id"] = user.id
    return RedirectResponse(f"{settings.frontend_origin}{return_to}", status_code=302)


class AccountOut(BaseModel):
    provider: str
    provider_user_id: str
    has_premium: bool


class MeOut(BaseModel):
    id: str
    display_name: str
    accounts: list[AccountOut]


@router.get("/me")
async def me(user: CurrentUser, db: DB) -> MeOut:
    accounts = (
        await db.scalars(select(ServiceAccount).where(ServiceAccount.user_id == user.id))
    ).all()
    return MeOut(
        id=user.id,
        display_name=user.display_name,
        accounts=[
            AccountOut(
                provider=a.provider.value,
                provider_user_id=a.provider_user_id,
                has_premium=a.has_premium,
            )
            for a in accounts
            if a.access_token_enc is not None
        ],
    )


class AccountPatch(BaseModel):
    # Spotify removed `product` from GET /me in 2026, so the API can't tell us whether
    # someone has Premium. Users declare it; the Party Player verifies on first playback.
    has_premium: bool


@router.patch("/accounts/{provider}")
async def update_account(
    provider: LinkableProvider, body: AccountPatch, user: CurrentUser, db: DB
) -> AccountOut:
    try:
        account = await get_account(db, user.id, ProviderEnum(provider))
    except AccountNotLinked as e:
        raise HTTPException(404, f"No linked {provider} account") from e
    account.has_premium = body.has_premium
    await db.commit()
    return AccountOut(
        provider=provider, provider_user_id=account.provider_user_id, has_premium=body.has_premium
    )


@router.delete("/accounts/{provider}", status_code=204)
async def unlink_account(provider: LinkableProvider, user: CurrentUser, db: DB) -> None:
    """Forget a service's tokens. Revoke app access fully in that service's settings."""
    try:
        account = await get_account(db, user.id, ProviderEnum(provider))
    except AccountNotLinked:
        return
    await db.delete(account)
    await db.commit()


@router.post("/logout", status_code=204)
def logout(request: Request) -> None:
    request.session.clear()
