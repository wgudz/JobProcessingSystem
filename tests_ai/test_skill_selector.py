import tempfile
import unittest

import io
import json

from agentlab.cli import main

from pathlib import Path
from unittest.mock import patch

from agentlab.skill_selector import (
    DEFAULT_SKILL,
    discover_skills,
    select_skill,
    suggest_skills
)

import subprocess

from agentlab.runner import run_agent

class SkillSelectorTest(unittest.TestCase):

    def setUp(self):

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name)

        self.names = (
            'job-processing-triage',
            'job-regression-triage',
            'job-concurrency-review',
            'job-pr-review'
        )

        for name in self.names:

            self.write_skill(
                name,
                'Description of ' + name
            )

    def write_skill(
        self,
        name,
        description=None,
        declared_name=None
    ):

        directory = self.root / name
        directory.mkdir(exist_ok=True)

        content = (
            '---\n'
            f'name: {declared_name or name}\n'
        )

        if description is not None:
            content += (
                f'description: {description}\n'
            )

        content += (
            '---\n'
            'Skill instructions.\n'
        )

        (directory / 'SKILL.md').write_text(
            content,
            encoding='utf-8'
        )

    def catalog(self):

        return discover_skills(self.root)

    def test_discover_valid_skills(self):

        catalog = self.catalog()

        self.assertEqual(
            set(catalog.skills),
            set(self.names)
        )

        self.assertEqual(catalog.rejected, {})

        for name, skill in catalog.skills.items():

            self.assertEqual(
                skill.description,
                'Description of ' + name
            )

            self.assertEqual(
                skill.path,
                f'skills/{name}/SKILL.md'
            )

    def test_manual_selection(self):

        choice = select_skill(
            self.catalog(),
            'job-concurrency-review'
        )

        self.assertEqual(
            choice['selected'],
            'job-concurrency-review'
        )

        self.assertEqual(choice['mode'], 'manual')

        self.assertEqual(
            choice['path'],
            'skills/job-concurrency-review/SKILL.md'
        )

    def test_default_selection(self):

        choice = select_skill(self.catalog())

        self.assertEqual(
            choice['selected'],
            DEFAULT_SKILL
        )

        self.assertEqual(choice['mode'], 'default')

    def test_unknown_skill(self):

        with self.assertRaises(ValueError):

            select_skill(
                self.catalog(),
                'unknown-skill'
            )

    def test_invalid_selection_does_not_open_files(self):

        catalog = self.catalog()

        with patch.object(Path, 'open') as opened:

            for name in (
                '../secret',
                '../../secret',
                r'C:\Users\secret',
                '/etc/secret',
                'job-processing-triage/../secret'
            ):

                with self.subTest(name=name):

                    with self.assertRaises(ValueError):
                        select_skill(catalog, name)

            opened.assert_not_called()

    def test_missing_description(self):

        self.write_skill('invalid-skill')

        catalog = self.catalog()

        self.assertNotIn(
            'invalid-skill',
            catalog.skills
        )

        self.assertIn(
            'description',
            catalog.rejected['invalid-skill']
        )

    def test_mismatched_skill_name(self):

        self.write_skill(
            'incorrect-skill',
            'Description',
            declared_name='different-skill'
        )

        catalog = self.catalog()

        self.assertNotIn(
            'incorrect-skill',
            catalog.skills
        )

        self.assertIn(
            'incorrect-skill',
            catalog.rejected
        )

    def test_listing_does_not_read_references(self):

        references = (
            self.root
            / DEFAULT_SKILL
            / 'references'
        )

        references.mkdir()

        document = references / 'private.md'

        document.write_text(
            'Reference content.',
            encoding='utf-8'
        )

        opened = []
        original_open = Path.open

        def tracked_open(path, *args, **kwargs):

            opened.append(path.resolve())

            return original_open(
                path,
                *args,
                **kwargs
            )

        with patch.object(
            Path,
            'open',
            tracked_open
        ):
            self.catalog()

        self.assertEqual(len(opened), 4)

        self.assertTrue(
            all(
                path.name == 'SKILL.md'
                for path in opened
            )
        )

    def test_unique_suggestions(self):

        cases = {
            'Queue priority problem':
                'job-processing-triage',

            'Regression after recent changes':
                'job-regression-triage',

            'Possible race condition':
                'job-concurrency-review',

            'Pull request review':
                'job-pr-review'
        }

        catalog = self.catalog()

        for title, expected in cases.items():

            with self.subTest(title=title):

                suggestion = suggest_skills(
                    catalog,
                    {'title': title}
                )

                self.assertEqual(
                    suggestion['status'],
                    'unique'
                )

                self.assertEqual(
                    suggestion['candidates'][0]['name'],
                    expected
                )

                self.assertTrue(
                    suggestion['candidates'][0]['reasons']
                )

    def test_conflicting_suggestions(self):

        suggestion = suggest_skills(
            self.catalog(),
            {
                'title': 'Queue race condition'
            }
        )

        self.assertEqual(
            suggestion['status'],
            'ambiguous'
        )

        self.assertEqual(
            {
                candidate['name']
                for candidate in suggestion['candidates']
            },
            {
                'job-processing-triage',
                'job-concurrency-review'
            }
        )

    def test_no_matching_rule(self):

        suggestion = suggest_skills(
            self.catalog(),
            {'title': 'Unexpected behaviour'}
        )

        self.assertEqual(
            suggestion['status'],
            'no_match'
        )

        self.assertEqual(
            suggestion['candidates'],
            []
        )

        self.assertEqual(
            set(suggestion['available']),
            set(self.names)
        )

    def test_pr_metadata_suggestion(self):

        suggestion = suggest_skills(
            self.catalog(),
            {
                'title': 'Review proposed changes',
                'pr': {
                    'base': 'example',
                    'head': 'example'
                }
            }
        )

        self.assertEqual(
            suggestion['status'],
            'unique'
        )

        self.assertEqual(
            suggestion['candidates'][0]['name'],
            'job-pr-review'
        )

    def test_manual_selection_overrides_suggestion(self):

        catalog = self.catalog()

        suggestion = suggest_skills(
            catalog,
            {'title': 'Possible deadlock'}
        )

        choice = select_skill(
            catalog,
            'job-processing-triage'
        )

        self.assertNotEqual(
            suggestion['candidates'][0]['name'],
            choice['selected']
        )

        self.assertEqual(
            choice['mode'],
            'manual'
        )
    def test_cli_lists_skills_without_provider(self):

        stdout = io.StringIO()

        with (
            patch('agentlab.cli.MockProvider') as mock,
            patch('agentlab.cli.OllamaProvider') as ollama,
            patch('sys.stdout', stdout)
        ):

            result = main([
                '--list-skills'
            ])

        self.assertEqual(result, 0)

        mock.assert_not_called()
        ollama.assert_not_called()

        for name in self.names:

            self.assertIn(
                name,
                stdout.getvalue()
            )

    def test_cli_suggestion_without_provider(self):

        stdout = io.StringIO()

        with (
            patch('agentlab.cli.MockProvider') as mock,
            patch('agentlab.cli.OllamaProvider') as ollama,
            patch('sys.stdout', stdout)
        ):

            result = main([
                '--suggest-skill'
            ])

        self.assertEqual(result, 0)

        mock.assert_not_called()
        ollama.assert_not_called()

        data = json.loads(
            stdout.getvalue()
        )

        self.assertEqual(
            data['status'],
            'no_match'
        )

    def test_cli_manual_selection_overrides_suggestion(self):

        issue = {
            'title': 'Possible race condition',
            'symptoms': 'Unexpected behaviour',
            'expected': 'Correct behaviour'
        }

        (self.root / 'issue.json').write_text(
            json.dumps(issue),
            encoding='utf-8'
        )

        stdout = io.StringIO()

        with (
            patch('agentlab.cli.MockProvider') as mock,
            patch('agentlab.cli.OllamaProvider') as ollama,
            patch('sys.stdout', stdout)
        ):

            result = main([
                '--workspace', str(self.root),
                '--issue-id', 'SK205-TEST',
                '--issue-file', 'issue.json',
                '--suggest-skill',
                '--skill', 'job-processing-triage'
            ])

        self.assertEqual(result, 0)

        mock.assert_not_called()
        ollama.assert_not_called()

        data = json.loads(
            stdout.getvalue()
        )

        self.assertEqual(
            data['candidates'][0]['name'],
            'job-concurrency-review'
        )

        self.assertEqual(
            data['manual_selection']['selected'],
            'job-processing-triage'
        )

        self.assertEqual(
            data['manual_selection']['mode'],
            'manual'
        )
    def test_same_issue_different_skill_execution(self):

        workspace = self.root / 'workspace'
        workspace.mkdir()

        project_root = Path(
            __file__
        ).resolve().parent.parent

        def write(relative, content):

            path = workspace / relative

            path.parent.mkdir(
                parents=True,
                exist_ok=True
            )

            path.write_text(
                content,
                encoding='utf-8'
            )

        def git(*args):

            return subprocess.run(
                ['git', *args],
                cwd=workspace,
                capture_output=True,
                text=True,
                check=True
            ).stdout

        write(
            'CMakeLists.txt',
            'cmake_minimum_required(VERSION 3.20)\n'
            'project(test NONE)\n'
        )

        write(
            'include/job_system/thread_safe_queue.h',
            'template<class T> class ThreadSafeQueue {};\n'
        )

        write(
            'tests/thread_safe_queue_test.cpp',
            'int main() { return 0; }\n'
        )

        git('init')
        git('config', 'user.name', 'Test')
        git('config', 'user.email', 'test@example.com')
        git('add', '.')
        git('commit', '-m', 'Initial state')

        write(
            'include/job_system/thread_safe_queue.h',
            '// Queue implementation change\n'
            'template<class T> class ThreadSafeQueue {};\n'
        )

        issue = {
            'title': 'thread_safe_queue regression',
            'symptoms': 'Possible race condition in thread_safe_queue',
            'expected': 'Correct queue synchronization',
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        class Provider:

            model = 'comparison-test'

            def chat(self, messages, tools):

                return {
                    'content': (
                        '## Facts\n'
                        '- Sprawdzono stan Git (EVID-001).\n\n'
                        '## Hypotheses\n'
                        'Brak potwierdzonej regresji.\n\n'
                        '## Minimal fix\n'
                        'Brak uzasadnionej poprawki.\n\n'
                        '## Test plan\n'
                        'Testy nie zostały uruchomione.\n\n'
                        '## Risks\n'
                        'Brak wystarczających dowodów:\n'
                        'Nie potwierdzono defektu.\n\n'
                        '## Final result\n'
                        'Wymagana dalsza weryfikacja.'
                    )
                }

        results = {}

        for name in (
            'job-regression-triage',
            'job-concurrency-review'
        ):

            result = run_agent(
                project_root=project_root,
                workspace=workspace,
                skill_name=name,
                provider=Provider(),
                issue_id='SK205-COMPARISON',
                issue=issue,
                allow_exec=False
            )

            self.assertEqual(
                result.skill_selection['selected'],
                name
            )

            self.assertTrue(result.events)

            for event in result.events:

                self.assertEqual(
                    event['result']['status'],
                    'OK'
                )

            results[name] = [
                (event['tool'], event['arguments'])
                for event in result.events
            ]

        regression = results['job-regression-triage']
        concurrency = results['job-concurrency-review']

        self.assertNotEqual(
            regression,
            concurrency
        )

        self.assertIn(
            (
                'read_file',
                {
                    'path': 'tests/thread_safe_queue_test.cpp'
                }
            ),
            regression
        )

        self.assertIn(
            (
                'read_file',
                {
                    'path': 'include/job_system/thread_safe_queue.h'
                }
            ),
            concurrency
        )

        self.assertEqual(
            concurrency[0][0],
            'git_status'
        )

        self.assertEqual(
            concurrency[1][0],
            'git_diff'
        )

        for name, events in results.items():

            print('\nSkill:', name)

            for tool, arguments in events:

                print(' ', tool, arguments)
if __name__ == '__main__':
    unittest.main()