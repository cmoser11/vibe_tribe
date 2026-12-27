from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health() -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_blend_preview_with_pasted_playlists() -> None:
    body = {
        "length": 5,
        "require_playable": False,
        "members": [
            {"member_id": "a", "pasted_text": "Arctic Monkeys - 505\nThe Strokes - Reptilia\nnope"},
            {"member_id": "b", "pasted_text": "The Strokes - Reptilia\nDua Lipa - Physical"},
        ],
    }
    r = client.post("/blend/preview", json=body)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["entries"][0]["title"] == "Reptilia"
    assert data["entries"][0]["owners"] == ["a", "b"]
    assert data["rejected_lines"] == {"a": ["nope"]}


def test_blend_preview_rejects_duplicate_members() -> None:
    body = {"members": [{"member_id": "x"}, {"member_id": "x"}]}
    assert client.post("/blend/preview", json=body).status_code == 422
