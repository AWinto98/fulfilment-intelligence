"""Docker-free checks of the exact context that will be sent to the builder."""
import importlib.util
from pathlib import Path
import shutil

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('container_context', ROOT / 'scripts/container-context.py')
context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(context)


def test_actual_build_context_excludes_private_material():
    files = context.inspect_context(ROOT)
    assert files
    assert not any(any(part in {'.local', '.git', '.env', 'artifacts', 'data',
                               '__pycache__', 'node_modules', 'ml', 'evals', 'tests'}
                       for part in Path(name).parts) for name in files)
    assert not any('Marketplace_Fulfilment' in name for name in files)
    assert not any(Path(name).suffix in {'.sqlite', '.pkl', '.joblib', '.csv', '.pyc'} for name in files)
    assert 'frontend/package-lock.json' in files
    assert 'reports/evaluation.json' in files


def test_context_rejects_broad_exceptions(tmp_path):
    (tmp_path / '.dockerignore').write_text('**\n!src/**\n')
    with pytest.raises(ValueError, match='Nonliteral'):
        context.inspect_context(tmp_path)


def test_context_rejects_private_exception(tmp_path):
    (tmp_path / '.dockerignore').write_text('**\n!.local/secret.py\n')
    with pytest.raises(ValueError, match='Unreviewed'):
        context.inspect_context(tmp_path)


def test_context_rejects_symlinked_inputs(tmp_path):
    files = context.inspect_context(ROOT)
    for name in files:
        target = tmp_path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, target)
    source = tmp_path / 'app/backend.py'
    source.unlink()
    source.symlink_to(ROOT / 'app/backend.py')
    with pytest.raises(ValueError, match='Symlinks'):
        context.inspect_context(tmp_path)


def test_nonroot_locked_build_and_loopback_api():
    dockerfile = (ROOT / 'Dockerfile').read_text()
    assert 'USER 10001:10001' in dockerfile
    assert 'npm ci --no-audit --no-fund' in dockerfile
    assert '--no-deps -r requirements-release.txt' in dockerfile
    assert 'COPY . ' not in dockerfile
    entrypoint = (ROOT / 'scripts/container-entrypoint.sh').read_text()
    assert '--host 127.0.0.1' in entrypoint
    assert '--no-access-log --no-proxy-headers' in entrypoint


def test_context_rejects_directory_exceptions(tmp_path):
    (tmp_path / '.dockerignore').write_text('**\n!app/\n')
    with pytest.raises(ValueError, match='Directory'):
        context.inspect_context(tmp_path)


def test_context_rejects_dockerfile_specific_override(tmp_path):
    (tmp_path / 'Dockerfile.dockerignore').write_text('')
    with pytest.raises(ValueError, match='overrides'):
        context.inspect_context(tmp_path)
