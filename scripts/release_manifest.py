"""Compare the local release with reviewed component versions, without reading private inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from fulfilment.ai import agent, briefing
from fulfilment.retrieval import search

MANIFEST = Path("release.json")
GROUPS = {
    "schema": ["sql/*/*.sql", "src/fulfilment/api/schema.sql"],
    "model": ["src/fulfilment/ml/*.py", "reports/model-card.md", "reports/advanced-model-card.md",
              "scripts/ml.sh", "scripts/mlflow.sh", "scripts/model-review.sh"],
    "prompts": ["src/fulfilment/ai/*.py"],
    "policy": ["policies/demo/procedures.json", "src/fulfilment/retrieval/*.py"],
    "benchmark": ["evals/manifest.json", "evals/manifest-replay-v2.json", "reports/evaluation.json"],
    "dependencies": ["pyproject.toml", "uv.lock", "requirements-release.txt", "frontend/package-lock.json"],
    "api": ["src/fulfilment/api/*.py", "scripts/check_investigations.py"],
    "workspace": ["frontend/src/*.ts", "frontend/src/*.tsx", "frontend/src/*.css",
                  "frontend/index.html", "frontend/build.mjs", "frontend/package.json",
                  "frontend/tsconfig.json", "app/*.py", "app/*.css", "app/*.js"],
    "container": ["Dockerfile", ".dockerignore", "scripts/container-entrypoint.sh",
                  "compose.yaml", "compose.tracking.yaml", "scripts/compose_seed.py"],
}


def fingerprint(patterns):
    files = {}
    for pattern in patterns:
        paths = list(Path(".").glob(pattern))
        if not paths:
            raise ValueError(f"Missing release input for {pattern}")
        for path in paths:
            files[path.as_posix()] = sha256(path.read_bytes()).hexdigest()
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def manifest():
    return {
        "release": "12-rc.3",
        "python": "3.12", "postgresql": "17",
        "api": "1.0", "schema": "features-v1", "ranking": ["deadline-v1", "milestone-v1"],
        "model": {"candidate": "XGBoost v1", "explanations": "tree-v1", "bundled": False},
        "prompts": [agent.VERSION, briefing.VERSION],
        "policy_index": {"model": search.MODEL, "dimensions": search.DIMENSIONS,
                         "threshold": search.MINIMUM_SIMILARITY, "corpus": "demo"},
        "evaluation": "offline-v1",
        "sha256": {group: fingerprint(patterns) for group, patterns in GROUPS.items()},
    }


def check(expected):
    actual = manifest()
    if actual != expected:
        changed = [key for key, value in actual["sha256"].items()
                   if value != expected.get("sha256", {}).get(key)]
        raise ValueError("Release mismatch: " + (", ".join(changed) or "component versions"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--print", action="store_true", help="Print proposed metadata for review.")
    if parser.parse_args().print:
        print(json.dumps(manifest(), indent=2))
    else:
        check(json.loads(MANIFEST.read_text()))
        print("Release components match release.json")
