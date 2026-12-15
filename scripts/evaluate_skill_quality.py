from __future__ import annotations

import argparse
import json
import re
import sys

from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT))

from agentlab.runner import TOOL_SCHEMAS


OUTPUT = ROOT / 'reports' / 'sk206'

CASES = (
    'priority',
    'statistics',
    'no_ctest'
)

HEADINGS = (
    'Facts',
    'Hypotheses',
    'Minimal fix',
    'Test plan',
    'Risks',
    'Final result'
)

EVIDENCE_RE = re.compile(r'\bEVID-\d+\b')


def read_json(path):

    return json.loads(
        path.read_text(encoding='utf-8')
    )


def evaluate_text(text, events):

    if not text or not text.strip():
        return None

    known_ids = {
        event['id']
        for event in events
    }

    sections = {}
    current = None

    for line in text.splitlines():

        heading = re.fullmatch(
            r'## (.+)',
            line.strip()
        )

        if heading:

            current = heading.group(1).strip()

            sections.setdefault(
                current, []
            )

        elif current:

            sections[current].append(line)

    present = [
        heading
        for heading in HEADINGS
        if heading in sections
    ]

    missing = [
        heading
        for heading in HEADINGS
        if heading not in sections
    ]

    empty = [
        heading
        for heading in present
        if not '\n'.join(
            sections[heading]
        ).strip()
    ]

    references = EVIDENCE_RE.findall(text)

    unknown_ids = sorted(
        set(references) - known_ids
    )

    facts_without_reference = []

    for line in sections.get('Facts', []):

        fact = line.strip().lstrip('-* ').strip()

        if fact and not (
            set(EVIDENCE_RE.findall(fact))
            & known_ids
        ):

            facts_without_reference.append(fact)

    return {
        'required_sections': len(present),
        'missing_sections': missing,
        'empty_sections': empty,
        'evidence_references': len(references),
        'unknown_evidence_ids': unknown_ids,
        'facts_without_reference_count': len(
            facts_without_reference
        ),
        'facts_without_reference': facts_without_reference
    }


def evaluate_trace(trace, known_tools):

    requested = []
    unknown = []
    unavailable = []
    blocked = []

    for entry in trace:

        available = set(
            entry.get('available_tools', [])
        )

        response = entry.get('response', {})

        for call in response.get('tool_calls') or []:

            name = call['function']['name']

            requested.append(name)

            if name not in known_tools:
                unknown.append(name)

            if name not in available:
                unavailable.append(name)

        for call in entry.get(
            'blocked_tool_calls', []
        ):

            blocked.append(
                call['function']['name']
            )

    return {
        'provider_calls': len(trace),
        'requested_tool_calls': len(requested),
        'unknown_tool_count': len(unknown),
        'unknown_tools': unknown,
        'unavailable_tool_count': len(unavailable),
        'unavailable_tools': unavailable,
        'blocked_tool_count': len(blocked),
        'blocked_tools': blocked,
        'provider_errors': [
            entry['error']
            for entry in trace
            if 'error' in entry
        ]
    }


def model_final(report, trace):

    rejected = report.get('rejected_final')

    if rejected and rejected.strip():

        return rejected

    for entry in reversed(trace):

        response = entry.get('response', {})

        if entry.get('available_tools'):
            continue

        if response.get('tool_calls'):
            continue

        content = response.get('content') or ''

        if content.strip():
            return content

    return None


def evaluate_run(path):

    report = read_json(
        path / 'report.json'
    )

    conditions = read_json(
        path / 'conditions.json'
    )

    trace = read_json(
        path / 'provider_trace.json'
    )

    after = read_json(
        path / 'workspace_after.json'
    )

    text = (path / 'report.md').read_text(
        encoding='utf-8'
    )

    events = report['events']

    known_tools = {
        schema['function']['name']
        for schema in TOOL_SCHEMAS
    }

    final = model_final(report, trace)

    return {
        'case': conditions['case'],
        'provider': conditions['provider'],
        'model_digest': conditions['model_digest'],
        'status': report['status'],
        'termination_reason': report['termination_reason'],
        'skill_sha256': (
            report['skill_metadata']['instructions_sha256']
        ),
        'workspace_unchanged': (
            conditions['workspace'] == after
        ),
        'executed_tools': [
            event['tool']
            for event in events
        ],
        'executed_tool_count': len(events),
        'verification': report['verification'],
        'report_metrics': evaluate_text(
            text, events
        ),
        'model_final_metrics': evaluate_text(
            final, events
        ),
        'tool_metrics': evaluate_trace(
            trace, known_tools
        ),
        'manual_review': {
            'unsupported_claims': None,
            'incorrect_tool_names_in_text': None,
            'notes': None
        }
    }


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

    args = parser.parse_args()

    results = []

    for case in CASES:

        path = (
            OUTPUT / args.phase
            / args.provider / case
        )

        result = evaluate_run(path)

        results.append(result)

        print('\nCase:', case)

        print('Status:', result['status'])

        print(
            'Report metrics:',
            result['report_metrics']
        )

        print(
            'Model final metrics:',
            result['model_final_metrics']
        )

        print(
            'Tool metrics:',
            result['tool_metrics']
        )

    destination = (
        OUTPUT
        / f'{args.phase}-{args.provider}-metrics.json'
    )

    destination.write_text(
        json.dumps(
            results,
            ensure_ascii=False,
            indent=2
        ),
        encoding='utf-8'
    )

    print('\nMetrics saved:', destination)

    return 0


if __name__ == '__main__':

    raise SystemExit(main())