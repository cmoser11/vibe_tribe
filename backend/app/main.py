import asyncio
import contextlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.api import auth, blend, discover, match, parties, player, services
from app.config import get_settings
from app.db.session import init_dev_db
from app.security.headers import SecurityHeaders
from app.security.ratelimit import RateLimitMiddleware
from app.services.retention import sweep_forever


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    await init_dev_db()
    sweeper = asyncio.create_task(sweep_forever())
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=5.0)) as http:
            app.state.http = http
            yield
    finally:
        sweeper.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sweeper


def _allowed_origins(frontend_origin: str, is_dev: bool) -> list[str]:
    origins = [frontend_origin]
    if is_dev:  # browsers treat localhost and 127.0.0.1 as different origins
        for a, b in (("127.0.0.1", "localhost"), ("localhost", "127.0.0.1")):
            if a in frontend_origin:
                origins.append(frontend_origin.replace(a, b))
    return origins


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Vibe Tribe API",
        version="0.1.0",
        lifespan=lifespan,
        # Interactive docs and the schema are for development (the client is generated
        # from it); production doesn't advertise its API surface.
        docs_url="/docs" if settings.is_dev else None,
        redoc_url=None,
        openapi_url="/openapi.json" if settings.is_dev else None,
    )
    # Starlette runs the last-added middleware first. Rate limiting sits inside CORS so
    # browsers can read a 429.
    if settings.rate_limit_enabled:
        app.add_middleware(RateLimitMiddleware, ip_header=settings.client_ip_header)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_allowed_origins(settings.frontend_origin, settings.is_dev),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Signed cookie holding only the user id and in-flight OAuth state (no tokens).
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="vt_session",
        same_site="lax",
        https_only=not settings.is_dev,
        max_age=60 * 60 * 24 * 30,
    )
    # Outermost: every response, including CORS preflights and 429s, gets the headers.
    app.add_middleware(
        SecurityHeaders, hsts=not settings.is_dev, max_body_bytes=settings.max_body_bytes
    )

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, object]:
        return {
            "status": "ok",
            "features": {
                "apple": settings.feature_apple,
                "audius": settings.feature_audius,
                "soundcloud": settings.feature_soundcloud,
                "spotify": bool(settings.spotify_client_id),
                "youtube": bool(settings.google_client_id),
            },
        }

    app.include_router(blend.router)
    app.include_router(auth.router)
    app.include_router(services.router)
    app.include_router(parties.router)
    app.include_router(player.router)
    app.include_router(discover.router)
    app.include_router(match.router)
    return app


app = create_app()
