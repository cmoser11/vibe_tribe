from app.core.blend import blend, group_score
from app.core.models import BlendConfig, MemberInput, RawTrack
from tests.fixtures.playlists import ALEX, BEA, CAM, PARTY


def titles(result) -> list[str]:  # type: ignore[no-untyped-def]
    return [e.track.title for e in result.entries]


def test_cross_service_duplicates_collapse() -> None:
    result = blend(PARTY, BlendConfig(length=100))
    tlikb = [e for e in result.entries if e.track.norm_title == "the less i know the better"]
    assert len(tlikb) == 1, "Spotify ISRC copy and messy YouTube copy should be one song"
    assert set(tlikb[0].owners) == {"alex", "bea", "cam"}
    assert set(tlikb[0].track.refs) == {"spotify", "youtube"}

    diwk = [e for e in result.entries if e.track.norm_title == "do i wanna know"]
    assert len(diwk) == 1 and set(diwk[0].owners) == {"alex", "bea"}


def test_song_everyone_shares_opens_the_party() -> None:
    result = blend(PARTY, BlendConfig(length=10))
    first = result.entries[0]
    assert first.track.norm_title == "the less i know the better"
    assert len(first.owners) == 3


def test_every_member_is_represented_fairly() -> None:
    for length in (3, 6, 9, 12):
        result = blend(PARTY, BlendConfig(length=length, fairness_slack=1))
        counts = result.member_counts
        assert all(counts[m] > 0 for m in ("alex", "bea", "cam")), (length, counts)
        assert max(counts.values()) - min(counts.values()) <= 1, (length, counts)


def test_least_misery_prefers_shared_over_polarising() -> None:
    assert group_score([0.6, 0.6, 0.6], 0.5) > group_score([1.0, 1.0, 0.0], 0.5)
    assert group_score([1.0, 1.0, 0.0], 0.0) > group_score([0.6, 0.6, 0.6], 0.0)

    result = blend(PARTY, BlendConfig(length=100, fairness_slack=100))
    scores = {e.track.norm_title: e.score for e in result.entries}
    # Shared by alex+cam beats a pop song only bea has.
    assert scores["reptilia"] > scores["physical"]


def test_no_back_to_back_artist_when_avoidable() -> None:
    result = blend(PARTY, BlendConfig(length=100))
    artists = [e.track.norm_primary_artist for e in result.entries]
    repeats = sum(a == b for a, b in zip(artists, artists[1:], strict=False))
    assert repeats == 0, artists


def test_provider_choice_prefers_premium_and_valid_ids() -> None:
    result = blend(PARTY, BlendConfig(length=100))
    for e in result.entries:
        assert e.provider in e.track.refs
        assert e.provider_track_id == e.track.refs[e.provider]  # type: ignore[index]
        if e.provider == "spotify":
            # alex has Premium, cam doesn't; alex plays unless load-spreading among equals
            assert e.lender_id == "alex"
        if e.provider == "youtube":
            assert e.lender_id == "bea"
    # A song only on YouTube must play via YouTube.
    kyoto = next(e for e in result.entries if e.track.norm_title == "kyoto")
    assert kyoto.provider == "youtube"


def test_unplayable_tracks_dropped_unless_preview() -> None:
    guest = MemberInput("dee", (RawTrack("Hey Ya!", ("OutKast",)),))  # manual, no account
    strict = blend([ALEX, guest], BlendConfig(length=100))
    assert "Hey Ya!" not in titles(strict)
    assert strict.unplayable_dropped == 1

    preview = blend([ALEX, guest], BlendConfig(length=100, require_playable=False))
    hey = next(e for e in preview.entries if e.track.title == "Hey Ya!")
    assert hey.provider is None and hey.lender_id is None


def test_manual_guest_tracks_play_through_someone_elses_account() -> None:
    # dee pasted "Reptilia" manually; alex's Spotify can play it, so dee's taste still counts.
    guest = MemberInput("dee", (RawTrack("Reptilia", ("The Strokes",)),))
    result = blend([ALEX, BEA, guest], BlendConfig(length=6))
    rept = next(e for e in result.entries if e.track.norm_title == "reptilia")
    assert "dee" in rept.owners and rept.provider == "spotify"
    assert result.member_counts["dee"] >= 1


def test_length_and_determinism() -> None:
    a = blend(PARTY, BlendConfig(length=7))
    b = blend(list(PARTY), BlendConfig(length=7))
    assert len(a.entries) == 7
    assert titles(a) == titles(b)
    assert [e.position for e in a.entries] == list(range(7))


def test_empty_and_single_member() -> None:
    assert blend([]).entries == ()
    solo = blend([CAM], BlendConfig(length=3))
    assert len(solo.entries) == 3
    assert all(e.lender_id is None or e.lender_id == "cam" for e in solo.entries)
    _ = BEA  # fixture import kept for clarity


def test_extra_refs_make_resolved_tracks_playable() -> None:
    # "Kyoto" is only on bea's YouTube. If only alex (Spotify) lends, it's unplayable...
    bea_taste_only = MemberInput(BEA.member_id, BEA.tracks)  # lends nothing
    first = blend([ALEX, bea_taste_only], BlendConfig(length=100))
    assert "Kyoto" not in titles(first)

    # ...until cross-service matching finds its Spotify id.
    preview = blend([ALEX, bea_taste_only], BlendConfig(length=100, require_playable=False))
    kyoto_id = next(e.track.id for e in preview.entries if e.track.title == "Kyoto")
    second = blend(
        [ALEX, bea_taste_only], BlendConfig(length=100), extra_refs={kyoto_id: {"spotify": "sp_k"}}
    )
    kyoto = next(e for e in second.entries if e.track.title == "Kyoto")
    assert (kyoto.provider, kyoto.provider_track_id, kyoto.lender_id) == ("spotify", "sp_k", "alex")


def test_open_provider_plays_without_anyone_lending() -> None:
    dee = MemberInput(
        "dee", (RawTrack("Night Drive", ("Kaia",), provider="audius", provider_id="a1"),)
    )
    strict = blend([dee], BlendConfig(length=5))
    assert strict.entries == () and strict.unplayable_dropped == 1

    open_ = blend([dee], BlendConfig(length=5, open_providers=frozenset({"audius"})))
    (entry,) = open_.entries
    assert entry.provider == "audius" and entry.provider_track_id == "a1"
    assert entry.lender_id is None


def test_premium_lender_beats_open_service_which_beats_free_lender() -> None:
    song = "Reptilia", ("The Strokes",)
    sp = RawTrack(*song, provider="spotify", provider_id="sp1")
    au = RawTrack(*song, provider="audius", provider_id="au1")
    cfg = BlendConfig(length=5, open_providers=frozenset({"audius"}))

    premium = MemberInput("p", (sp, au), frozenset({"spotify"}), frozenset({"spotify"}))
    assert blend([premium], cfg).entries[0].provider == "spotify"

    free = MemberInput("f", (sp, au), frozenset({"spotify"}))
    assert blend([free], cfg).entries[0].provider == "audius"
