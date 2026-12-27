import pytest

from app.core.models import RawTrack
from app.core.normalize import TrackIndex, normalize_artist, normalize_title


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Levitating (feat. DaBaby)", "levitating"),
        ("Don't Start Now [Official Music Video]", "don t start now"),
        ("Come Together - Remastered 2009", "come together"),
        ("Do I Wanna Know? (Official Video)", "do i wanna know"),
        ("Beyoncé & Me (Lyrics)", "beyonce and me"),
        ("Song (Live at Wembley)", "song live at wembley"),  # live versions stay distinct
    ],
)
def test_normalize_title(raw: str, expected: str) -> None:
    assert normalize_title(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Arctic Monkeys - Topic", "arctic monkeys"),
        ("The Strokes", "strokes"),
        ("Simon & Garfunkel", "simon and garfunkel"),
        ("Sigur Rós", "sigur ros"),
    ],
)
def test_normalize_artist(raw: str, expected: str) -> None:
    assert normalize_artist(raw) == expected


def test_isrc_merges_across_services_and_keeps_refs() -> None:
    idx = TrackIndex()
    a = idx.add(RawTrack("Reptilia", ("The Strokes",), 221_000, "USRC10301236", "spotify", "s1"))
    b = idx.add(
        RawTrack("Reptilia - 2003 Remaster", ("Strokes",), 300_000, "usrc10301236", "apple", "a1")
    )
    assert a is b
    assert a.refs == {"spotify": "s1", "apple": "a1"}


def test_title_artist_merge_respects_duration() -> None:
    idx = TrackIndex()
    studio = idx.add(RawTrack("Song", ("Band",), 200_000, provider="spotify", provider_id="s"))
    same = idx.add(
        RawTrack(
            "Song (Official Audio)", ("Band - Topic",), 202_000, provider="youtube", provider_id="y"
        )
    )
    extended = idx.add(RawTrack("Song", ("Band",), 420_000, provider="youtube", provider_id="y2"))
    assert studio is same
    assert extended is not studio
    assert len(idx.tracks) == 2


def test_fuzzy_title_match_same_artist() -> None:
    idx = TrackIndex()
    a = idx.add(RawTrack("The Less I Know the Better", ("Tame Impala",), 216_000))
    b = idx.add(RawTrack("The Less I Know Better", ("Tame Impala",), 216_000))
    c = idx.add(RawTrack("Let It Happen", ("Tame Impala",), 467_000))
    assert a is b
    assert c is not a


def test_conflicting_isrcs_never_merge() -> None:
    idx = TrackIndex()
    a = idx.add(RawTrack("Intro", ("The xx",), 128_000, "GBBKS0900001"))
    b = idx.add(RawTrack("Intro", ("The xx",), 128_000, "GBBKS1200099"))
    assert a is not b


def test_tags_merge_and_display_title_prefers_clean() -> None:
    idx = TrackIndex()
    idx.add(RawTrack("Kyoto (Official Video)", ("Phoebe Bridgers",), tags=("Indie Folk",)))
    t = idx.add(RawTrack("Kyoto", ("Phoebe Bridgers",), tags=("sad",)))
    assert t.title == "Kyoto"
    assert t.tags == {"indie folk", "sad"}


def test_display_title_drops_upload_clutter_only() -> None:
    idx = TrackIndex()
    a = idx.add(RawTrack("Dua Lipa - Don't Start Now [Official Music Video]", ("Dua Lipa",)))
    b = idx.add(RawTrack("Levitating (feat. DaBaby)", ("Dua Lipa",)))
    assert a.title == "Don't Start Now"
    assert b.title == "Levitating (feat. DaBaby)"
