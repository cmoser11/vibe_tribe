from fastapi.testclient import TestClient

from app.main import app
from tests.test_parties import _create

FOLK = "Big Thief - Not\nPhoebe Bridgers - Kyoto\nAdrianne Lenker - Anything\nMitski - Nobody"
FOLK_2 = "Big Thief - Simulation Swarm\nPhoebe Bridgers - Garden Song\nBon Iver - Holocene"
METAL = "Metallica - One\nSlayer - Angel of Death"


def _person(name: str, songs: str, *, discoverable: bool = True) -> tuple[TestClient, str, str]:
    c = TestClient(app)
    code = _create(c, name)["code"]
    r = c.post(f"/parties/{code}/contributions", json={"source": "manual", "text": songs})
    assert r.status_code == 201, r.text
    r = c.put(
        "/me/profile",
        json={"discoverable": discoverable, "display_name": name, "area": "Brooklyn"},
    )
    assert r.status_code == 200, r.text
    uid = next(m for m in c.get(f"/parties/{code}").json()["members"])["id"]
    return c, code, uid


def _uid(c: TestClient) -> str:
    return c.get("/auth/me").json()["id"]


def test_profile_is_opt_in_and_built_from_contributions() -> None:
    with TestClient(app) as c:
        code = _create(c, "Quinn")["code"]
        c.post(f"/parties/{code}/contributions", json={"source": "manual", "text": FOLK})
        p = c.get("/me/profile").json()
        assert p["exists"] is False and p["discoverable"] is False
        assert p["song_count"] == 4 and "Big Thief" in p["top_artists"]
        assert c.get("/match/people").status_code == 409  # browse only once you're visible

        c.put("/me/profile", json={"discoverable": True, "about": "x" * 280})
        assert c.get("/me/profile").json()["discoverable"] is True
        c.post(f"/parties/{code}/contributions", json={"source": "manual", "text": METAL})
        assert c.get("/me/profile").json()["song_count"] == 6  # refreshed on add

        assert c.delete("/me/profile").status_code == 204
        assert c.get("/me/profile").json()["exists"] is False


def test_people_ranked_by_taste_hidden_and_private_excluded() -> None:
    with TestClient(app):
        a, a_code, _ = _person("Ava", FOLK)
        b, _, _ = _person("Ben", FOLK_2)
        m, _, _ = _person("Max", METAL)
        p, _, _ = _person("Pia", FOLK, discoverable=False)
        people = a.get("/match/people").json()
        names = [x["display_name"] for x in people]
        assert "Ben" in names and "Max" not in names and "Pia" not in names
        ben = next(x for x in people if x["display_name"] == "Ben")
        assert "Big Thief" in ben["shared_artists"] and ben["area"] == "Brooklyn"

        assert a.post(f"/match/people/{ben['user_id']}/hide").status_code == 204
        assert "Ben" not in [x["display_name"] for x in a.get("/match/people").json()]
        assert "Ava" not in [x["display_name"] for x in b.get("/match/people").json()]
        for c in (a, b, m, p):
            c.close()


def test_invite_flow() -> None:
    with TestClient(app):
        host, code, _ = _person("Hana", FOLK)
        guest, _, _ = _person("Gus", FOLK_2)
        gus = next(x for x in host.get("/match/people").json() if x["display_name"] == "Gus")

        r = host.post(f"/parties/{code}/invites", json={"user_id": gus["user_id"]})
        assert r.status_code == 201
        assert guest.post(f"/parties/{code}/invites", json={"user_id": "x"}).status_code == 403
        listed = host.get(f"/match/people?party={code}").json()
        assert (
            next(x for x in listed if x["user_id"] == gus["user_id"])["invite_status"] == "pending"
        )

        invites = guest.get("/me/invites").json()
        assert [i["party_code"] for i in invites] == [code] and invites[0]["from_name"] == "Hana"
        r = guest.post(f"/me/invites/{invites[0]['id']}", json={"accept": True})
        assert r.json()["code"] == code
        assert "Gus" in [m["display_name"] for m in guest.get(f"/parties/{code}").json()["members"]]
        assert guest.get("/me/invites").json() == []
        # Already a member, so no second invite.
        r = host.post(f"/parties/{code}/invites", json={"user_id": gus["user_id"]})
        assert r.status_code == 409
        assert {p["code"] for p in guest.get("/me/parties").json()} >= {code}
        host.close()
        guest.close()


def test_listed_parties_ranked_and_joinable() -> None:
    with TestClient(app):
        host, code, _ = _person("Lena", FOLK)
        metal_host, metal_code, _ = _person("Mo", METAL)
        seeker, _, _ = _person("Sam", FOLK_2)
        assert seeker.post(f"/match/parties/{code}/join").status_code == 404  # not listed yet

        r = host.put(f"/parties/{code}/listing", json={"listed": True, "note": "Sat 8pm"})
        assert r.json() == {"listed": True, "note": "Sat 8pm", "area": ""}
        assert host.get(f"/parties/{code}").json()["listing"]["listed"] is True
        assert seeker.put(f"/parties/{code}/listing", json={"listed": False}).status_code == 403
        metal_host.put(f"/parties/{metal_code}/listing", json={"listed": True})

        found = seeker.get("/match/parties").json()
        codes = [p["code"] for p in found]
        assert codes.index(code) < codes.index(metal_code)
        folk = next(p for p in found if p["code"] == code)
        assert folk["note"] == "Sat 8pm" and folk["host_name"] == "Lena" and folk["score"] > 0
        assert code not in [p["code"] for p in host.get("/match/parties").json()]  # own party

        assert seeker.post(f"/match/parties/{code}/join").json() == {"code": code}
        assert code not in [p["code"] for p in seeker.get("/match/parties").json()]
        for c in (host, metal_host, seeker):
            c.close()
