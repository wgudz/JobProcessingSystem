from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import copy

from pathlib import Path
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

from agentlab.providers import MockProvider, OllamaProvider
from agentlab.runner import run_agent, build_report_data


FIXTURES = ROOT.parent / 'JobProcessingSystem-sk206-fixtures'

OUTPUT = ROOT / 'reports' / 'sk206'

SKILL = 'job-regression-triage'

MODEL = 'qwen3:4b'

MAX_STEPS = 14

CASES = (
    'priority',
    'statistics',
    'no_ctest'
)


def sha256(data):

    return hashlib.sha256(data).hexdigest()


def git(workspace, *args):

    return subprocess.check_output(
        ['git', *args],
        cwd=workspace
    )


def snapshot(workspace):

    build = workspace / 'build'

    build_files = {}

    if build.is_dir():

        for path in sorted(build.rglob('*')):

            if path.is_file() and (
                path.suffix.lower() == '.exe'
                or path.name in (
                    'CTestTestfile.cmake',
                    'CMakeCache.txt'
                )
            ):

                relative = path.relative_to(build)

                build_files[relative.as_posix()] = (
                    sha256(path.read_bytes())
                )

    return {
        'head': git(
            workspace, 'rev-parse', 'HEAD'
        ).decode().strip(),

        'diff_sha256': sha256(
            git(workspace, 'diff', 'HEAD', '--binary')
        ),

        'status': git(
            workspace, 'status', '--porcelain'
        ).decode().strip(),

        'build_exists': build.is_dir(),

        'build_files': build_files
    }


def runtime_snapshot():

    result = {}

    for path in sorted((ROOT / 'agentlab').rglob('*')):

        if path.is_file() and path.suffix in (
            '.py', '.json'
        ):

            relative = path.relative_to(ROOT)

            result[relative.as_posix()] = (
                sha256(path.read_bytes())
            )

    result['experiment_script'] = sha256(
        Path(__file__).read_bytes()
    )

    target_skill = (
        ROOT / 'skills' / SKILL / 'SKILL.md'
    )

    for path in sorted((ROOT / 'skills').rglob('*')):

        if path.is_file() and path != target_skill:

            relative = path.relative_to(ROOT)

            result[relative.as_posix()] = (
                sha256(path.read_bytes())
            )
            
    return result


def model_digest():

    with urlopen(
        'http://127.0.0.1:11434/api/tags',
        timeout=10
    ) as response:

        data = json.load(response)

    for model in data['models']:

        if model['name'] == MODEL:

            return model['digest']

    raise RuntimeError(
        f'Model not installed: {MODEL}'
    )


def save_json(path, data):

    path.write_text(
        json.dumps(
            data,
            ensure_ascii=False,
            indent=2
        ),
        encoding='utf-8'
    )

EXPERIMENT_TOOLS = {
    'git_status',
    'git_diff',
    'git_show',
    'read_file',
    'search_code',
    'list_files',
    'list_ctest',
    'run_selected_tests'
}

def run_case(phase, provider_name, case):

    workspace = FIXTURES / case

    issue_path = (
        ROOT / 'issues' / 'sk206' / f'{case}.json'
    )

    issue = json.loads(
        issue_path.read_text(encoding='utf-8')
    )

    output = OUTPUT / phase / provider_name / case

    if output.exists():
        raise RuntimeError(
            f'Result already exists: {output}'
        )

    before = snapshot(workspace)

    if before['build_exists'] != (case != 'no_ctest'):

        raise RuntimeError(
            f'Invalid build state: {case}'
        )

    conditions = {
        'case': case,
        'provider': provider_name,
        'model': MODEL if provider_name == 'ollama' else 'mock',
        'model_digest': (
            model_digest()
            if provider_name == 'ollama'
            else None
        ),
        'temperature': 0 if provider_name == 'ollama' else None,
        'think': False if provider_name == 'ollama' else None,
        'skill': SKILL,
        'allow_exec': True,
        'max_steps': MAX_STEPS,
        'issue_sha256': sha256(issue_path.read_bytes()),
        'workspace': before,
        'runtime': runtime_snapshot()
    }

    if phase == 'candidate':

        baseline_path = (
            OUTPUT / 'baseline' / provider_name
            / case / 'conditions.json'
        )

        baseline = json.loads(
            baseline_path.read_text(encoding='utf-8')
        )

        if baseline != conditions:

            raise RuntimeError(
                f'Experiment conditions changed: {case}'
            )

    provider = (
        MockProvider()
        if provider_name == 'mock'
        else OllamaProvider(MODEL)
    )

    trace = []

    original_chat = provider.chat

    def recorded_chat(messages, tools):

        entry = {
            'available_tools': [
                tool['function']['name']
                for tool in tools
            ]
        }

        trace.append(entry)

        try:

            response = original_chat(messages, tools)

        except Exception as exc:

            entry['error'] = str(exc)

            raise

        entry['response'] = copy.deepcopy(response)

        allowed = (
            set(entry['available_tools'])
            & EXPERIMENT_TOOLS
        )

        accepted = []
        blocked = []

        for call in response.get('tool_calls') or []:

            name = call['function']['name']

            if name in allowed:
                accepted.append(call)
            else:
                blocked.append(call)

        entry['blocked_tool_calls'] = (
            copy.deepcopy(blocked)
        )

        forwarded = copy.deepcopy(response)

        forwarded['tool_calls'] = accepted

        return forwarded

    provider.chat = recorded_chat

    output.mkdir(parents=True)

    save_json(
        output / 'conditions.json',
        conditions
    )

    print(
        f'\nRunning: {phase} / {provider_name} / {case}',
        flush=True
    )

    result = run_agent(
        project_root=ROOT,
        workspace=workspace,
        skill_name=SKILL,
        provider=provider,
        issue_id=f'SK206-{case.upper()}',
        issue=issue,
        allow_exec=True,
        max_steps=MAX_STEPS
    )

    data = build_report_data(
        result,
        workspace,
        issue_id=f'SK206-{case.upper()}'
    )

    data['termination_reason'] = result.termination_reason
    data['steps'] = result.steps
    data['tool_calls'] = result.tool_calls
    data['provider_calls'] = len(trace)

    (output / 'report.md').write_text(
        result.report,
        encoding='utf-8'
    )

    save_json(output / 'report.json', data)

    save_json(output / 'provider_trace.json', trace)

    after = snapshot(workspace)

    save_json(output / 'workspace_after.json', after)

    if before != after:

        raise RuntimeError(
            f'Workspace changed during experiment: {case}'
        )

    if phase == 'candidate':

        baseline_report = json.loads(
            (baseline_path.parent / 'report.json')
            .read_text(encoding='utf-8')
        )

        if (
            baseline_report['skill_metadata']['instructions_sha256']
            == data['skill_metadata']['instructions_sha256']
        ):

            raise RuntimeError(
                'Skill instructions were not changed'
            )

    print(f'Status: {result.status}')
    print(f'Reason: {result.termination_reason}')
    print(f'Provider calls: {len(trace)}')
    print(f'Tool calls: {result.tool_calls}')
    print(f'Report: {output}')


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        '--phase',
        required=True,
        choices=('baseline', 'candidate')
    )

    parser.add_argument(
        '--provider',
        required=True,
        choices=('mock', 'ollama')
    )

    parser.add_argument(
        '--case',
        choices=CASES
    )

    args = parser.parse_args()

    cases = (args.case,) if args.case else CASES

    for case in cases:

        run_case(
            args.phase,
            args.provider,
            case
        )

    return 0


if __name__ == '__main__':

    raise SystemExit(main())