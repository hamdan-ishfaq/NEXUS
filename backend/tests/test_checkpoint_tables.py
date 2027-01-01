"""The tables LangGraph saves its steps in."""
import psycopg

from src import syncdb
from src.services.processing import checkpointer

TABLES = "checkpoint_migrations, checkpoints, checkpoint_blobs, checkpoint_writes"


def test_come_back_when_the_database_is_rebuilt_while_running(client):
    with checkpointer():
        pass
    with psycopg.connect(syncdb.database_url("")) as connection:
        before = connection.execute("SELECT count(*) FROM checkpoints").fetchone()[0]
        # Renamed, not dropped: these tests never throw data away.
        connection.execute("CREATE SCHEMA aside")
        for table in TABLES.split(", "):
            connection.execute(f"ALTER TABLE {table} SET SCHEMA aside")
    try:
        with checkpointer() as saver:
            assert saver.get_tuple({"configurable": {"thread_id": "none"}}) is None
    finally:
        with psycopg.connect(syncdb.database_url("")) as connection:
            connection.execute(f"DROP TABLE {TABLES}")  # the empty ones just made
            for table in TABLES.split(", "):
                connection.execute(f"ALTER TABLE aside.{table} SET SCHEMA public")
            connection.execute("DROP SCHEMA aside")
    with psycopg.connect(syncdb.database_url("")) as connection:
        assert connection.execute("SELECT count(*) FROM checkpoints").fetchone()[0] == before
