"""Linking service accounts to users, and handing out fresh access tokens."""

from __future__ import annotations

from datetime import UTC, datetime

import httpx
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import AccountCredentials, TokenSet
from app.db.models import (
    Contribution,
    Party,
    PartyInvite,
    PartyMember,
    ProviderEnum,
    ServiceAccount,
    TasteProfile,
    User,
)
from app.security.crypto import get_cipher
from app.services.providers import oauth_for


class AccountNotLinked(Exception):
    pass


async def link_account(
    db: AsyncSession,
    *,
    provider: ProviderEnum,
    provider_user_id: str,
    display_name: str,
    tokens: TokenSet,
    current_user_id: str | None,
) -> User:
    """Attach (or refresh) a service account. Signs up a new user on first login.

    If the account already belongs to someone and the current user is a guest, the
    guest is merged into that user, so signing in mid-party keeps your place.
    """
    cipher = get_cipher()
    current = await db.get(User, current_user_id) if current_user_id else None
    account = await db.scalar(
        select(ServiceAccount).where(
            ServiceAccount.provider == provider,
            ServiceAccount.provider_user_id == provider_user_id,
        )
    )
    if account is None:
        user = current
        if user is None:
            user = User(display_name=display_name[:100] or "Music fan")
            db.add(user)
            await db.flush()
        user.is_guest = False  # a linked account makes this a real profile
        account = ServiceAccount(
            user_id=user.id, provider=provider, provider_user_id=provider_user_id
        )
        db.add(account)
    else:
        owner = await db.get(User, account.user_id)
        assert owner is not None
        if current is not None and current.is_guest and current.id != owner.id:
            await _merge_guest(db, guest=current, into=owner)
        user = owner

    account.access_token_enc = cipher.encrypt(tokens.access_token)
    if tokens.refresh_token:
        account.refresh_token_enc = cipher.encrypt(tokens.refresh_token)
    account.access_expires_at = tokens.expires_at
    account.scopes = tokens.scope
    await db.commit()
    return user


async def _merge_guest(db: AsyncSession, *, guest: User, into: User) -> None:
    """Move a guest's parties (membership, contributions, host role) to a real user."""
    guest_members = (
        await db.scalars(select(PartyMember).where(PartyMember.user_id == guest.id))
    ).all()
    for gm in guest_members:
        existing = await db.scalar(
            select(PartyMember).where(
                PartyMember.party_id == gm.party_id, PartyMember.user_id == into.id
            )
        )
        if existing is None:
            gm.user_id = into.id
        else:
            await db.execute(
                update(Contribution)
                .where(Contribution.member_id == gm.id)
                .values(member_id=existing.id)
            )
            await db.delete(gm)
    await db.execute(update(Party).where(Party.host_id == guest.id).values(host_id=into.id))
    # Matchmaking: keep the guest's profile if the account has none; move invites.
    if await db.get(TasteProfile, into.id) is None:
        await db.execute(
            update(TasteProfile).where(TasteProfile.user_id == guest.id).values(user_id=into.id)
        )
    else:
        await db.execute(delete(TasteProfile).where(TasteProfile.user_id == guest.id))
    await db.execute(
        update(PartyInvite).where(PartyInvite.from_user_id == guest.id).values(from_user_id=into.id)
    )
    await db.execute(
        update(PartyInvite).where(PartyInvite.to_user_id == guest.id).values(to_user_id=into.id)
    )
    await db.flush()
    await db.delete(guest)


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
    try:
        provider = oauth_for(account.provider.value)
    except KeyError as e:
        raise AccountNotLinked(account.provider.value) from e
    tokens = await provider.refresh(http, refresh_token)
    cipher = get_cipher()
    account.access_token_enc = cipher.encrypt(tokens.access_token)
    if tokens.refresh_token:
        account.refresh_token_enc = cipher.encrypt(tokens.refresh_token)
    account.access_expires_at = tokens.expires_at
    await db.commit()
