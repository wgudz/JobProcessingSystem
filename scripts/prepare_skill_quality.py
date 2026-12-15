from __future__ import annotations

import subprocess
from pathlib import Path

from regression_lab import SCENARIOS


ROOT = Path(__file__).resolve().parent.parent

FIXTURES = ROOT.parent / 'JobProcessingSystem-sk206-fixtures'


def run(args, cwd=ROOT):

    return subprocess.run(
        args,
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True
    ).stdout.strip()


def prepare_workspace(name, head):

    workspace = FIXTURES / name

    if workspace.exists():
        raise RuntimeError(
            f'Workspace already exists: {workspace}'
        )

    run([
        'git',
        'worktree',
        'add',
        '--detach',
        str(workspace),
        head
    ])

    actual_head = run(
        ['git', 'rev-parse', 'HEAD'],
        cwd=workspace
    )

    if actual_head != head:
        raise RuntimeError('Unexpected workspace HEAD')

    if name in SCENARIOS:

        relative, old, new = SCENARIOS[name]

        path = workspace / relative

        content = path.read_bytes()

        newline = (
            '\r\n' if b'\r\n' in content else '\n'
        )

        old = old.replace('\n', newline).encode('utf-8')
        new = new.replace('\n', newline).encode('utf-8')

        if content.count(old) != 1:
            raise RuntimeError(
                f'Unexpected source content: {path}'
            )

        path.write_bytes(
            content.replace(old, new, 1)
        )

    print(f'Workspace: {workspace}')
    print(f'HEAD: {actual_head}')

    print(
        run(
            ['git', 'diff', '--stat'],
            cwd=workspace
        )
    )


def main():

    if FIXTURES.exists():
        raise RuntimeError(
            f'Fixture directory already exists: {FIXTURES}'
        )

    head = run([
        'git',
        'rev-parse',
        'develop/ai'
    ])

    FIXTURES.mkdir()

    for name in (
        'priority',
        'statistics',
        'no_ctest'
    ):

        prepare_workspace(name, head)

    return 0


if __name__ == '__main__':
    raise SystemExit(main())