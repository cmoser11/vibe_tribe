import httpx
import pytest
import respx

from app.adapters.base import AccountCredentials, AdapterError, LibraryOptions, TrackRef
from app.adapters.spotify import SpotifyAdapter, SpotifyAuthError, SpotifyClient, SpotifyQuotaError
from app.adapters.spotify import client as client_mod
from app.core.models import RawTrack
from app.core.normalize import TrackIndex
from tests.spotify_fakes import API, page, track

CREDS = AccountCredentials("spotify", "tok", "user1")


@pytest.fixture
async def http():  # type: ignore[no-untyped-def]
    async with httpx.AsyncClient() as c:
        yield c


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr(client_mod.asyncio, "sleep", instant)


@respx.mock
async def test_list_playlists_paginates_and_reads_both_count_shapes(
    http: httpx.AsyncClient,
) -> None:
    route = respx.get(f"{API}/me/playlists").mock(
        side_effect=[
            httpx.Response(
                200,
                json=page(
                    [
                        {
                            "id": "p1",
                            "name": "Road trip",
                            "items": {"total": 12},
                            "images": [{"url": "img"}],
                            "owner": {"display_name": "Alex"},
                        }
                    ],
                    next_url=f"{API}/me/playlists?offset=50&limit=50",
                ),
            ),
            httpx.Response(
                200, json=page([{"id": "p2", "name": "Old", "tracks": {"total": 3}, "images": []}])
            ),
        ]
    )
    out = await SpotifyAdapter(http).list_playlists(CREDS)
    assert [(p.id, p.track_count) for p in out] == [("p1", 12), ("p2", 3)]
    assert out[0].image_url == "img" and out[0].owner == "Alex"
    assert route.calls[1].request.url.params["offset"] == "50"


@respx.mock
async def test_playlist_tracks_uses_items_endpoint_skips_junk_and_adds_genres(
    http: httpx.AsyncClient,
) -> None:
    route = respx.get(f"{API}/playlists/p1/items").respond(
        json=page(
            [
                {"item": track("t1", "Reptilia", "The Strokes", "a1", "USRC10301236")},
                {"item": track("loc", "Demo", "Me", is_local=True)},
                {"item": {"id": "ep1", "type": "episode", "name": "Podcast"}},
                {"item": None},
                {"track": track("t2", "505", "Arctic Monkeys", "a2")},  # legacy key
            ]
        )
    )
    respx.get(f"{API}/artists").respond(
        json={"artists": [{"id": "a1", "genres": ["garage rock"]}, {"id": "a2", "genres": []}]}
    )
    out = await SpotifyAdapter(http).get_playlist_tracks(CREDS, "p1")
    assert route.called
    assert [t.provider_id for t in out] == ["t1", "t2"]
    assert out[0] == RawTrack(
        "Reptilia", ("The Strokes",), 200_000, "USRC10301236", "spotify", "t1", ("garage rock",)
    )


@respx.mock
async def test_genre_lookup_failure_is_not_fatal(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/playlists/p1/items").respond(json=page([{"item": track("t1", "A", "B")}]))
    respx.get(f"{API}/artists").respond(403, json={"error": {"message": "nope"}})
    out = await SpotifyAdapter(http).get_playlist_tracks(CREDS, "p1")
    assert out[0].tags == ()


@respx.mock
async def test_library_merges_top_and_saved_without_duplicates(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/me/top/tracks", params={"time_range": "short_term"}).respond(
        json=page([track("t1", "A", "X")])
    )
    respx.get(f"{API}/me/top/tracks", params={"time_range": "medium_term"}).respond(
        json=page([track("t1", "A", "X"), track("t2", "B", "Y")])
    )
    respx.get(f"{API}/me/tracks").respond(
        json=page([{"track": track("t2", "B", "Y")}, {"track": track("t3", "C", "Z")}])
    )
    out = await SpotifyAdapter(http, with_genres=False).get_library(CREDS, LibraryOptions())
    assert [t.provider_id for t in out] == ["t1", "t2", "t3"]

    limited = await SpotifyAdapter(http, with_genres=False).get_library(
        CREDS, LibraryOptions(include_top=False, limit=1)
    )
    assert [t.provider_id for t in limited] == ["t2"]


def _canonical(title: str, artist: str, isrc: str | None = None, ms: int | None = 200_000):  # type: ignore[no-untyped-def]
    return TrackIndex().add(RawTrack(title, (artist,), ms, isrc))


@respx.mock
async def test_resolve_by_isrc_verifies_result(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/search", params={"q": "isrc:USRC10301236"}).respond(
        json={"tracks": {"items": [track("sp1", "Reptilia", "The Strokes", isrc="USRC10301236")]}}
    )
    ref = await SpotifyAdapter(http).resolve_track(
        CREDS, _canonical("Reptilia", "The Strokes", "USRC10301236")
    )
    assert ref == TrackRef("spotify", "sp1", 1.0, "isrc")


@respx.mock
async def test_resolve_falls_back_to_text_search_for_youtube_style_titles(
    http: httpx.AsyncClient,
) -> None:
    text = respx.get(f"{API}/search").respond(
        json={
            "tracks": {
                "items": [
                    track("cover", "Do I Wanna Know? (Cover)", "Some Band", ms=280_000),
                    track("real", "Do I Wanna Know?", "Arctic Monkeys", ms=272_000),
                ]
            }
        }
    )
    want = _canonical("Do I Wanna Know? (Official Video)", "ArcticMonkeysVEVO", ms=273_000)
    ref = await SpotifyAdapter(http).resolve_track(CREDS, want)
    assert ref is not None and ref.provider_id == "real" and ref.matched_by == "search"
    assert text.calls.last.request.url.params["limit"] == "10"  # 2026 search max


@respx.mock
async def test_resolve_returns_none_for_poor_matches(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/search").respond(
        json={"tracks": {"items": [track("x", "Something Else", "Other Artist")]}}
    )
    assert (
        await SpotifyAdapter(http).resolve_track(CREDS, _canonical("Kyoto", "Phoebe Bridgers"))
        is None
    )


@respx.mock
async def test_export_creates_private_playlist_and_adds_in_batches(http: httpx.AsyncClient) -> None:
    create = respx.post(f"{API}/me/playlists").respond(201, json={"id": "newpl"})
    add = respx.post(f"{API}/playlists/newpl/items").respond(201, json={"snapshot_id": "s"})
    refs = [TrackRef("spotify", f"id{i}", 1.0, "isrc") for i in range(150)]
    refs.append(TrackRef("youtube", "yt", 1.0, "search"))  # ignored
    pid = await SpotifyAdapter(http).export_playlist(CREDS, "Party", refs)
    assert pid == "newpl"
    assert (
        create.calls.last.request.content
        and b'"public":false' in create.calls.last.request.content.replace(b" ", b"")
    )
    assert add.call_count == 2
    import json

    sizes = [len(json.loads(c.request.content)["uris"]) for c in add.calls]
    assert sizes == [100, 50]


@respx.mock
async def test_client_retries_rate_limit_then_succeeds(http: httpx.AsyncClient) -> None:
    route = respx.get(f"{API}/me").mock(
        side_effect=[
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"id": "u"}),
        ]
    )
    assert await SpotifyClient("tok", http).get("/me") == {"id": "u"}
    assert route.call_count == 2


@respx.mock
async def test_client_quota_and_auth_errors(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/quota").respond(429, json={"reason": "QUOTA_EXCEEDED"})
    respx.get(f"{API}/auth").respond(401, json={"error": {"message": "expired"}})
    respx.get(f"{API}/boom").respond(500, json={"error": {"message": "oops"}})
    c = SpotifyClient("tok", http)
    with pytest.raises(SpotifyQuotaError):
        await c.get("/quota")
    with pytest.raises(SpotifyAuthError):
        await c.get("/auth")
    with pytest.raises(AdapterError, match="500 oops"):
        await c.get("/boom")


def test_rejects_other_providers_credentials() -> None:
    with pytest.raises(ValueError):
        SpotifyAdapter(httpx.AsyncClient())._client(AccountCredentials("youtube", "t", "u"))
