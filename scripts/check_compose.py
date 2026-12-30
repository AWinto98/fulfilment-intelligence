"""Rehearse the Docker demo on a new, disposable Compose project only."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "fulfilment-test-" + uuid4().hex[:12]
ENV = dict(os.environ, FULFILMENT_WEB_PORT="0", FULFILMENT_STREAMLIT_PORT="0",
           COMPOSE_PROFILES="", COMPOSE_DISABLE_ENV_FILE="1")


def compose(*args, data=None, check=True, capture_errors=False):
    return subprocess.run(
        ["docker", "compose", "-p", PROJECT, "-f", "compose.yaml", *args],
        cwd=ROOT, env=ENV, check=check, text=True, input=data, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if capture_errors else None,
    )


def sql(statement):
    return compose("exec", "-T", "db", "psql", "-XqAt", "-v", "ON_ERROR_STOP=1",
                   "-U", "postgres", "-d", "fulfilment", data=statement).stdout.strip()


def failure_rehearsal():
    # A real DDL failure after table creation must roll back the entire import.
    sql("""
        CREATE FUNCTION reject_view() RETURNS event_trigger LANGUAGE plpgsql AS $$
        BEGIN RAISE EXCEPTION 'rehearsal: reject view'; END $$;
        CREATE EVENT TRIGGER fail_view ON ddl_command_start
            WHEN TAG IN ('CREATE VIEW') EXECUTE FUNCTION reject_view();
    """)
    result = compose("up", "-d", "--wait", "api", check=False)
    if result.returncode == 0 or "rehearsal: reject view" not in compose("logs", "db").stdout:
        raise RuntimeError("Did not observe the intended migration failure")
    if "api" in compose("ps", "--status", "running", "--services").stdout.splitlines():
        raise RuntimeError("API started after seed failure")
    if sql("""SELECT NOT EXISTS (SELECT FROM pg_extension WHERE extname='vector')
              AND to_regnamespace('api_data') IS NULL AND to_regnamespace('api') IS NULL
              AND NOT EXISTS (SELECT FROM pg_roles WHERE rolname='fulfilment_reader')""") != "t":
        raise RuntimeError("Failed migration left partial objects")
    sql("DROP EVENT TRIGGER fail_view; DROP FUNCTION reject_view()")
    print("Expected migration failure rolled back.", flush=True)


def verify():
    rows = sql("""
        SELECT (SELECT count(*) FROM api_data.runs),
               (SELECT count(*) FROM api_data.mornings),
               (SELECT count(*) FROM api_data.candidates),
               (SELECT count(*) FROM api_data.rankings),
               (SELECT extversion FROM pg_extension WHERE extname='vector'),
               NOT has_schema_privilege('fulfilment_api','api_data','usage'),
               NOT has_table_privilege('fulfilment_reader','api.rankings','insert');
    """)
    if rows != "1|3|130|260|0.8.1|t|t":
        raise RuntimeError(f"Unexpected fixture, extension or privileges: {rows}")
    # xmin changes if a repeated load silently replaces the same rows.
    identity = sql("SELECT string_agg(DISTINCT xmin::text, ',' ORDER BY xmin::text) FROM api_data.rankings")
    response = compose("exec", "-T", "api", "python", "-", data="""
import json, urllib.request
url = 'http://127.0.0.1:8000/v1/queue?run_id=demo&cutoff=2018-05-01T09:00:00&limit=100&strategy='
print(json.dumps([json.load(urllib.request.urlopen(url + rule, timeout=5))
                  for rule in ('deadline','milestone')], sort_keys=True))
""")
    digest = hashlib.sha256(response.stdout.strip().encode()).hexdigest()
    if digest != "41688166261f09b083b5358cbb4d5249acea95cbf38704923a2ed16b47e869c7":
        raise RuntimeError(f"Native Phase 12 queues differ: {digest}")
    for script, target in [("check_web.py", "5173"), ("check_ui.py", "8501")]:
        host, port = compose("port", "api", target).stdout.strip().rsplit(":", 1)
        if host != "127.0.0.1":
            raise RuntimeError("UI is not bound to loopback")
        subprocess.run([sys.executable, f"scripts/{script}", "--port", port],
                       cwd=ROOT, check=True, timeout=150)
    print(f"Fixture {rows}, ranking transaction {identity}, queues {digest}", flush=True)
    return identity


def main():
    print(f"Disposable project: {PROJECT}", flush=True)
    subprocess.run([sys.executable, "scripts/container-context.py"], cwd=ROOT,
                   check=True, stdout=subprocess.DEVNULL)
    compose("build", "seed")
    try:
        compose("up", "-d", "--wait", "db")
        failure_rehearsal()
        compose("up", "-d", "--wait")
        first = verify()
        sql("GRANT UPDATE (reason) ON api.rankings TO fulfilment_reader")
        result = compose("run", "--rm", "--no-deps", "-T", "seed", check=False, capture_errors=True)
        if result.returncode == 0 or "Unexpected reader grants on api.rankings" not in result.stdout:
            raise RuntimeError("Did not observe the intended reader grant rejection")
        print("Excessive column privilege rejected.", flush=True)
        sql("REVOKE UPDATE (reason) ON api.rankings FROM fulfilment_reader")
        compose("down")
        compose("up", "-d", "--wait")
        if verify() != first:
            raise RuntimeError("Repeated startup replaced the rankings")
    finally:
        compose("down", "--volumes")
        subprocess.run(["docker", "image", "rm", f"fulfilment:{PROJECT}-demo"], check=True)


if __name__ == "__main__":
    main()
