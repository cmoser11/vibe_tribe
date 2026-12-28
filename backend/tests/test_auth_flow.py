from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.adapters.spotify.oauth import TOKEN_URL, TokenSet
from app.db.models import Base, ProviderEnum, ServiceAccount
from app.main import app
from app.security.crypto import get_cipher
from app.services.accounts import get_credentials, link_account
from tests.spotify_fakes import API, page


def _login(client: TestClient, return_to: str = "/party/new") -> str:
    r = client.get(f"/auth/spotify/login?return_to={return_to}", follow_redirects=False)
    assert r.status_code == 302
    loc = urlparse(r.headers["location"])
    assert loc.netloc == "accounts.spotify.com"
    q = parse_qs(loc.query)
    assert q["redirect_uri"] == ["http://127.0.0.1:8000/auth/spotify/callback"]
    assert "playlist-read-private" in q["scope"][0] and "streaming" in q["scope"][0]
    return q["state"][0]


@respx.mock
def test_full_spotify_sign_in_then_read_playlists() -> None:
    respx.post(TOKEN_URL).respond(
        json={"access_token": "acc1", "refresh_token": "ref1", "expires_in": 3600, "scope": "x"}
    )
    respx.get(f"{API}/me").respond(json={"id": "spotify_user_1", "display_name": "Alex"})
    respx.get(f"{API}/me/playlists").respond(
        json=page([{"id": "p1", "name": "Mix", "items": {"total": 4}, "images": []}])
    )

    with TestClient(app) as client:
        assert client.get("/auth/me").status_code == 401
        state = _login(client)
        r = client.get(f"/auth/spotify/callback?code=abc&state={state}", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"] == "http://127.0.0.1:3000/party/new"

        me = client.get("/auth/me").json()
        assert me["display_name"] == "Alex"
        assert me["accounts"] == [
            {"provider": "spotify", "provider_user_id": "spotify_user_1", "has_premium": False}
        ]

        r = client.patch("/auth/accounts/spotify", json={"has_premium": True})
        assert r.status_code == 200 and r.json()["has_premium"] is True

        pls = client.get("/services/spotify/playlists")
        assert pls.status_code == 200, pls.text
        assert pls.json()[0]["name"] == "Mix"
        assert respx.calls.last.request.headers["authorization"] == "Bearer acc1"

        # Signing in again with the same Spotify account reuses the user.
        state = _login(client)
        client.get(f"/auth/spotify/callback?code=def&state={state}", follow_redirects=False)
        assert client.get("/auth/me").json()["id"] == me["id"]

        assert client.post("/auth/logout").status_code == 204
        assert client.get("/auth/me").status_code == 401
        assert client.get("/services/spotify/playlists").status_code == 401


def test_callback_rejects_bad_state_and_unsafe_return_paths() -> None:
    with TestClient(app) as client:
        _login(client)
        r = client.get("/auth/spotify/callback?code=abc&state=forged", follow_redirects=False)
        assert r.status_code == 400

        state = _login(client, return_to="//evil.example.com")
        r = client.get(
            f"/auth/spotify/callback?error=access_denied&state={state}", follow_redirects=False
        )
        assert r.headers["location"] == "http://127.0.0.1:3000/?spotify_error=access_denied"


async def test_expired_access_token_is_refreshed_and_stored_encrypted() -> None:
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async with sessions() as db, httpx.AsyncClient() as http:
        user = await link_account(
            db,
            provider=ProviderEnum.spotify,
            provider_user_id="u1",
            display_name="Bea",
            tokens=TokenSet(
                "old_access", "the_refresh", datetime.now(UTC) - timedelta(minutes=1), ""
            ),
            current_user_id=None,
        )
        account = await db.get(
            ServiceAccount,
            (
                await db.scalars(
                    ServiceAccount.__table__.select().with_only_columns(ServiceAccount.id)
                )
            ).one(),
        )
        assert account is not None
        assert b"old_access" not in (account.access_token_enc or b"")
        assert b"the_refresh" not in (account.refresh_token_enc or b"")

        with respx.mock:
            refresh = respx.post(TOKEN_URL).respond(
                json={"access_token": "new_access", "expires_in": 3600}
            )
            creds = await get_credentials(db, http, user.id, ProviderEnum.spotify)
        assert refresh.called
        assert b"grant_type=refresh_token" in refresh.calls.last.request.content
        assert creds.access_token == "new_access"
        # Spotify didn't rotate the refresh token, so the old one is kept.
        assert get_cipher().decrypt(account.refresh_token_enc or b"") == "the_refresh"

        # Still fresh: no second refresh.
        with respx.mock:
            again = respx.post(TOKEN_URL)
            assert (
                await get_credentials(db, http, user.id, ProviderEnum.spotify)
            ).access_token == "new_access"
            assert not again.called
    await engine.dispose()


def test_login_needs_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "spotify_client_id", "")
    with TestClient(app) as client:
        assert client.get("/auth/spotify/login", follow_redirects=False).status_code == 503


GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO = "https://openidconnect.googleapis.com/v1/userinfo"


@respx.mock
def test_youtube_links_to_the_signed_in_spotify_user() -> None:
    respx.post(TOKEN_URL).respond(
        json={"access_token": "sp_acc", "refresh_token": "sp_ref", "expires_in": 3600}
    )
    respx.get(f"{API}/me").respond(json={"id": "sp_user_2", "display_name": "Cam"})
    google_token = respx.post(GOOGLE_TOKEN).respond(
        json={"access_token": "g_acc", "refresh_token": "g_ref", "expires_in": 3599}
    )
    respx.get(GOOGLE_USERINFO).respond(json={"sub": "google-123", "name": "Cam G"})
    respx.get("https://www.googleapis.com/youtube/v3/playlists").respond(
        json={
            "items": [
                {"id": "PL1", "snippet": {"title": "Gym"}, "contentDetails": {"itemCount": 3}}
            ]
        }
    )

    with TestClient(app) as client:
        state = _login(client)
        client.get(f"/auth/spotify/callback?code=a&state={state}", follow_redirects=False)
        user_id = client.get("/auth/me").json()["id"]

        r = client.get("/auth/youtube/login", follow_redirects=False)
        q = parse_qs(urlparse(r.headers["location"]).query)
        assert urlparse(r.headers["location"]).netloc == "accounts.google.com"
        assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"]
        assert q["redirect_uri"] == ["http://127.0.0.1:8000/auth/youtube/callback"]
        assert "https://www.googleapis.com/auth/youtube.readonly" in q["scope"][0]

        r = client.get(
            f"/auth/youtube/callback?code=g&state={q['state'][0]}", follow_redirects=False
        )
        assert r.status_code == 302
        assert b"client_secret=test-google-secret" in google_token.calls.last.request.content

        me = client.get("/auth/me").json()
        assert me["id"] == user_id
        assert sorted(a["provider"] for a in me["accounts"]) == ["spotify", "youtube"]

        pls = client.get("/services/youtube/playlists")
        assert pls.status_code == 200 and pls.json()[0]["name"] == "Gym"
        assert respx.calls.last.request.headers["authorization"] == "Bearer g_acc"

        revoke = respx.post("https://oauth2.googleapis.com/revoke").respond(200)
        assert client.delete("/auth/accounts/youtube").status_code == 204
        assert revoke.called  # Google's grant is revoked, not just forgotten
        assert client.get("/services/youtube/playlists").status_code == 409


def test_state_from_one_provider_is_rejected_by_another() -> None:
    with TestClient(app) as client:
        state = _login(client)  # issued for Spotify
        r = client.get(f"/auth/youtube/callback?code=x&state={state}", follow_redirects=False)
        assert r.status_code == 400


def test_error_param_is_url_encoded_in_redirect() -> None:
    with TestClient(app) as client:
        _login(client)
        r = client.get("/auth/spotify/callback?error=bad%26admin%3D1", follow_redirects=False)
        assert r.headers["location"].endswith("?spotify_error=bad%26admin%3D1")


def test_unknown_provider_is_rejected() -> None:
    with TestClient(app) as client:
        assert client.get("/auth/napster/login", follow_redirects=False).status_code == 422
        # Signed-out requests fail auth before the provider is even looked at.
        assert client.get("/services/napster/playlists").status_code == 401
