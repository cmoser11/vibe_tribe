import json
import re
from urllib.parse import parse_qs, urlparse

import respx
from fastapi.testclient import TestClient

from app.adapters.spotify.oauth import TOKEN_URL
from app.main import app
from tests.spotify_fakes import API, page, track

ALEX_SONGS = (
    "Tame Impala - The Less I Know the Better\nArctic Monkeys - Do I Wanna Know?\n"
    "The Strokes - Reptilia\nArctic Monkeys - 505\nnot a song line"
)
BEA_SONGS = (
    "Tame Impala - The Less I Know The Better (Official Video)\nPhoebe Bridgers - Kyoto\n"
    "The Strokes - Reptilia\nDua Lipa - Physical"
)


def _guest(name: str) -> TestClient:
    return TestClient(app)


def _create(client: TestClient, name: str = "Alex") -> dict:  # type: ignore[type-arg]
    r = client.post("/parties", json={"name": "Friday", "display_name": name})
    assert r.status_code == 201, r.text
    return r.json()


def _link_spotify(client: TestClient, user_id: str = "sp_host") -> None:
    respx.post(TOKEN_URL).respond(
        json={"access_token": "host_tok", "refresh_token": "r", "expires_in": 3600}
    )
    respx.get(f"{API}/me").respond(json={"id": user_id, "display_name": "Alex"})
    r = client.get("/auth/spotify/login", follow_redirects=False)
    state = parse_qs(urlparse(r.headers["location"]).query)["state"][0]
    client.get(f"/auth/spotify/callback?code=c&state={state}", follow_redirects=False)


def test_guest_host_and_guest_join_with_live_updates() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        party = _create(host)
        code = party["code"]
        assert re.fullmatch(r"[A-HJ-NP-Z2-9]{6}", code)
        assert party["me"]["is_host"] and len(party["members"]) == 1
        assert party["members"][0]["is_guest"] is True

        with host.websocket_connect(f"/parties/{code}/ws") as ws:
            assert ws.receive_json() == {"type": "presence"}
            # Codes are forgiving about case and spacing.
            joined = guest.post(
                f"/parties/{code[:3].lower()} {code[3:]}/join", json={"display_name": "Bea"}
            )
            assert joined.status_code == 200, joined.text
            assert ws.receive_json() == {"type": "party_updated"}

        state = host.get(f"/parties/{code}").json()
        assert [m["display_name"] for m in state["members"]] == ["Alex", "Bea"]
        assert guest.get(f"/parties/{code}").json()["me"]["is_host"] is False
        # Joining twice is idempotent.
        guest.post(f"/parties/{code}/join", json={})
        assert len(host.get(f"/parties/{code}").json()["members"]) == 2


def test_join_errors() -> None:
    with TestClient(app) as host, TestClient(app) as stranger:
        code = _create(host)["code"]
        assert stranger.post("/parties/ZZZZZZ/join", json={"display_name": "X"}).status_code == 404
        assert stranger.post(f"/parties/{code}/join", json={}).status_code == 422
        r = stranger.post(
            f"/parties/{code}/contributions", json={"source": "manual", "text": "A - B"}
        )
        assert r.status_code == 403


def test_manual_contributions_blend_edit_flow() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        code = _create(host)["code"]
        guest.post(f"/parties/{code}/join", json={"display_name": "Bea"})

        r = host.post(
            f"/parties/{code}/contributions", json={"source": "manual", "text": ALEX_SONGS}
        )
        assert r.status_code == 201
        assert r.json()["contribution"]["track_count"] == 4
        assert r.json()["rejected_lines"] == ["not a song line"]
        guest.post(f"/parties/{code}/contributions", json={"source": "manual", "text": BEA_SONGS})
        extra = guest.post(
            f"/parties/{code}/contributions",
            json={"source": "manual", "text": "Dua Lipa - Levitating"},
        ).json()["contribution"]
        assert guest.delete(f"/parties/{code}/contributions/{extra['id']}").status_code == 204

        bea = host.get(f"/parties/{code}").json()["members"][1]
        assert bea["track_count"] == 4 and len(bea["contributions"]) == 1

        # Nobody lends playback, so a playable blend is impossible...
        r = host.post(f"/parties/{code}/blend", json={"length": 10})
        assert r.status_code == 422 and "lend" in r.json()["detail"]
        # ...but an export/preview blend works. Only the host can generate.
        assert (
            guest.post(f"/parties/{code}/blend", json={"require_playable": False}).status_code
            == 403
        )
        r = host.post(f"/parties/{code}/blend", json={"length": 10, "require_playable": False})
        assert r.status_code == 200, r.text
        blend = r.json()["party"]["blend"]
        assert r.json()["party"]["status"] == "ready"
        titles = [e["title"] for e in blend["entries"]]
        assert titles[0] == "The Less I Know the Better"
        assert len(blend["entries"][0]["owners"]) == 2
        assert len(titles) == len(set(titles)) == 6  # 4 + 4 songs, 2 shared

        ids = [e["id"] for e in blend["entries"]]
        r = host.patch(
            f"/parties/{code}/blend", json={"order": list(reversed(ids)), "veto": {ids[1]: True}}
        )
        assert r.status_code == 200
        edited = r.json()["blend"]["entries"]
        assert [e["id"] for e in edited] == list(reversed(ids))
        assert next(e for e in edited if e["id"] == ids[1])["vetoed"] is True
        assert host.patch(f"/parties/{code}/blend", json={"order": ids[:2]}).status_code == 422
        assert (
            guest.patch(f"/parties/{code}/blend", json={"veto": {ids[0]: True}}).status_code == 403
        )


@respx.mock
def test_cross_service_resolution_is_cached_and_exportable() -> None:
    with TestClient(app) as host, TestClient(app) as guest:
        code = _create(host)["code"]
        _link_spotify(host)
        guest.post(f"/parties/{code}/join", json={"display_name": "Bea"})

        # Can't lend what you haven't connected.
        assert (
            guest.put(f"/parties/{code}/me", json={"lent_providers": ["spotify"]}).status_code
            == 409
        )
        r = host.put(f"/parties/{code}/me", json={"lent_providers": ["spotify"]})
        assert r.status_code == 200 and r.json()["members"][0]["lent_providers"] == ["spotify"]

        # Host contributes their Spotify library (top + saved).
        respx.get(f"{API}/me/top/tracks").respond(
            json=page([track("sp_rept", "Reptilia", "The Strokes", isrc="USRC10301236")])
        )
        respx.get(f"{API}/me/tracks").respond(
            json=page([{"track": track("sp_505", "505", "Arctic Monkeys")}])
        )
        respx.get(f"{API}/artists").respond(json={"artists": []})
        r = host.post(
            f"/parties/{code}/contributions", json={"source": "library", "provider": "spotify"}
        )
        assert r.status_code == 201, r.text
        assert r.json()["contribution"]["label"] == "Spotify library"

        # Guest only pastes songs; Kyoto must be found on Spotify to be playable.
        guest.post(
            f"/parties/{code}/contributions",
            json={"source": "manual", "text": "Phoebe Bridgers - Kyoto\nThe Strokes - Reptilia"},
        )
        search = respx.get(f"{API}/search").respond(
            json={"tracks": {"items": [track("sp_kyoto", "Kyoto", "Phoebe Bridgers", ms=184_000)]}}
        )
        r = host.post(f"/parties/{code}/blend", json={"length": 10})
        assert r.status_code == 200, r.text
        stats = r.json()["stats"]
        entries = r.json()["party"]["blend"]["entries"]
        kyoto = next(e for e in entries if e["title"] == "Kyoto")
        assert (kyoto["provider"], kyoto["provider_track_id"]) == ("spotify", "sp_kyoto")
        assert kyoto["alternates"] == {"spotify": "sp_kyoto"}
        host_member = r.json()["party"]["members"][0]["id"]
        assert all(e["lender_member_id"] == host_member for e in entries)
        assert stats["resolved"] >= 1
        searches = search.call_count

        # Regenerating reuses cached refs: no new searches for Kyoto.
        host.post(f"/parties/{code}/blend", json={"length": 10})
        assert search.call_count == searches

        # Export the (non-vetoed) blend to the host's Spotify.
        respx.post(f"{API}/me/playlists").respond(201, json={"id": "exported"})
        add = respx.post(f"{API}/playlists/exported/items").respond(201, json={})
        r = host.post(f"/parties/{code}/blend/export", json={"provider": "spotify"})
        assert r.status_code == 200, r.text
        assert r.json()["url"] == "https://open.spotify.com/playlist/exported"
        uris = json.loads(add.calls.last.request.content)["uris"]
        assert "spotify:track:sp_kyoto" in uris and len(uris) == r.json()["exported"]

        assert (
            guest.post(f"/parties/{code}/blend/export", json={"provider": "spotify"}).status_code
            == 409
        )


@respx.mock
def test_guest_signing_in_with_existing_account_keeps_party_place() -> None:
    # Someone already linked Spotify account "sp_returning" on another visit.
    with TestClient(app) as earlier:
        _link_spotify(earlier, user_id="sp_returning")
        returning_id = earlier.get("/auth/me").json()["id"]

    with TestClient(app) as host, TestClient(app) as guest:
        code = _create(host)["code"]
        guest.post(f"/parties/{code}/join", json={"display_name": "Bea (guest)"})
        guest.post(
            f"/parties/{code}/contributions",
            json={"source": "manual", "text": "Dua Lipa - Physical"},
        )

        _link_spotify(guest, user_id="sp_returning")  # guest signs in mid-party

        me = guest.get("/auth/me").json()
        assert me["id"] == returning_id
        party = guest.get(f"/parties/{code}").json()
        assert party["me"] is not None, "merged user must still be in the party"
        mine = next(m for m in party["members"] if m["id"] == party["me"]["member_id"])
        assert mine["track_count"] == 1 and mine["is_guest"] is False
        assert len(party["members"]) == 2


@respx.mock
def test_guest_host_linking_new_account_stays_host() -> None:
    with TestClient(app) as host:
        code = _create(host)["code"]
        _link_spotify(host, user_id="sp_brand_new_host")
        party = host.get(f"/parties/{code}").json()
        assert party["me"]["is_host"] is True
        assert party["members"][0]["is_guest"] is False
