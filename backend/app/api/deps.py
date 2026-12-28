from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.db.session import get_db

DB = Annotated[AsyncSession, Depends(get_db)]


def get_http(request: Request) -> httpx.AsyncClient:
    http: httpx.AsyncClient = request.app.state.http
    return http


HTTP = Annotated[httpx.AsyncClient, Depends(get_http)]


async def current_user(request: Request, db: DB) -> User:
    user_id = request.session.get("user_id")
    user = await db.get(User, user_id) if user_id else None
    if user is None:
        raise HTTPException(401, "Not signed in")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def optional_user(request: Request, db: DB) -> User | None:
    user_id = request.session.get("user_id")
    return await db.get(User, user_id) if user_id else None


MaybeUser = Annotated[User | None, Depends(optional_user)]
