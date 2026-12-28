from app.core.models import RawTrack
from app.core.taste import build_vector, combine, from_json, similarity, to_json


def _t(artist: str, title: str, *tags: str, provider: str = "manual") -> RawTrack:
    return RawTrack(title=title, artists=(artist,), provider=provider, tags=tags)  # type: ignore[arg-type]


INDIE = [
    _t("Phoebe Bridgers", "Kyoto", "indie"),
    _t("Phoebe Bridgers", "Motion Sickness", "indie"),
    _t("Big Thief", "Not", "indie", "folk"),
    _t("Mitski", "Nobody", "indie"),
]
INDIE_2 = [
    _t("phoebe bridgers", "Garden Song", "indie"),
    _t("Big Thief", "Simulation Swarm", "folk"),
    _t("Japanese Breakfast", "Be Sweet", "indie"),
]
METAL = [_t("Metallica", "One", "metal"), _t("Slayer", "Angel of Death", "metal")]


def test_similar_tastes_score_higher_and_explain_why() -> None:
    a, b, c = build_vector(INDIE), build_vector(INDIE_2), build_vector(METAL)
    ab, ac = similarity(a, b), similarity(a, c)
    assert ab.score > 0.4 > ac.score
    assert ac.score == 0.0 and ac.shared_artists == ()
    assert ab.shared_artists[0] == "Phoebe Bridgers"  # strongest shared artist first
    assert "indie" in ab.shared_tags
    assert similarity(a, a).score == 1.0


def test_repeat_songs_count_once_and_big_artists_are_damped() -> None:
    v = build_vector(INDIE + INDIE)  # same library added to two parties
    assert v.songs == 4
    assert v.artists == build_vector(INDIE).artists
    many = build_vector([_t("Prolific", f"Song {i}") for i in range(100)] + [_t("Once", "Hit")])
    assert many.artists["once"] > 0.05  # sqrt damping keeps small artists visible


def test_group_weighs_members_equally_and_round_trips() -> None:
    big = build_vector([_t("Metallica", f"Song {i}", "metal") for i in range(50)])
    small = build_vector(INDIE[:1])
    group = combine([big, small])
    assert abs(group.artists["metallica"] - group.artists["phoebebridgers"]) < 1e-6
    assert from_json(to_json(group)).artists == group.artists
    assert combine([]).empty and similarity(group, combine([])).score == 0.0
