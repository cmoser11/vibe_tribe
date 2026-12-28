"""Launch hardening: security headers, size limits, rate limits, production config,
data export, account deletion, ending and expiring parties."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings, get_settings
from app.db.models import Party, PartyStatus
from app.db.session import get_sessionmaker
from app.main import app, create_app
from app.security.ratelimit import RateLimiter, Rule, client_ip
from app.services.privacy import expire_parties
from tests.test_parties import _create

SONGS = "Big Thief - Not\nMitski - Nobody"


def test_security_headers_and_body_limit() -> None:
    with TestClient(app) as c:
        for r in (c.get("/health"), c.get("/nope")):
            assert r.headers["x-content-type-options"] == "nosniff"
            assert r.headers["x-frame-options"] == "DENY"
            assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
            assert "strict-transport-security" not in r.headers  # dev is plain http
        big = "A - B\n" * 600_000  # ~3.6 MB
        r = c.post("/parties", content=big, headers={"content-type": "application/json"})
        assert r.status_code == 413


def test_rate_limiter_windows() -> None:
    rl = RateLimiter((Rule("x", 3, 60, frozenset({"POST"}), None),))
    t = 1_000_040.0  # 20 s into a 60 s window
    assert [rl.check("a", "POST", "/p", t) for _ in range(3)] == [0, 0, 0]
    assert rl.check("a", "POST", "/p", t) == 40  # seconds left in this window
    assert rl.check("a", "POST", "/p", t) == 40  # refusals aren't counted
    assert rl.check("b", "POST", "/p", t) == 0  # per client
    assert rl.check("a", "GET", "/p", t) == 0  # rule doesn't apply
    assert rl.check("a", "POST", "/p", t + 60) == 0  # next window


def test_rate_limit_middleware(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "rate_limit_enabled", True)
    with TestClient(create_app()) as c:
        codes = [
            c.get("/auth/spotify/login", follow_redirects=False).status_code for _ in range(21)
        ]
        assert codes[:20] == [302] * 20 and codes[20] == 429
        r = c.get("/auth/spotify/login", follow_redirects=False)
        assert int(r.headers["retry-after"]) >= 1
        assert r.headers["x-content-type-options"] == "nosniff"
        assert c.get("/health").status_code == 200  # exempt


def test_client_ip_uses_configured_proxy_header() -> None:
    scope = {
        "headers": [(b"x-forwarded-for", b"6.6.6.6, 1.2.3.4")],
        "client": ("10.0.0.1", 1234),
    }
    assert client_ip(scope, "x-forwarded-for") == "1.2.3.4"  # added by our proxy
    assert client_ip(scope, "") == "10.0.0.1"


def test_production_settings_are_checked() -> None:
    good = {
        "env": "prod",
        "session_secret": "s" * 40,
        "token_encryption_key": "k",
        "api_origin": "https://api.vibetribe.app",
        "frontend_origin": "https://vibetribe.app",
        "database_url": "postgresql+asyncpg://u:p@db/vt",
    }
    Settings(**good)  # type: ignore[arg-type]
    for bad, message in (
        ({"session_secret": "short"}, "32 characters"),
        ({"api_origin": "http://api.vibetribe.app"}, "https"),
        ({"api_origin": "https://vibe-api.fly.dev"}, "share a domain"),
        ({"database_url": "sqlite+aiosqlite:///x.db"}, "Postgres"),
    ):
        with pytest.raises(ValueError, match=message):
            Settings(**(good | bad))  # type: ignore[arg-type]


def test_export_and_delete_account() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        code = _create(host, "Hosty")["code"]
        host.post(f"/parties/{code}/contributions", json={"source": "manual", "text": SONGS})
        host.put("/me/profile", json={"discoverable": True})
        solo = _create(host, "Hosty")["code"]  # nobody else here
        guest.post(f"/parties/{code}/join", json={"display_name": "Gia"})

        r = host.get("/auth/me/export")
        assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
        data = r.json()
        assert data["user"]["display_name"] == "Hosty"
        songs = data["parties"][0]["contributions"][0]["songs"]
        assert {"title": "Not", "artists": ["Big Thief"]} in songs
        assert data["matchmaking_profile"]["discoverable"] is True
        assert "token" not in r.text.replace("tokens", "")

        assert host.delete("/auth/me").status_code == 204
        assert host.get("/auth/me").status_code == 401  # signed out
        party = guest.get(f"/parties/{code}").json()
        assert [m["display_name"] for m in party["members"]] == ["Gia"]
        assert party["me"]["is_host"] is True  # hosting passed on
        assert guest.get(f"/parties/{solo}").status_code == 404  # empty party removed


def test_end_party_stops_changes() -> None:
    with TestClient(app) as host, TestClient(app) as late:
        code = _create(host)["code"]
        host.post(f"/parties/{code}/contributions", json={"source": "manual", "text": SONGS})
        assert late.post(f"/parties/{code}/end").status_code == 403
        r = host.post(f"/parties/{code}/end")
        assert r.status_code == 200 and r.json()["status"] == "ended"
        assert late.post(f"/parties/{code}/join", json={"display_name": "L"}).status_code == 409
        r = host.post(f"/parties/{code}/contributions", json={"source": "manual", "text": SONGS})
        assert r.status_code == 409
        assert host.put(f"/parties/{code}/me", json={"lent_providers": []}).status_code == 409
        assert host.post(f"/parties/{code}/blend", json={"length": 5}).status_code == 409


@respx.mock
def test_old_parties_end_then_are_deleted() -> None:
    with TestClient(app) as host:
        code = _create(host)["code"]

        async def run(days: int) -> Party | None:
            async with get_sessionmaker()() as db:
                await expire_parties(
                    db,
                    max_days=14,
                    retention_days=90,
                    now=datetime.now(UTC) + timedelta(days=days),
                )
            async with get_sessionmaker()() as db:
                return await db.scalar(select(Party).where(Party.join_code == code))

        assert (p := asyncio.run(run(1))) is not None and p.status is not PartyStatus.ended
        assert (p := asyncio.run(run(15))) is not None and p.status is PartyStatus.ended
        assert asyncio.run(run(91)) is None
