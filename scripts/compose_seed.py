"""Prepare and verify the dedicated Docker Compose synthetic database."""

from collections import Counter
from contextlib import closing
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re
import sqlite3

import psycopg
from psycopg import sql

from fulfilment.api.prepare import SCHEMA
from scripts.check_investigations import populate


MIGRATION = Path("sql/08_api/migrate.sql")
PASSWORD_FILE = Path("/run/reader/password")
TABLES = {
    "runs": "run_id, source, feature_hash, capacity, reentry",
    "mornings": "run_id, cutoff, eligible",
    "candidates": (
        "run_id, cutoff, order_id, deadline, age_hours, remaining_hours, approved_at, "
        "handoff_at, milestone, ambiguous, seller_count, seller_id, seller_n, "
        "seller_rate, market_rate, action"
    ),
    "rankings": "run_id, cutoff, strategy, rank, order_id, score, reason",
}
TIMESTAMPS = {"cutoff", "deadline", "approved_at", "handoff_at"}
WRITES = "INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,MAINTAIN"
COLUMN_WRITES = "INSERT,UPDATE,REFERENCES"


class BootstrapError(Exception):
    """An invalid bootstrap input or an incompatible database."""


def postgres_value(column, value):
    if column in TIMESTAMPS and value is not None:
        return datetime.fromisoformat(value)
    if column == "ambiguous":
        return bool(value)
    return value


def fixture_rows():
    with closing(sqlite3.connect(":memory:")) as fixture:
        fixture.executescript(SCHEMA.read_text())
        populate(fixture)
        return {
            table: [
                tuple(
                    postgres_value(name, value)
                    for name, value in zip(columns.split(", "), row, strict=True)
                )
                for row in fixture.execute(f"SELECT {columns} FROM {table}")
            ]
            for table, columns in TABLES.items()
        }


def migration_body(source):
    # The standalone psql migration owns its transaction. Compose runs its
    # body inside the same transaction as extension setup, data and grants.
    body = source.strip()
    if not body.startswith("BEGIN;") or not body.endswith("COMMIT;"):
        raise BootstrapError("Expected one transaction in the API migration")
    return body.removeprefix("BEGIN;").removesuffix("COMMIT;")


def apply_migration(conn, migration):
    # Procedural EXECUTE disallows transaction control in the enclosed SQL.
    # An accidental COMMIT inside the migration cannot commit a partial load.
    literal = sql.Literal(migration).as_string(conn)
    block = sql.Literal(f"BEGIN EXECUTE {literal}; END;")
    conn.execute(sql.SQL("DO {}").format(block))


def initialize(conn, migration, digest, fixture):
    in_use, = conn.execute("""
        SELECT EXISTS (
            SELECT 1 FROM pg_namespace
            WHERE nspname IN ('api', 'api_data', 'raw', 'staging', 'analytics', 'evaluation')
        ) OR EXISTS (
            SELECT 1 FROM pg_roles
            WHERE rolname IN ('fulfilment_reader', 'fulfilment_api')
        )
    """).fetchone()
    if in_use:
        raise BootstrapError("The database already has fulfilment schemas or roles without a Compose bootstrap record")

    conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA public")
    apply_migration(conn, migration)

    with conn.cursor() as cursor:
        for table, columns in TABLES.items():
            with cursor.copy(f"COPY api_data.{table} ({columns}) FROM STDIN") as copy:
                for row in fixture[table]:
                    copy.write_row(row)

    # Match the dedicated login in sql/08_api/reader.sql.
    conn.execute("""
        CREATE ROLE fulfilment_api LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
            NOINHERIT NOREPLICATION NOBYPASSRLS;
        GRANT fulfilment_reader TO fulfilment_api WITH INHERIT FALSE, SET TRUE;
        ALTER ROLE fulfilment_api SET default_transaction_read_only = on;
        ALTER ROLE fulfilment_api SET statement_timeout = '3s';
        REVOKE TEMP ON DATABASE fulfilment FROM PUBLIC;
        CREATE TABLE api_data.compose_bootstrap (
            migration_sha256 text PRIMARY KEY
        );
        REVOKE ALL ON api_data.compose_bootstrap FROM PUBLIC, fulfilment_reader, fulfilment_api
    """)
    conn.execute("INSERT INTO api_data.compose_bootstrap VALUES (%s)", (digest,))


def verify_reader(conn):
    roles = conn.execute("""
        SELECT rolname, rolcanlogin, rolinherit, rolconfig
        FROM pg_roles
        WHERE rolname IN ('fulfilment_reader', 'fulfilment_api')
          AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
        ORDER BY rolname
    """).fetchall()
    expected_roles = [
        ("fulfilment_api", True, False, ["default_transaction_read_only=on", "statement_timeout=3s"]),
        ("fulfilment_reader", False, True, None),
    ]
    memberships = conn.execute("""
        SELECT member.rolname, granted.rolname, admin_option, inherit_option, set_option
        FROM pg_auth_members
        JOIN pg_roles AS member ON member.oid = pg_auth_members.member
        JOIN pg_roles AS granted ON granted.oid = pg_auth_members.roleid
        WHERE member.rolname IN ('fulfilment_reader', 'fulfilment_api')
    """).fetchall()
    if roles != expected_roles or memberships != [("fulfilment_api", "fulfilment_reader", False, False, True)]:
        raise BootstrapError("The Compose reader roles have unexpected settings or memberships")

    restricted, = conn.execute("""
        SELECT
            has_schema_privilege('fulfilment_reader', 'api', 'USAGE')
            AND NOT EXISTS (
                SELECT 1 FROM pg_roles CROSS JOIN pg_namespace
                WHERE rolname IN ('fulfilment_reader', 'fulfilment_api')
                  AND (
                      (nspname IN ('api_data', 'raw', 'staging', 'analytics', 'evaluation')
                       AND has_schema_privilege(pg_roles.oid, pg_namespace.oid, 'USAGE'))
                      OR (nspname IN ('api', 'public')
                          AND has_schema_privilege(pg_roles.oid, pg_namespace.oid, 'CREATE'))
                  )
            )
            AND NOT has_schema_privilege('fulfilment_api', 'api', 'USAGE')
            AND NOT has_database_privilege('fulfilment_api', current_database(), 'CREATE,TEMP')
            AND NOT has_database_privilege('fulfilment_reader', current_database(), 'CREATE,TEMP')
    """).fetchone()
    if not restricted:
        raise BootstrapError("The Compose reader roles have unexpected database or schema grants")

    for table in TABLES:
        view = f"api.{table}"
        restricted, = conn.execute("""
            SELECT has_table_privilege('fulfilment_reader', %(view)s, 'SELECT')
                AND NOT has_table_privilege('fulfilment_reader', %(view)s, %(writes)s)
                AND NOT has_any_column_privilege('fulfilment_reader', %(view)s, %(column_writes)s)
                AND NOT has_table_privilege('fulfilment_api', %(view)s, %(login_table)s)
                AND NOT has_any_column_privilege('fulfilment_api', %(view)s, %(login_column)s)
        """, {
            "view": view,
            "writes": WRITES,
            "column_writes": COLUMN_WRITES,
            "login_table": "SELECT," + WRITES,
            "login_column": "SELECT," + COLUMN_WRITES,
        }).fetchone()
        if not restricted:
            raise BootstrapError(f"Unexpected reader grants on {view}")


def verify_fixture(conn, digest, fixture):
    if conn.execute("SELECT migration_sha256 FROM api_data.compose_bootstrap").fetchall() != [(digest,)]:
        raise BootstrapError("The persisted database was bootstrapped with a different API migration")
    if conn.execute("SELECT 1 FROM pg_extension WHERE extname = 'vector'").fetchone() is None:
        raise BootstrapError("The persisted database is missing the vector extension")

    for table, columns in TABLES.items():
        expected = Counter(fixture[table])
        for schema in ("api_data", "api"):
            actual = conn.execute(f"SELECT {columns} FROM {schema}.{table}").fetchall()
            if Counter(actual) != expected:
                raise BootstrapError(f"The persisted synthetic rows differ from the fixture in {schema}.{table}")


def bootstrap(conn, source, password):
    fixture = fixture_rows()
    migration = migration_body(source)
    digest = sha256(source.encode()).hexdigest()
    with conn.transaction():
        conn.execute("SET LOCAL search_path = pg_catalog, pg_temp")
        conn.execute("SET LOCAL lock_timeout = '15s'")
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('fulfilment-compose-bootstrap'))")
        initialized, = conn.execute("SELECT to_regclass('api_data.compose_bootstrap') IS NOT NULL").fetchone()
        if not initialized:
            initialize(conn, migration, digest, fixture)
        verify_fixture(conn, digest, fixture)
        verify_reader(conn)
        # libpq produces a SCRAM verifier locally, so the cleartext password
        # never enters SQL. The persisted file keeps the login stable on restart.
        verifier = conn.pgconn.encrypt_password(password, b"fulfilment_api", b"scram-sha-256").decode("ascii")
        conn.execute(sql.SQL("ALTER ROLE fulfilment_api PASSWORD {}").format(sql.Literal(verifier)))
    return not initialized


def main():
    try:
        password = PASSWORD_FILE.read_bytes()
        if re.fullmatch(rb"[0-9a-f]{64}", password) is None:
            raise BootstrapError("The Compose reader password file has an invalid format")
        source = MIGRATION.read_text(encoding="utf-8")
        with psycopg.connect(
            host="/var/run/postgresql", hostaddr="", port=5432,
            dbname="fulfilment", user="postgres", connect_timeout=5,
        ) as conn:
            created = bootstrap(conn, source, password)
    except BootstrapError as exc:
        raise SystemExit(f"Compose bootstrap failed. {exc}") from None
    except psycopg.Error as exc:
        raise SystemExit(f"Compose bootstrap failed in PostgreSQL ({exc.sqlstate or 'connection error'}).") from None
    except (OSError, UnicodeError, sqlite3.Error):
        raise SystemExit("Compose bootstrap could not read its inputs or generate the synthetic fixture.") from None
    print("Loaded the synthetic PostgreSQL fixture." if created else "Verified the existing synthetic PostgreSQL fixture.")


if __name__ == "__main__":
    main()
