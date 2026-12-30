#!/usr/bin/env python3
"""Inspect the actual files admitted by our literal-only Docker context allowlist.

Rejects general ignore syntax so this audit and Docker cannot silently disagree
about wildcard matching. The initial ** rule excludes every file until its exact exception is encountered;
directory exceptions are rejected because Docker can include their descendants.
"""
import argparse
import json
from pathlib import Path, PurePosixPath
import re

REVIEWED = re.compile(
    r'(?:Dockerfile|\.dockerignore|requirements-release\.txt|'
    r'reports/evaluation\.json|policies/demo/procedures\.json|'
    r'sql/08_api/migrate\.sql|scripts/(?:compose_seed\.py|check_investigations\.py|container-entrypoint\.sh)|'
    r'src/fulfilment/__init__\.py|'
    r'src/fulfilment/(?:api|ai|retrieval)/[a-z_]+\.(?:py|sql)|'
    r'app/[a-z_]+\.(?:py|js|css)|'
    r'frontend/(?:package(?:-lock)?\.json|tsconfig\.json|build\.mjs|index\.html)|'
    r'frontend/src/[A-Za-z_][A-Za-z_0-9]*(?:\.d)?\.(?:ts|tsx|css))'
)


def inspect_context(root: Path) -> list[str]:
    override = root / 'Dockerfile.dockerignore'
    if override.exists() or override.is_symlink():
        raise ValueError('Dockerfile.dockerignore overrides the reviewed context')
    rules = [s.strip() for s in (root / '.dockerignore').read_text().splitlines()
             if s.strip() and not s.lstrip().startswith('#')]
    if not rules or rules[0] != '**':
        raise ValueError('Context must begin with deny-all **')
    paths = []
    for rule in rules[1:]:
        if not rule.startswith('!'):
            raise ValueError('Only exact exceptions are permitted')
        name = rule[1:]
        path = PurePosixPath(name)
        if (not name or path.is_absolute() or '..' in path.parts
                or any(c in name for c in '*?[]\\') or str(path) != name.rstrip('/')):
            raise ValueError('Nonliteral or unsafe context exception')
        if name.endswith('/'):
            raise ValueError('Directory exceptions are prohibited')
        if not REVIEWED.fullmatch(name):
            raise ValueError('Unreviewed context path: ' + name)
        actual = root / name
        if any(p.is_symlink() for p in [actual, *actual.parents] if p != root.parent):
            raise ValueError('Symlinks cannot enter the build context: ' + name)
        if not actual.is_file():
            raise ValueError('Missing context file: ' + name)
        paths.append(name)
    required = {'scripts/compose_seed.py', 'sql/08_api/migrate.sql', 'Dockerfile', '.dockerignore', 'requirements-release.txt',
                'frontend/package-lock.json', 'scripts/container-entrypoint.sh',
                'src/fulfilment/api/schema.sql', 'policies/demo/procedures.json'}
    if not required <= set(paths):
        raise ValueError('Required container inputs missing')
    return sorted(paths)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    files = inspect_context(args.root)
    print(json.dumps({'files': files, 'count': len(files),
                      'bytes': sum((args.root / name).stat().st_size for name in files)}, indent=2))


if __name__ == '__main__':
    main()
