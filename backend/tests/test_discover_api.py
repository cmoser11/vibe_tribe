import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import respx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.adapters.soundcloud import SoundCloud
from app.config import get_settings
from app.db.models import Contribution, Party, ProviderEnum
from app.db.session import get_sessionmaker
from app.main import app
from app.services.retention import purge_session_data
from tests.audius_fakes import BASE, atrack, data, search_router
from tests.test_parties import _create


@pytest.fixture(autouse=True)
def audius_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    s = get_settings()
    monkeypatch.setattr(s, "feature_audius", True)
    monkeypatch.setattr(s, "audius_app_name", "vt-test")
    yield


def _mock_profile() -> None:
    respx.get(f"{BASE}/users/handle/kaia").respond(
        json=data({"id": "U1", "handle": "kaia", "name": "Kaia", "track_count": 2})
    )
    respx.get(f"{BASE}/users/handle/nobody").respond(404, json={"error": "Not Found"})
    respx.get(f"{BASE}/users/U1/playlists").respond(
        json=data([{"id": "P1", "playlist_name": "Late night", "track_count": 1, "artwork": {}}])
    )
    respx.get(f"{BASE}/users/U1/library/tracks").respond(
        json=data([{"item": atrack("f1", "Glow", "Mira", tags="lofi,chill", genre="Lo-Fi")}])
    )
    respx.get(f"{BASE}/users/U1/tracks").respond(
        json=data([atrack("t1", "Night Drive", "Kaia", tags="lofi", genre="Lo-Fi")])
    )


@respx.mock
def test_audius_party_plays_for_everyone_without_lending() -> None:
    _mock_profile()
    respx.get(f"{BASE}/tracks/search").mock(side_effect=search_router({}))
    with TestClient(app) as host:
        code = _create(host)["code"]
        prof = host.get("/audius/users/@kaia").json()
        assert prof["id"] == "U1" and prof["playlists"][0]["name"] == "Late night"
        assert host.get("/audius/users/nobody").status_code == 404

        r = host.post(
            f"/parties/{code}/contributions",
            json={
                "source": "library",
                "provider": "audius",
                "audius_user_id": "U1",
                "audius_handle": "kaia",
            },
        )
        assert r.status_code == 201, r.text
        assert r.json()["contribution"]["label"] == "Audius · @kaia"

        # Nobody lent a subscription, yet Audius songs are playable.
        r = host.post(f"/parties/{code}/blend", json={"length": 10})
        assert r.status_code == 200, r.text
        entries = r.json()["party"]["blend"]["entries"]
        assert {e["provider"] for e in entries} == {"audius"}
        assert all(e["lender_member_id"] is None for e in entries)

        player = host.get(f"/parties/{code}/player").json()
        assert player["audius_app_name"] == "vt-test"
        assert player["queue"][0]["alternates"].keys() == {"audius"}


@respx.mock
def test_pasted_song_resolves_to_the_artists_audius_upload() -> None:
    respx.get(f"{BASE}/tracks/search").mock(
        side_effect=search_router({"Kaia Night Drive": [atrack("t1", "Night Drive", "Kaia")]})
    )
    with TestClient(app) as host:
        code = _create(host)["code"]
        host.post(
            f"/parties/{code}/contributions",
            json={"source": "manual", "text": "Kaia - Night Drive\nTaylor Swift - Shake It Off"},
        )
        r = host.post(f"/parties/{code}/blend", json={"length": 10})
        assert r.status_code == 200, r.text
        body = r.json()
        assert [e["title"] for e in body["party"]["blend"]["entries"]] == ["Night Drive"]
        assert body["stats"]["resolved"] == 1


@respx.mock
def test_discover_suggests_new_audius_songs_and_adds_them() -> None:
    _mock_profile()
    respx.get(f"{BASE}/tracks/t1/related").respond(
        json=data(
            [
                atrack("r1", "Slow Tide", "Ola", tags="lofi,chill"),
                atrack("t1", "Night Drive", "Kaia"),
            ]
        )
    )
    respx.get(f"{BASE}/tracks/f1/related").respond(json=data([]))
    respx.get(f"{BASE}/tracks/search").mock(
        side_effect=search_router(
            {
                "Kaia": [
                    atrack("t2", "Sunrise", "Kaia", tags="lofi"),
                    atrack("t1", "Night Drive", "Kaia"),
                ],
                "lofi": [atrack("s1", "Tape Hiss", "Rue", tags="lofi")],
            }
        )
    )
    respx.get(f"{BASE}/tracks/trending").respond(
        json=data([atrack("tr1", "Hot", "DJ", genre="Lo-Fi")])
    )
    respx.get(f"{BASE}/tracks").respond(json=data([atrack("r1", "Slow Tide", "Ola", tags="lofi")]))
    with TestClient(app) as host, TestClient(app) as guest:
        code = _create(host)["code"]
        host.post(
            f"/parties/{code}/contributions",
            json={"source": "library", "provider": "audius", "audius_user_id": "U1"},
        )
        assert guest.get(f"/parties/{code}/discover").status_code == 403

        r = host.get(f"/parties/{code}/discover")
        assert r.status_code == 200, r.text
        body = r.json()
        ids = [s["id"] for s in body["suggestions"]]
        assert "t1" not in ids  # already in the party
        assert {"r1", "t2", "s1"} <= set(ids)
        assert body["seed_artists"][0] in {"Kaia", "Mira"}
        assert all(s["can_add"] for s in body["suggestions"])

        r = host.post(f"/parties/{code}/discover/add", json={"track_id": "r1"})
        assert r.status_code == 201, r.text
        assert (
            host.post(f"/parties/{code}/discover/add", json={"track_id": "r1"}).status_code == 409
        )
        me = host.get(f"/parties/{code}").json()
        labels = [c["label"] for m in me["members"] for c in m["contributions"]]
        assert "Discovered on Audius" in labels


@respx.mock
def test_soundcloud_discovery_is_separate_and_off_without_credentials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with TestClient(app) as host:
        code = _create(host)["code"]
        host.post(
            f"/parties/{code}/contributions",
            json={"source": "manual", "text": "Kaia - Night Drive"},
        )
        off = host.get(f"/parties/{code}/discover?source=soundcloud").json()
        assert off["suggestions"] == [] and "isn't connected" in off["note"]

        s = get_settings()
        monkeypatch.setattr(s, "soundcloud_client_id", "id")
        monkeypatch.setattr(s, "soundcloud_client_secret", "secret")
        SoundCloud._token = None
        token = respx.post("https://secure.soundcloud.com/oauth/token").respond(
            json={"access_token": "sc_tok", "expires_in": 3600}
        )

        def search(request: httpx.Request) -> httpx.Response:
            assert request.headers["Authorization"] == "OAuth sc_tok"
            if request.url.params["q"] == "Kaia":
                return httpx.Response(
                    200,
                    json={
                        "collection": [
                            {
                                "urn": "soundcloud:tracks:9",
                                "title": "Moonlit",
                                "duration": 180000,
                                "genre": "Lo-Fi",
                                "tag_list": 'chill "late night"',
                                "access": "playable",
                                "permalink_url": "https://soundcloud.com/kaia/moonlit",
                                "user": {"username": "Kaia"},
                            },
                            {
                                "urn": "soundcloud:tracks:10",
                                "title": "Preview only",
                                "access": "preview",
                                "permalink_url": "https://soundcloud.com/kaia/p",
                                "user": {"username": "Kaia"},
                            },
                        ]
                    },
                )
            return httpx.Response(200, json={"collection": []})

        respx.get("https://api.soundcloud.com/tracks").mock(side_effect=search)
        on = host.get(f"/parties/{code}/discover?source=soundcloud").json()
        assert [x["title"] for x in on["suggestions"]] == ["Moonlit"]
        sug = on["suggestions"][0]
        assert sug["can_add"] is False and sug["provider"] == "soundcloud"
        assert sug["tags"] == ["lo-fi", "chill", "late night"]
        assert token.call_count == 1  # token reused across searches


@respx.mock
def test_retention_removes_audius_data_from_old_or_ended_parties() -> None:
    _mock_profile()
    respx.get(f"{BASE}/tracks/search").mock(side_effect=search_router({}))
    with TestClient(app) as host:
        code = _create(host)["code"]
        host.post(
            f"/parties/{code}/contributions",
            json={"source": "library", "provider": "audius", "audius_user_id": "U1"},
        )
        host.post(f"/parties/{code}/contributions", json={"source": "manual", "text": "A - B"})
        host.post(f"/parties/{code}/blend", json={"length": 10})

        async def run(now: datetime) -> tuple[int, int, int]:
            async with get_sessionmaker()() as db:
                await purge_session_data(db, now)
                party = await db.scalar(select(Party).where(Party.join_code == code))
                assert party is not None
            async with get_sessionmaker()() as db:
                rows = (await db.scalars(select(Contribution))).all()
                audius = sum(1 for c in rows if c.provider == ProviderEnum.audius)
                manual = sum(1 for c in rows if c.provider == ProviderEnum.manual)
            body = host.get(f"/parties/{code}").json()
            return audius, manual, len(body["blend"]["entries"])

        before = asyncio.run(run(datetime.now(UTC)))
        assert before[0] >= 1 and before[2] == 2
        after = asyncio.run(run(datetime.now(UTC) + timedelta(hours=25)))
        assert after[0] == 0 and after[1] >= 1  # pasted songs stay
        assert after[2] == 0  # entries that played via Audius are gone
