import respx
from fastapi.testclient import TestClient

from app.main import app
from tests.spotify_fakes import API, page, track
from tests.test_parties import _create, _link_spotify


def _setup(host: TestClient, guest: TestClient) -> tuple[str, list[dict]]:  # type: ignore[type-arg]
    code = _create(host)["code"]
    _link_spotify(host)
    host.patch("/auth/accounts/spotify", json={"has_premium": True})
    host.put(f"/parties/{code}/me", json={"lent_providers": ["spotify"]})
    guest.post(f"/parties/{code}/join", json={"display_name": "Bea"})
    respx.get(f"{API}/me/top/tracks").respond(
        json=page([track("sp1", "Reptilia", "The Strokes"), track("sp2", "505", "Arctic Monkeys")])
    )
    respx.get(f"{API}/me/tracks").respond(json=page([]))
    respx.get(f"{API}/artists").respond(json={"artists": []})
    respx.get(f"{API}/search").respond(json={"tracks": {"items": []}})
    host.post(f"/parties/{code}/contributions", json={"source": "library", "provider": "spotify"})
    guest.post(
        f"/parties/{code}/contributions",
        json={"source": "manual", "text": "The Strokes - Reptilia"},
    )
    r = host.post(f"/parties/{code}/blend", json={"length": 10})
    assert r.status_code == 200, r.text
    entries = r.json()["party"]["blend"]["entries"]
    return code, entries


@respx.mock
def test_player_queue_tokens_and_now_playing() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        code, entries = _setup(host, guest)
        assert len(entries) == 2
        host.patch(f"/parties/{code}/blend", json={"veto": {entries[1]["id"]: True}})

        assert guest.get(f"/parties/{code}/player").status_code == 403
        state = host.get(f"/parties/{code}/player").json()
        assert [q["entry_id"] for q in state["queue"]] == [entries[0]["id"]]  # vetoed excluded
        assert state["queue"][0]["alternates"] == {"spotify": entries[0]["provider_track_id"]}
        host_member = host.get(f"/parties/{code}").json()["me"]["member_id"]
        assert state["spotify_lenders"] == [
            {"member_id": host_member, "display_name": "Alex", "premium": True}
        ]
        assert state["youtube_available"] is False

        token = host.post(f"/parties/{code}/player/token", json={"member_id": host_member})
        assert token.status_code == 200 and token.json()["access_token"] == "host_tok"
        guest_member = guest.get(f"/parties/{code}").json()["me"]["member_id"]
        assert (
            host.post(f"/parties/{code}/player/token", json={"member_id": guest_member}).status_code
            == 403
        )
        assert (
            guest.post(f"/parties/{code}/player/token", json={"member_id": host_member}).status_code
            == 403
        )

        with guest.websocket_connect(f"/parties/{code}/ws") as ws:
            assert ws.receive_json() == {"type": "presence"}
            r = host.put(
                f"/parties/{code}/player/now-playing",
                json={"entry_id": entries[0]["id"], "status": "playing", "provider": "spotify"},
            )
            assert r.status_code == 200
            assert ws.receive_json() == {"type": "now_playing"}
        lobby = guest.get(f"/parties/{code}").json()
        assert lobby["now_playing"] == {
            "entry_id": entries[0]["id"],
            "status": "playing",
            "provider": "spotify",
        }
        assert lobby["status"] == "playing"
        assert (
            guest.put(
                f"/parties/{code}/player/now-playing", json={"entry_id": None, "status": "stopped"}
            ).status_code
            == 403
        )


@respx.mock
def test_account_error_clears_premium() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        code, _ = _setup(host, guest)
        host_member = host.get(f"/parties/{code}").json()["me"]["member_id"]
        r = host.post(
            f"/parties/{code}/player/issue",
            json={"member_id": host_member, "provider": "spotify", "kind": "account_error"},
        )
        assert r.status_code == 204
        assert host.get(f"/parties/{code}/player").json()["spotify_lenders"][0]["premium"] is False
