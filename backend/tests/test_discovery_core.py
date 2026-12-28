from app.core.discovery import Candidate, group_taste, rank, tag_fit
from app.core.models import MemberInput, RawTrack


def _m(mid: str, *tracks: RawTrack) -> MemberInput:
    return MemberInput(mid, tracks)


def test_each_member_counts_equally_and_shared_artists_lead() -> None:
    heavy = _m("a", *[RawTrack(f"Song {i}", ("Big Library",), tags=("rock",)) for i in range(50)],
               RawTrack("Shared", ("Both Like",), tags=("indie rock",)))  # fmt: skip
    light = _m("b", RawTrack("Other", ("Both Like",), tags=("indie rock",)),
               RawTrack("Lone", ("Light Fan",), tags=("lofi",)))  # fmt: skip
    taste = group_taste([heavy, light])
    names = [a for a, _, _ in taste.artists]
    assert names[0] == "Both Like"  # shared by both members
    # 50 tracks don't drown out the member with 2.
    assert taste.tags["lofi"] > 0.15
    assert taste.members == 2


def test_genres_map_common_tags_to_audius_genres() -> None:
    taste = group_taste(
        [_m("a", RawTrack("x", ("A",), tags=("indie rock", "lo-fi beats", "hip hop")))]
    )
    assert set(taste.genres(3)) == {"Alternative", "Lo-Fi", "Hip-Hop/Rap"}


def test_rank_skips_known_songs_caps_artists_and_uses_tag_fit() -> None:
    taste = group_taste([_m("a", RawTrack("Known Song", ("Kaia",), tags=("lofi",)),
                         RawTrack("Other", ("Kaia",), tags=("lofi", "chill")))])  # fmt: skip

    def cand(i: str, title: str, artist: str, w: float, tags: tuple[str, ...] = ()) -> Candidate:
        return Candidate("audius", i, title, (artist,), "r", w, tags=tags)

    out = rank(
        [
            cand("1", "Known Song", "Kaia", 1.0),  # already in the party
            cand("2", "New A", "Prolific", 0.9),
            cand("3", "New B", "Prolific", 0.9),
            cand("4", "New C", "Prolific", 0.9),  # third by the same artist: capped
            cand("5", "Chill One", "Someone", 0.5, ("lofi", "chill")),
            cand("6", "Loud One", "Someone Else", 0.5, ("metal",)),
        ],
        taste,
        per_artist=2,
    )
    ids = [c.id for c in out]
    assert "1" not in ids and "4" not in ids
    assert ids.index("5") < ids.index("6")  # same seed weight, better tag fit
    assert tag_fit(("lofi",), taste) > tag_fit(("metal",), taste) == 0


def test_one_seed_kind_cannot_crowd_out_the_rest() -> None:
    taste = group_taste([_m("a", RawTrack("x", ("A",)))])
    related = [
        Candidate("audius", f"r{i}", f"Rel {i}", (f"Artist {i}",), "r", 0.9, kind="related")
        for i in range(10)
    ]
    tagged = [
        Candidate("audius", f"t{i}", f"Tag {i}", (f"Other {i}",), "t", 0.3, kind="tag")
        for i in range(3)
    ]
    out = rank(related + tagged, taste, limit=6, max_share=0.5)
    assert [c.kind for c in out].count("related") == 3
    assert {c.id for c in out} >= {"t0", "t1", "t2"}
    # With nothing else to show, the cap gives way.
    assert len(rank(related, taste, limit=6, max_share=0.5)) == 6
