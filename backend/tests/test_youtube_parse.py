import pytest

from app.adapters.youtube.parse import ParsedVideo, parse_iso8601_duration, parse_video

ART_TRACK_DESC = (
    "Provided to YouTube by Domino Recording Co\n\n"
    "Do I Wanna Know? · Arctic Monkeys\n\n"
    "AM\n\n℗ 2013 Domino Recording Co Ltd\n\nReleased on: 2013-09-09"
)


def test_art_track_description_is_most_reliable() -> None:
    p = parse_video("Do I Wanna Know?", "Arctic Monkeys - Topic", ART_TRACK_DESC)
    assert p == ParsedVideo("Do I Wanna Know?", ("Arctic Monkeys",), 1.0, True)

    multi = parse_video(
        "Levitating",
        "Dua Lipa - Topic",
        "Provided to YouTube by Warner\n\nLevitating · Dua Lipa · DaBaby\n\nFuture Nostalgia",
    )
    assert multi.artists == ("Dua Lipa", "DaBaby")


def test_topic_channel_without_description() -> None:
    p = parse_video("Kyoto", "Phoebe Bridgers - Topic")
    assert (p.title, p.artists, p.is_official_audio) == ("Kyoto", ("Phoebe Bridgers",), True)


@pytest.mark.parametrize(
    ("title", "channel", "artist", "song"),
    [
        (
            "Tame Impala - The Less I Know The Better (Official Video)",
            "TameImpalaVEVO",
            "Tame Impala",
            "The Less I Know The Better (Official Video)",
        ),
        ("Kendrick Lamar – HUMBLE.", "KendrickLamarVEVO", "Kendrick Lamar", "HUMBLE."),
        (
            "Do I Wanna Know? (Official Video)",
            "ArcticMonkeysVEVO",
            "Arctic Monkeys",
            "Do I Wanna Know? (Official Video)",
        ),
        ("Motion Sickness", "Phoebe Bridgers", "Phoebe Bridgers", "Motion Sickness"),
    ],
)
def test_title_and_channel_heuristics(title: str, channel: str, artist: str, song: str) -> None:
    p = parse_video(title, channel)
    assert p.artists == (artist,)
    assert p.title == song
    assert not p.is_official_audio


def test_iso_durations() -> None:
    assert parse_iso8601_duration("PT4M32S") == 272_000
    assert parse_iso8601_duration("PT1H2M3S") == 3_723_000
    assert parse_iso8601_duration("PT45S") == 45_000
    assert parse_iso8601_duration("P0D") == 0
    assert parse_iso8601_duration(None) is None
    assert parse_iso8601_duration("garbage") is None
