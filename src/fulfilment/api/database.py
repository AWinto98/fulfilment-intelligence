"""A short read-only transaction per operation, using the approved relation names."""
from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from time import monotonic

import psycopg
from psycopg.rows import dict_row


class Database:
    def __init__(self, sqlite_path: Path | None = None):
        self.path = sqlite_path

    @contextmanager
    def read(self):
        if self.path is not None:
            uri = self.path.resolve().as_uri() + "?mode=ro"
            with closing(sqlite3.connect(uri, uri=True, timeout=2)) as conn:
                conn.row_factory = sqlite3.Row
                conn.execute("PRAGMA query_only=ON")
                conn.execute("PRAGMA trusted_schema=OFF")
                conn.execute("BEGIN")
                deadline = monotonic() + 3
                conn.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
                yield Queries(conn)
        else:
            # libpq environment belongs to a dedicated reader login, never the loader.
            with psycopg.connect(connect_timeout=3, row_factory=dict_row) as conn:
                conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
                conn.execute("SET LOCAL ROLE fulfilment_reader")
                conn.execute("SET LOCAL search_path = pg_catalog, api, pg_temp")
                conn.execute("SET LOCAL statement_timeout = '3s'")
                yield Queries(conn)


class Queries:
    def __init__(self, connection):
        self.conn = connection

    def rows(self, statement, *args):
        if not isinstance(self.conn, sqlite3.Connection):
            statement = statement.replace("?", "%s")
        return [dict(row) for row in self.conn.execute(statement, args)]

    def one(self, statement, *args):
        rows = self.rows(statement, *args)
        return rows[0] if rows else None
