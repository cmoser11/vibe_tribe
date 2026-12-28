import httpx
import pytest
import respx

from app.adapters.audius import AudiusAdapter, parse_track
from app.core.models import RawTrack
from app.core.normalize import TrackIndex
from tests.audius_fakes import BASE, atrack, data, search_router


def test_parse_track_reads_tags_and_skips_unplayable() -> None:
    t = parse_track(
        atrack("a1", "Night Drive", "Kaia", genre="Lo-Fi", mood="Chill", tags="lofi,Beats")
    )
    assert t is not None
    assert t.raw.provider == "audius" and t.raw.provider_id == "a1"
    assert t.raw.artists == ("Kaia",) and t.raw.duration_ms == 200_000
    assert t.raw.tags == ("lo-fi", "chill", "lofi", "beats")
    assert t.permalink_url == "https://audius.co/kaia/a1"
    for blocked in (
        {"is_stream_gated": True},
        {"is_delete": True},
        {"is_available": False},
        {"access": {"stream": False}},
        {"is_streamable": False},
    ):
        assert parse_track(atrack("x", "Gated", "Kaia", **blocked)) is None


@pytest.mark.asyncio
@respx.mock
async def test_resolve_only_accepts_the_artists_own_upload() -> None:
    respx.get(f"{BASE}/tracks/search").mock(
        side_effect=search_router(
            {
                "Kaia Night Drive": [
                    atrack("rip", "Kaia - Night Drive", "Some Reuploader"),
                    atrack("own", "Night Drive", "Kaia", duration=201),
                ],
                "Taylor Swift Shake It Off": [atrack("bad", "Shake It Off", "fan account")],
            }
        )
    )
    async with httpx.AsyncClient() as http:
        audius = AudiusAdapter(http, "test")
        idx = TrackIndex()
        mine = idx.add(RawTrack("Night Drive", ("Kaia",), 200_000))
        ref = await audius.resolve_track(mine)
        assert ref is not None and ref.provider_id == "own" and ref.provider == "audius"

        major = idx.add(RawTrack("Shake It Off", ("Taylor Swift",), 219_000))
        assert await audius.resolve_track(major) is None


@pytest.mark.asyncio
@respx.mock
async def test_library_is_favorites_plus_uploads_deduped() -> None:
    respx.get(f"{BASE}/users/U1/library/tracks").respond(
        json=data([{"item": atrack("f1", "Fav", "Other")}, {"item": atrack("t1", "Mine", "Me")}])
    )
    respx.get(f"{BASE}/users/U1/tracks").respond(json=data([atrack("t1", "Mine", "Me")]))
    async with httpx.AsyncClient() as http:
        tracks = await AudiusAdapter(http, "test").get_library("U1")
    assert [t.provider_id for t in tracks] == ["f1", "t1"]


@pytest.mark.asyncio
@respx.mock
async def test_requests_name_the_app_and_rate_limit_is_a_quota_error() -> None:
    from app.adapters.base import ProviderQuotaError

    route = respx.get(f"{BASE}/tracks/trending").respond(json=data([]))
    async with httpx.AsyncClient() as http:
        audius = AudiusAdapter(http, "vibetribe-test")
        await audius.trending()
        assert route.calls.last.request.url.params["app_name"] == "vibetribe-test"
        route.respond(429)
        with pytest.raises(ProviderQuotaError):
            await audius.trending()


def test_ai_generated_flag_is_read() -> None:
    t = parse_track(atrack("ai", "Generated", "Bot", is_ai_generated=True))
    assert t is not None and t.ai_generated
