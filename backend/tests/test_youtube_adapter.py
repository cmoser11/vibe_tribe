import json

import httpx
import pytest
import respx

from app.adapters.base import AccountCredentials, AdapterError, LibraryOptions, TrackRef
from app.adapters.youtube import YouTubeAdapter, YouTubeAuthError, YouTubeClient, YouTubeQuotaError
from app.adapters.youtube import client as client_mod
from app.core.models import RawTrack
from app.core.normalize import TrackIndex
from tests.youtube_fakes import API, api_error, page, playlist_item, video

CREDS = AccountCredentials("youtube", "tok", "g1")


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
async def test_list_playlists_follows_page_tokens(http: httpx.AsyncClient) -> None:
    route = respx.get(f"{API}/playlists").mock(
        side_effect=[
            httpx.Response(
                200,
                json=page(
                    [
                        {
                            "id": "PL1",
                            "snippet": {
                                "title": "Gym",
                                "channelTitle": "Bea",
                                "thumbnails": {"medium": {"url": "thumb"}},
                            },
                            "contentDetails": {"itemCount": 8},
                        }
                    ],
                    next_token="NEXT",
                ),
            ),
            httpx.Response(
                200,
                json=page(
                    [
                        {
                            "id": "PL2",
                            "snippet": {"title": "Chill"},
                            "contentDetails": {"itemCount": 2},
                        }
                    ]
                ),
            ),
        ]
    )
    out = await YouTubeAdapter(http).list_playlists(CREDS)
    assert [(p.id, p.name, p.track_count) for p in out] == [("PL1", "Gym", 8), ("PL2", "Chill", 2)]
    assert out[0].image_url == "thumb"
    assert route.calls[0].request.url.params["mine"] == "true"
    assert route.calls[1].request.url.params["pageToken"] == "NEXT"


@respx.mock
async def test_playlist_tracks_parse_and_skip_unavailable(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/playlistItems").respond(
        json=page(
            [
                playlist_item("v1"),
                playlist_item("v_private", privacy="private"),
                playlist_item("v_deleted"),  # videos.list won't return it
                playlist_item("v2"),
                playlist_item("v1"),  # duplicate
            ]
        )
    )
    videos = respx.get(f"{API}/videos").respond(
        json=page(
            [
                video("v2", "Kyoto", "Phoebe Bridgers - Topic", "PT3M4S"),
                video(
                    "v1",
                    "Tame Impala - The Less I Know The Better (Official Video)",
                    "TameImpalaVEVO",
                    "PT3M38S",
                    category="24",
                ),  # Entertainment: kept, user chose this playlist
            ]
        )
    )
    out = await YouTubeAdapter(http).get_playlist_tracks(CREDS, "PL1")
    assert [t.provider_id for t in out] == ["v1", "v2"]
    assert out[0].artists == ("Tame Impala",) and out[0].duration_ms == 218_000
    assert out[1] == RawTrack("Kyoto", ("Phoebe Bridgers",), 184_000, None, "youtube", "v2")
    assert videos.calls.last.request.url.params["id"] == "v1,v_deleted,v2"


@respx.mock
async def test_library_reads_liked_music_only(http: httpx.AsyncClient) -> None:
    items = respx.get(f"{API}/playlistItems").respond(
        json=page([playlist_item("m1"), playlist_item("cat"), playlist_item("m2")])
    )
    respx.get(f"{API}/videos").respond(
        json=page(
            [
                video("m1", "HUMBLE.", "Kendrick Lamar - Topic"),
                video("cat", "Funny cat compilation", "Cats Daily", category="15"),
                video("m2", "Dua Lipa - Physical (Official Video)", "Dua Lipa"),
            ]
        )
    )
    adapter = YouTubeAdapter(http)
    out = await adapter.get_library(CREDS, LibraryOptions(limit=10))
    assert items.calls.last.request.url.params["playlistId"] == "LL"
    assert [t.provider_id for t in out] == ["m1", "m2"]
    assert await adapter.get_library(CREDS, LibraryOptions(include_saved=False)) == []


def _want(title: str, artist: str, ms: int | None = 272_000):  # type: ignore[no-untyped-def]
    return TrackIndex().add(RawTrack(title, (artist,), ms, "GBCEL1300362", "spotify", "sp1"))


@respx.mock
async def test_resolve_prefers_official_audio_over_covers_and_caches(
    http: httpx.AsyncClient,
) -> None:
    search = respx.get(f"{API}/search").respond(
        json=page(
            [
                {"id": {"videoId": "cover"}},
                {"id": {"videoId": "live"}},
                {"id": {"videoId": "topic"}},
            ]
        )
    )
    respx.get(f"{API}/videos").respond(
        json=page(
            [
                video(
                    "cover",
                    "Arctic Monkeys - Do I Wanna Know? (Acoustic Cover)",
                    "Guitar Guy",
                    "PT4M30S",
                ),
                video(
                    "live",
                    "Arctic Monkeys - Do I Wanna Know? (Live at Glastonbury)",
                    "BBC",
                    "PT4M40S",
                ),
                video("topic", "Do I Wanna Know?", "Arctic Monkeys - Topic", "PT4M32S"),
            ]
        )
    )
    adapter = YouTubeAdapter(http)
    want = _want("Do I Wanna Know?", "Arctic Monkeys")
    ref = await adapter.resolve_track(CREDS, want)
    assert ref is not None and ref.provider_id == "topic" and ref.matched_by == "search"
    params = search.calls.last.request.url.params
    assert params["videoCategoryId"] == "10" and params["q"] == "Arctic Monkeys Do I Wanna Know?"

    again = await adapter.resolve_track(CREDS, want)  # 100-unit search not repeated
    assert again == ref and search.call_count == 1


@respx.mock
async def test_resolve_rejects_weak_matches(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/search").respond(json=page([{"id": {"videoId": "x"}}]))
    respx.get(f"{API}/videos").respond(
        json=page([video("x", "Totally Different Song", "Some Channel")])
    )
    assert (
        await YouTubeAdapter(http).resolve_track(CREDS, _want("Kyoto", "Phoebe Bridgers")) is None
    )


@respx.mock
async def test_export_creates_private_playlist_and_inserts_in_order(
    http: httpx.AsyncClient,
) -> None:
    create = respx.post(f"{API}/playlists").respond(json={"id": "PLnew"})
    insert = respx.post(f"{API}/playlistItems").respond(json={"id": "item"})
    refs = [TrackRef("youtube", v, 1.0, "search") for v in ("a", "b", "c")]
    refs.append(TrackRef("spotify", "sp", 1.0, "isrc"))  # ignored
    assert await YouTubeAdapter(http).export_playlist(CREDS, "Party", refs) == "PLnew"
    created = json.loads(create.calls.last.request.content)
    assert created["status"]["privacyStatus"] == "private"
    assert created["snippet"]["title"] == "Party"
    ids = [json.loads(c.request.content)["snippet"]["resourceId"]["videoId"] for c in insert.calls]
    assert ids == ["a", "b", "c"]


async def test_export_refuses_quota_busting_sizes(http: httpx.AsyncClient) -> None:
    refs = [TrackRef("youtube", f"v{i}", 1.0, "search") for i in range(151)]
    with pytest.raises(AdapterError, match="quota"):
        await YouTubeAdapter(http).export_playlist(CREDS, "Huge", refs)


@respx.mock
async def test_client_errors_retries_and_unit_accounting(http: httpx.AsyncClient) -> None:
    respx.get(f"{API}/quota").respond(403, json=api_error("quotaExceeded"))
    respx.get(f"{API}/auth").respond(401, json=api_error("authError", 401))
    flaky = respx.get(f"{API}/flaky").mock(
        side_effect=[
            httpx.Response(403, json=api_error("rateLimitExceeded")),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    respx.get(f"{API}/search").respond(json=page([]))
    c = YouTubeClient("tok", http)
    with pytest.raises(YouTubeQuotaError):
        await c.list("quota")
    with pytest.raises(YouTubeAuthError):
        await c.list("auth")
    assert await c.list("flaky") == {"ok": True} and flaky.call_count == 2
    before = c.units_used
    await c.search(q="x")
    assert c.units_used - before == 100
