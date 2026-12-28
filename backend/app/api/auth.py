"""Sign in with a music service, and manage linked accounts."""

from __future__ import annotations

import secrets
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select

from app.adapters.base import AdapterError
from app.api.deps import DB, HTTP, CurrentUser
from app.config import get_settings
from app.db.models import ProviderEnum, ServiceAccount
from app.services.accounts import AccountNotLinked, get_account, link_account
from app.services.privacy import delete_user, export_user, revoke_provider_access
from app.services.providers import LinkableProvider, oauth_for

router = APIRouter(prefix="/auth", tags=["auth"])


def _safe_return_path(path: str | None) -> str:
    # Only same-site relative paths: never redirect to an attacker-supplied host.
    if path and path.startswith("/") and not path.startswith("//"):
        return path
    return "/"


@router.get("/{provider}/login")
def login(
    provider: LinkableProvider, request: Request, return_to: str | None = None
) -> RedirectResponse:
    oauth = oauth_for(provider)
    if not oauth.configured():
        raise HTTPException(503, f"{provider} isn't configured: set {oauth.env_hint}")
    state = secrets.token_urlsafe(24)
    request.session["oauth"] = {
        "state": state,
        "provider": provider,
        "return_to": _safe_return_path(return_to),
    }
    return RedirectResponse(oauth.authorize_url(state), status_code=302)


@router.get("/{provider}/callback")
async def callback(
    provider: LinkableProvider,
    request: Request,
    db: DB,
    http: HTTP,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
) -> RedirectResponse:
    settings = get_settings()
    pending = request.session.pop("oauth", None) or {}
    return_to = _safe_return_path(pending.get("return_to"))
    if error:
        return RedirectResponse(
            f"{settings.frontend_origin}{return_to}?{provider}_error={quote(error)}"
        )
    expected = pending.get("state")
    if (
        not code
        or not state
        or not expected
        or pending.get("provider") != provider
        or not secrets.compare_digest(state, expected)
    ):
        raise HTTPException(400, "Invalid OAuth state; please try signing in again")

    oauth = oauth_for(provider)
    try:
        tokens = await oauth.exchange(http, code)
        account_id, display_name = await oauth.identify(http, tokens.access_token)
    except AdapterError as e:
        raise HTTPException(502, str(e)) from e

    user = await link_account(
        db,
        provider=ProviderEnum(provider),
        provider_user_id=account_id,
        display_name=display_name,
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
async def unlink_account(provider: LinkableProvider, user: CurrentUser, db: DB, http: HTTP) -> None:
    """Forget a service's tokens, revoking the grant where the service allows it."""
    try:
        account = await get_account(db, user.id, ProviderEnum(provider))
    except AccountNotLinked:
        return
    await revoke_provider_access(http, account)
    await db.delete(account)
    await db.commit()


@router.get("/me/export")
async def export_my_data(user: CurrentUser, db: DB) -> JSONResponse:
    """Everything Vibe Tribe holds about you, as a JSON download (tokens excluded)."""
    return JSONResponse(
        await export_user(db, user),
        headers={"content-disposition": 'attachment; filename="vibe-tribe-data.json"'},
    )


@router.delete("/me", status_code=204)
async def delete_my_account(request: Request, user: CurrentUser, db: DB, http: HTTP) -> None:
    """Delete your account and data. Parties you host pass to another member."""
    await delete_user(db, http, user)
    request.session.clear()


@router.post("/logout", status_code=204)
def logout(request: Request) -> None:
    request.session.clear()
