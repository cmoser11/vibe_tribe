from app.adapters.manual import parse_csv, parse_line, parse_text


def test_parse_line_formats() -> None:
    t = parse_line("1. Arctic Monkeys – Do I Wanna Know? (4:32)")
    assert t is not None
    assert t.artists == ("Arctic Monkeys",)
    assert t.title == "Do I Wanna Know?"
    assert t.duration_ms == 272_000

    by = parse_line("Motion Sickness by Phoebe Bridgers")
    assert by is not None and by.artists == ("Phoebe Bridgers",) and by.title == "Motion Sickness"

    feat = parse_line("Dua Lipa feat. DaBaby - Levitating")
    assert feat is not None and feat.artists == ("Dua Lipa", "DaBaby")

    tyler = parse_line("Tyler, The Creator - EARFQUAKE")
    assert tyler is not None and tyler.artists == ("Tyler, The Creator",)
    duo = parse_line("Simon & Garfunkel - The Boxer")
    assert duo is not None and duo.artists == ("Simon & Garfunkel",)


def test_parse_text_reports_bad_lines() -> None:
    tracks, rejected = parse_text("# my mix\nKendrick Lamar - HUMBLE.\n\njust a title\n")
    assert [t.title for t in tracks] == ["HUMBLE."]
    assert rejected == ["just a title"]


def test_parse_csv_exportify_style() -> None:
    content = (
        "Track Name,Artist Name(s),Duration (ms),ISRC\n"
        "Reptilia,The Strokes,221000,USRC10301236\n"
        ",Missing Title,1,\n"
    )
    tracks, rejected = parse_csv(content)
    assert len(tracks) == 1
    assert tracks[0].isrc == "USRC10301236"
    assert tracks[0].duration_ms == 221_000
    assert rejected == ["row 3"]
