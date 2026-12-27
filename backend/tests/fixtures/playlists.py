"""Three fake party guests with overlapping but distinct taste.

alex  — indie rock (Spotify Premium)
bea   — indie + pop (YouTube Premium), titles in messy YouTube format
cam   — hip-hop with some indie (Spotify free); shares a couple of songs with the others
"""

from app.core.models import MemberInput, RawTrack


def sp(title: str, artist: str, isrc: str, sid: str, ms: int, *tags: str) -> RawTrack:
    return RawTrack(title, (artist,), ms, isrc, "spotify", sid, tags)


def yt(title: str, artist: str, vid: str, ms: int, *tags: str) -> RawTrack:
    return RawTrack(title, (artist,), ms, None, "youtube", vid, tags)


ALEX = MemberInput(
    "alex",
    (
        sp("Do I Wanna Know?", "Arctic Monkeys", "GBCEL1300362", "sp_diwk", 272_000, "indie rock"),
        sp("R U Mine?", "Arctic Monkeys", "GBCEL1200363", "sp_rum", 201_000, "indie rock"),
        sp("505", "Arctic Monkeys", "GBCEL0700074", "sp_505", 253_000, "indie rock"),
        sp("Reptilia", "The Strokes", "USRC10301236", "sp_rept", 221_000, "indie rock", "garage"),
        sp("Last Nite", "The Strokes", "USRC10100877", "sp_lastnite", 193_000, "indie rock"),
        sp(
            "The Less I Know the Better",
            "Tame Impala",
            "AUUM71500109",
            "sp_tlikb",
            216_000,
            "psychedelic",
            "indie",
        ),
        sp("Let It Happen", "Tame Impala", "AUUM71500100", "sp_lih", 467_000, "psychedelic"),
        sp("Mr. Brightside", "The Killers", "USIR20400274", "sp_mrb", 222_000, "indie rock"),
    ),
    lent_providers=frozenset({"spotify"}),
    premium_providers=frozenset({"spotify"}),
)

BEA = MemberInput(
    "bea",
    (
        yt(
            "Tame Impala - The Less I Know The Better (Official Video)",
            "Tame Impala - Topic",
            "yt_tlikb",
            218_000,
            "psychedelic",
            "indie",
        ),
        yt(
            "Do I Wanna Know? (Official Video)",
            "ArcticMonkeysVEVO",
            "yt_diwk_vevo",
            272_000,
            "indie rock",
        ),
        yt("Motion Sickness", "Phoebe Bridgers", "yt_motion", 230_000, "indie folk"),
        yt("Kyoto", "Phoebe Bridgers", "yt_kyoto", 184_000, "indie folk"),
        yt("Levitating (feat. DaBaby)", "Dua Lipa", "yt_lev", 203_000, "pop", "dance pop"),
        yt("Don't Start Now [Official Music Video]", "Dua Lipa", "yt_dsn", 183_000, "pop"),
        yt("Physical", "Dua Lipa", "yt_phys", 194_000, "pop", "dance pop"),
        yt("Mr. Brightside", "The Killers", "yt_mrb", 223_000, "indie rock"),
    ),
    lent_providers=frozenset({"youtube"}),
    premium_providers=frozenset({"youtube"}),
)

CAM = MemberInput(
    "cam",
    (
        sp("HUMBLE.", "Kendrick Lamar", "USUM71703861", "sp_humble", 177_000, "hip hop"),
        sp("DNA.", "Kendrick Lamar", "USUM71703853", "sp_dna", 185_000, "hip hop"),
        sp("Money Trees", "Kendrick Lamar", "USUM71210782", "sp_money", 386_000, "hip hop"),
        sp(
            "EARFQUAKE",
            "Tyler, The Creator",
            "USQX91900742",
            "sp_earf",
            190_000,
            "hip hop",
            "neo soul",
        ),
        sp("See You Again", "Tyler, The Creator", "USQX91700727", "sp_sya", 180_000, "hip hop"),
        sp(
            "The Less I Know The Better",
            "Tame Impala",
            "AUUM71500109",
            "sp_tlikb",
            216_000,
            "psychedelic",
        ),
        sp("Reptilia", "The Strokes", "USRC10301236", "sp_rept", 221_000, "indie rock"),
    ),
    lent_providers=frozenset({"spotify"}),
)

PARTY = [ALEX, BEA, CAM]
