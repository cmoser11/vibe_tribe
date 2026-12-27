"""Linking service accounts to users, and handing out fresh access tokens."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import AccountCredentials
from app.adapters.spotify import oauth as spotify_oauth
from app.config import get_settings
from app.db.models import ProviderEnum, ServiceAccount, User
from app.security.crypto import get_cipher


class AccountNotLinked(Exception):
    pass


async def link_account(
    db: AsyncSession,
    *,
    provider: ProviderEnum,
    provider_user_id: str,
    display_name: str,
    tokens: spotify_oauth.TokenSet,
    current_user_id: str | None,
) -> User:
    """Attach (or refresh) a service account. Signs up a new user on first login."""
    cipher = get_cipher()
    account = await db.scalar(
        select(ServiceAccount).where(
            ServiceAccount.provider == provider,
            ServiceAccount.provider_user_id == provider_user_id,
        )
    )
    if account is None:
        if current_user_id:
            user = await db.get(User, current_user_id)
        else:
            user = None
        if user is None:
            user = User(display_name=display_name[:100] or "Music fan")
            db.add(user)
            await db.flush()
        account = ServiceAccount(
            user_id=user.id, provider=provider, provider_user_id=provider_user_id
        )
        db.add(account)
    else:
        user = await db.get(User, account.user_id)
        assert user is not None

    account.access_token_enc = cipher.encrypt(tokens.access_token)
    if tokens.refresh_token:
        account.refresh_token_enc = cipher.encrypt(tokens.refresh_token)
    account.access_expires_at = tokens.expires_at
    account.scopes = tokens.scope
    await db.commit()
    return user


async def get_account(db: AsyncSession, user_id: str, provider: ProviderEnum) -> ServiceAccount:
    account = await db.scalar(
        select(ServiceAccount).where(
            ServiceAccount.user_id == user_id, ServiceAccount.provider == provider
        )
    )
    if account is None or account.access_token_enc is None:
        raise AccountNotLinked(provider.value)
    return account


async def get_credentials(
    db: AsyncSession, http: httpx.AsyncClient, user_id: str, provider: ProviderEnum
) -> AccountCredentials:
    """Decrypted credentials, refreshing the access token first if it has expired."""
    account = await get_account(db, user_id, provider)
    cipher = get_cipher()
    expires = account.access_expires_at
    if expires is not None and expires.tzinfo is None:  # SQLite drops tz info
        expires = expires.replace(tzinfo=UTC)

    if expires is None or expires <= datetime.now(UTC):
        if account.refresh_token_enc is None:
            raise AccountNotLinked(provider.value)
        await _refresh(db, http, account, cipher.decrypt(account.refresh_token_enc))

    assert account.access_token_enc is not None
    return AccountCredentials(
        provider=provider.value,
        access_token=cipher.decrypt(account.access_token_enc),
        account_id=account.provider_user_id,
        has_premium=account.has_premium,
    )


async def _refresh(
    db: AsyncSession, http: httpx.AsyncClient, account: ServiceAccount, refresh_token: str
) -> None:
    settings = get_settings()
    if account.provider is ProviderEnum.spotify:
        tokens = await spotify_oauth.refresh(
            http, settings.spotify_client_id, settings.spotify_client_secret, refresh_token
        )
    else:
        raise AccountNotLinked(account.provider.value)
    cipher = get_cipher()
    account.access_token_enc = cipher.encrypt(tokens.access_token)
    if tokens.refresh_token:
        account.refresh_token_enc = cipher.encrypt(tokens.refresh_token)
    account.access_expires_at = tokens.expires_at
    await db.commit()
