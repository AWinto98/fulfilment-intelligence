"""Local release controls. Only the foreground supervisor owns child processes."""
import argparse
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler
from uuid import uuid4

from fulfilment.api.prepare import build_sqlite
from scripts.check_investigations import populate

ROOT = Path("artifacts/release")
CONTROL = ROOT / "demo.lock"
STOP = ROOT / "stop"
PYTHON = sys.executable
LOCAL = "127.0.0.1"


def offline_env():
    # Never inherit a database target, provider configuration or telemetry destination.
    env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG") if k in os.environ}
    return dict(env, PYTHONPATH=f"{Path.cwd() / 'src'}:{Path.cwd()}", PYTHONNOUSERSITE="1",
                FULFILMENT_TRACE="off", STREAMLIT_BROWSER_GATHER_USAGE_STATS="false")


def get(port, path):
    with build_opener(ProxyHandler({})).open(f"http://{LOCAL}:{port}{path}", timeout=4) as response:
        return json.load(response)


def wait_ready(process, port):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Service stopped during startup. Check the release log.")
        try:
            status = get(port, "/ready")
            if status["status"] == "ready":
                return status
        except URLError:
            pass
        time.sleep(.1)
    raise RuntimeError("Local service failed its readiness probe. Check the release log.")


@contextmanager
def service(factory, port, env, log):
    # Pass the already-bound loopback socket to uvicorn. This avoids accidentally
    # checking another process, including on restart or during concurrent tests.
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((LOCAL, port))
        port = sock.getsockname()[1]
        fd = sock.fileno()
        proc = subprocess.Popen([PYTHON, "-m", "uvicorn", factory, "--factory", "--fd", str(fd),
                                 "--no-access-log", "--no-proxy-headers"], pass_fds=(fd,),
                                env=env, stdout=log, stderr=subprocess.STDOUT)
    try:
        yield proc, port, wait_ready(proc, port)
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


@contextmanager
def stack(db, ports, log):
    env = offline_env()
    with service("fulfilment.api.main:create_app", ports[0],
                 dict(env, API_BACKEND="sqlite", API_SQLITE=str(db)), log) as (api, api_port, _):
        with service("app.web:create_app", ports[1],
                     dict(env, DEMO_PORT=str(api_port)), log) as (web, web_port, status):
            if status["services"] != {"demo": "ready"} or status["optional"]["evaluation"] != "ready":
                raise RuntimeError("Expected the synthetic service and verified evaluation.")
            if get(api_port, "/health") != {"status": "ok"}:
                raise RuntimeError("Operations health check failed.")
            yield api, web, (api_port, web_port)


@contextmanager
def fixture(name):
    log_path = ROOT / f"{name}.log"
    print(f"Local service log: {log_path}", flush=True)
    with tempfile.TemporaryDirectory(dir=ROOT) as tmp, log_path.open("w") as log:
        db = Path(tmp) / "synthetic.sqlite"
        build_sqlite(db, populate)
        yield db, log


def stopped(lock):
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def stop():
    with CONTROL.open("a") as lock:
        if stopped(lock):
            print("Demo already stopped.")
            return
        STOP.touch()
        for _ in range(200):
            if stopped(lock):
                print("Demo stopped.")
                return
            time.sleep(.1)
    raise RuntimeError("Shutdown has not finished. Check the demo terminal.")


def demo():
    ports = (int(os.getenv("DEMO_PORT", "8021")), int(os.getenv("WEB_PORT", "5173")))
    with CONTROL.open("a") as lock:
        if not stopped(lock):
            raise SystemExit("This checkout already has a demo running.")
        STOP.unlink(missing_ok=True)
        with fixture("demo") as (db, log), stack(db, ports, log) as (api, web, (_, port)):
            print(f"Synthetic demo · offline · http://{LOCAL}:{port}/ · Ctrl+C or make stop", flush=True)
            while not STOP.exists():
                if any(child.poll() is not None for child in (api, web)):
                    raise RuntimeError("Service exited unexpectedly. Check artifacts/release/demo.log.")
                time.sleep(.2)


def smoke():
    ports = (0, 0)
    previous = None
    with fixture("smoke") as (db, log):
        for attempt in (1, 2):
            with stack(db, ports, log) as (api, web, ports):
                port, ui = ports
                query = "?run_id=demo&cutoff=2018-05-01T09:00:00&limit=100"
                queues = [get(port, "/v1/queue" + query + "&strategy=" + rule)
                          for rule in ("deadline", "milestone")]
                digest = sha256(json.dumps(queues, sort_keys=True).encode()).hexdigest()
                if previous and previous != digest:
                    raise RuntimeError("Queue output changed after restart.")
                previous = digest
                subprocess.run([PYTHON, "scripts/check_web.py", "--port", str(ui)],
                               check=True, env=offline_env(), timeout=120)
                if api.poll() is not None or web.poll() is not None:
                    raise RuntimeError("Service exited during walkthrough.")
            print(f"Pass {attempt} stopped both services. Queue SHA-256 {digest}")


def evaluation():
    name = "release_" + uuid4().hex
    for split in ("dev", "test"):
        subprocess.run([PYTHON, "-m", "evals.benchmark", split, "--name", name],
                       check=True, env=offline_env())
    scores = Path("artifacts/evals") / name / "test/scores.json"
    if scores.read_bytes() != Path("reports/evaluation.json").read_bytes():
        raise RuntimeError("Frozen investigation scores changed.")
    print("Matched the reviewed offline evaluation.")


if __name__ == "__main__":
    commands = {fn.__name__: fn for fn in (demo, stop, smoke, evaluation)}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=commands)
    os.umask(0o077)
    ROOT.mkdir(parents=True, exist_ok=True)
    signal.signal(signal.SIGTERM, signal.default_int_handler)
    try:
        commands[parser.parse_args().command]()
    except KeyboardInterrupt:
        raise SystemExit(130)
