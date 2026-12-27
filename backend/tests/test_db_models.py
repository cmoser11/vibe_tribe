from sqlalchemy import create_engine, inspect

from app.db.models import Base


def test_schema_creates() -> None:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    tables = set(inspect(engine).get_table_names())
    assert {
        "users",
        "service_accounts",
        "canonical_tracks",
        "track_refs",
        "parties",
        "party_members",
        "contributions",
        "master_playlists",
        "master_entries",
    } <= tables
