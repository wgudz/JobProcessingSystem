"""Offline unit tests: Skills, allowlist, provider protocol, tool loop, and reporting."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlab.providers import MockProvider, OllamaProvider
from agentlab.runner import (
    run_agent, save_report, 
    get_verification_status, 
    save_evidence_journal, 
    validate_evidence_references,
    parse_model_findings,
    validate_machine_report,
    validate_report_consistency,
    AgentResult,
    COMPLETED,
    VERIFICATION_PASSED,
    save_json_report,
    create_analysis_plan,
    plan_is_complete
    
)
from agentlab.skill_loader import load_skill, load_skill_references
from agentlab.tools import (
    ToolExecutor,
    TOOL_SCHEMAS,
    validate_tool_result,
    make_tool_result
)
from agentlab.cli import main

from urllib.error import HTTPError

import subprocess

ROOT = Path(__file__).resolve().parent.parent

class BaseCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)
        (self.ws / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(test NONE)\nenable_testing()\nadd_test(NAME pass_test COMMAND ${CMAKE_COMMAND} -E true)\n')
        for name in ('src', 'include/job_system', 'tests'):
            (self.ws / name).mkdir(parents=True, exist_ok=True)
        (self.ws / 'src/statistics.cpp').write_text('++cancelled_;\n')
        (self.ws / 'include/job_system/thread_safe_queue.h').write_text('template<class T> class ThreadSafeQueue {};\n')
        (self.ws / 'tests/thread_safe_queue_test.cpp').write_text('int main(){return 0;}\n')

class AnalysisPlanTest(BaseCase):

    def test_two_issues_have_different_scope(self):
        test_map = {
            'thread_safe_queue': [
                'thread_safe_queue_test'
            ],
            'statistics': [
                'statistics_test'
            ],
            'worker_pool': [
                'worker_pool_test'
            ]
        }

        first = {
            'title': 'Queue regression',
            'symptoms': 'thread_safe_queue problem',
            'expected': 'queue works',
            'suspected_tests': []
        }

        second = {
            'title': 'Statistics and worker pool regression',
            'symptoms': (
                'statistics and worker_pool '
                'both look incorrect'
            ),
            'expected': 'both modules work',
            'suspected_tests': []
        }

        plan_one = create_analysis_plan(
            first,
            test_map,
            True
        )

        plan_two = create_analysis_plan(
            second,
            test_map,
            True
        )

        tests_one = [
            step['arguments']['tests'][0]
            for step in plan_one
            if step['tool']
            == 'run_selected_tests'
        ]

        tests_two = [
            step['arguments']['tests'][0]
            for step in plan_two
            if step['tool']
            == 'run_selected_tests'
        ]

        self.assertEqual(
            tests_one,
            ['thread_safe_queue_test']
        )

        self.assertIn(
            'statistics_test',
            tests_two
        )

        self.assertIn(
            'worker_pool_test',
            tests_two
        )


    def test_without_allow_exec_tests_are_skipped(self):
        issue = {
            'title': 'Queue regression',
            'symptoms': 'thread_safe_queue',
            'expected': 'queue works',
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        plan = create_analysis_plan(
            issue,
            {
                'thread_safe_queue': [
                    'thread_safe_queue_test'
                ]
            },
            False
        )

        selected = [
            step
            for step in plan
            if step['tool']
            == 'run_selected_tests'
        ]

        self.assertEqual(
            selected[0]['status'],
            'SKIPPED'
        )

        self.assertIn(
            'not confirmed',
            selected[0]['skip_reason']
        )
    def test_regression_triage_plan_reads_test_and_diff(self):
        issue = {
            'title': 'Queue regression',
            'symptoms': 'thread_safe_queue_test fails',
            'expected': 'queue works',
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        plan = create_analysis_plan(
            issue,
            {
                'thread_safe_queue': [
                    'thread_safe_queue_test'
                ]
            },
            True,
            'job-regression-triage'
        )

        reads = [
            step
            for step in plan
            if step['tool'] == 'read_file'
        ]

        self.assertEqual(
            reads[0]['arguments']['path'],
            'tests/thread_safe_queue_test.cpp'
        )

        self.assertIn(
            'git_diff',
            [
                step['tool']
                for step in plan
            ]
        )

    def test_max_steps_one_keeps_plan(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [{
                        'function': {
                            'name': 'list_files',
                            'arguments': {}
                        }
                    }]
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider(),
            max_steps=1
        )

        self.assertEqual(
            agent.status,
            'BLOCKED'
        )

        self.assertEqual(
            agent.termination_reason,
            'max_steps_reached'
        )

        self.assertTrue(agent.plan)

        self.assertTrue(
            agent.plan_history
        )


    def test_failed_test_reorders_plan(self):
        issue = {
            'title': 'Two failing modules',
            'symptoms': (
                'thread_safe_queue and statistics'
            ),
            'expected': 'both tests pass',
            'suspected_tests': [
                'thread_safe_queue_test',
                'statistics_test'
            ]
        }

        class Provider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'run_selected_tests',
                                'arguments': {
                                    'tests': [
                                        'thread_safe_queue_test'
                                    ]
                                }
                            }
                        }]
                    }

                if self.calls == 2:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'search_code',
                                'arguments': {
                                    'query': 'thread_safe_queue'
                                }
                            }
                        }]
                    }

                return {
                    'content': (
                        '## Facts\n'
                        '- Test failed EVID-001\n'
                        '- Code inspected EVID-002\n'
                        '## Hypotheses\n'
                        'Queue regression.\n'
                        '## Minimal fix\n'
                        'Inspect minimal queue change.\n'
                        '## Test plan\n'
                        'Re-run selected tests.\n'
                        '## Risks\n'
                        'Other module remains unconfirmed.\n'
                        '## Final result\n'
                        'Analysis completed.'
                    )
                }

        fake_results = [
            make_tool_result(
                'run_selected_tests',
                {
                    'tests': [
                        'thread_safe_queue_test'
                    ]
                },
                'COMMAND_FAILED',
                exit_code=8,
                stdout='FAILED'
            ),
            make_tool_result(
                'search_code',
                {
                    'query': 'thread_safe_queue'
                },
                'OK',
                exit_code=0,
                stdout='{"count": 1}'
            )
        ]

        with patch(
            'agentlab.runner.ToolExecutor.execute',
            side_effect=fake_results
        ):
            agent = run_agent(
                ROOT,
                self.ws,
                'job-processing-triage',
                Provider(),
                issue_id='BUG-110',
                issue=issue,
                allow_exec=True
            )

        self.assertEqual(
            agent.events[0]['result']['status'],
            'COMMAND_FAILED'
        )

        revisions = agent.plan_history

        self.assertGreaterEqual(
            len(revisions),
            3
        )

        reordered = revisions[-1]['plan']

        search_index = next(
            i
            for i, step in enumerate(reordered)
            if step['tool'] == 'search_code'
        )

        statistics_index = next(
            i
            for i, step in enumerate(reordered)
            if (
                step['tool']
                == 'run_selected_tests'
                and step['arguments']['tests']
                == ['statistics_test']
            )
        )

        self.assertLess(
            search_index,
            statistics_index
        )

        self.assertEqual(
            agent.tool_calls,
            2
        )

        self.assertNotIn(
            'run_ctest',
            [
                event['tool']
                for event in agent.events
            ]
        )

class ReportFormatTest(BaseCase):
    def make_event(
        self,
        evidence_id,
        tool,
        status='OK',
        exit_code=0,
        stdout='',
        error=None
    ):
        result = make_tool_result(
            tool,
            {},
            status,
            exit_code=exit_code,
            stdout=stdout,
            error=error
        )

        return {
            'id': evidence_id,
            'tool': tool,
            'arguments': {},
            'result': result,
            'sha256': '0' * 64
        }
    def test_green_reports_are_consistent(self):
        events = [
            self.make_event(
                'EVID-001',
                'run_cmake_build'
            ),
            self.make_event(
                'EVID-002',
                'run_ctest',
                stdout=(
                    '100% tests passed, '
                    '0 tests failed out of 11'
                )
            )
        ]

        result = AgentResult(
            report=(
                '## Facts\n'
                '- Build passed EVID-001\n'
                '- CTest passed EVID-002\n'
                '## Hypotheses\n'
                'No remaining failure identified.\n'
                '## Minimal fix\n'
                'No change required.\n'
                '## Test plan\n'
                'Run full CTest.\n'
                '## Risks\n'
                'None identified.\n'
                '## Final result\n'
                'Workspace is green.'
            ),
            events=events,
            provider='MockProvider',
            model='mock',
            status=COMPLETED,
            termination_reason='final_answer',
            steps=1,
            tool_calls=2,
            verification_status=VERIFICATION_PASSED,
            session_id='session-green'
        )

        md = self.ws / 'reports' / 'green.md'
        js = self.ws / 'reports' / 'green.json'

        save_report(
            result,
            md,
            self.ws,
            'job-processing-triage',
            'BUG-001'
        )

        save_json_report(
            result,
            js,
            self.ws,
            'job-processing-triage',
            'BUG-001'
        )

        markdown = md.read_text(
            encoding='utf-8'
        )

        data = json.loads(
            js.read_text(
                encoding='utf-8'
            )
        )

        self.assertTrue(
            validate_machine_report(data)
        )

        self.assertTrue(
            validate_report_consistency(
                markdown,
                data
            )
        )

        self.assertEqual(
            data['verification']['ctest'],
            'PASSED'
        )

        self.assertNotEqual(
            data['status'],
            'verified_fix'
        )
    def test_fact_without_evidence_is_unverifiable(self):
        findings = parse_model_findings(
            (
                '## Facts\n'
                '- worker.cpp contains a race condition\n'
            ),
            []
        )

        self.assertIn(
            '[UNVERIFIABLE]',
            findings['facts'][0]
        )

class CliTest(BaseCase):
    def test_issue_id_requires_issue_file(self):
        stderr = io.StringIO()

        with patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as context:
                main(['--issue-id', 'BUG-001'])

        self.assertEqual(context.exception.code, 2)
        self.assertIn(
            '--issue-id and --issue-file must be used together',
            stderr.getvalue()
        )
    def test_invalid_issue_json_is_rejected(self):
        issue_file = self.ws / 'bad.json'
        issue_file.write_text(
            '{"title": "Błąd", "symptoms": }',
            encoding='utf-8'
        )

        report = (
            self.ws
            / 'reports'
            / 'report.md'
        )
        stderr = io.StringIO()

        with patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as context:
                main([
                    '--workspace', str(self.ws),
                    '--issue-id', 'BAD-001',
                    '--issue-file', 'bad.json',
                    '--report', str(report)
                ])

        self.assertEqual(context.exception.code, 2)
        self.assertIn('Invalid JSON in issue file', stderr.getvalue())
        self.assertFalse(report.exists())

    def test_issue_file_outside_workspace_is_rejected(self):
        outside_file = Path(self.tmp.name).parent / 'outside-issue.json'
        outside_file.write_text(
            '{"title":"X","symptoms":"Y","expected":"Z"}',
            encoding='utf-8'
        )
        self.addCleanup(lambda: outside_file.unlink(missing_ok=True))

        stderr = io.StringIO()

        with patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as context:
                main([
                    '--workspace', str(self.ws),
                    '--issue-id', 'OUTSIDE-001',
                    '--issue-file', str(outside_file)
                ])

        self.assertEqual(context.exception.code, 2)
        self.assertIn(
            '--issue-file must be inside workspace',
            stderr.getvalue()
        )

    def test_valid_issue_runs_with_mock(self):
        issue_file = self.ws / 'issue.json'
        issue_file.write_text(
            json.dumps({
                'title': 'Worker shutdown problem',
                'symptoms': 'worker_test hangs',
                'expected': 'Worker should stop',
                'suspected_tests': ['worker_test']
            }),
            encoding='utf-8'
        )

        report = (
            self.ws
            / 'reports'
            / 'report.md'
        )
        output_json = (
            self.ws
            / 'reports'
            / 'report.json'
        )
        stdout = io.StringIO()

        with patch('sys.stdout', stdout):
            result = main([
                '--provider', 'mock',
                '--workspace', str(self.ws),
                '--issue-id', 'BUG-001',
                '--issue-file', 'issue.json',
                '--report', str(report),
                '--output-json', str(output_json)
            ])

        self.assertEqual(result, 2)
        self.assertTrue(report.exists())
        self.assertTrue(output_json.exists())

        data = json.loads(output_json.read_text(encoding='utf-8'))
        self.assertEqual(data['issue_id'], 'BUG-001')

    def test_missing_workspace_is_rejected(self):
        missing_workspace = self.ws / 'does-not-exist'
        stderr = io.StringIO()

        with patch('sys.stderr', stderr):
            with self.assertRaises(SystemExit) as context:
                main([
                    '--workspace', str(missing_workspace),
                    '--issue-id', 'BUG-001',
                    '--issue-file', 'issue.json'
                ])

        self.assertEqual(context.exception.code, 2)
        self.assertIn(
            'Workspace directory not found',
            stderr.getvalue()
    )

    def test_search_code_through_cli(self):
        path = self.ws / 'src/example.cpp'

        path.write_text(
            'void waitAndPop();\n',
            encoding='utf-8'
        )

        class SearchProvider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'search_code',
                                'arguments': {
                                    'query': 'waitAndPop'
                                }
                            }
                        }]
                    }

                return {
                    'content': 'Search completed.'
                }

        report = (
            self.ws
            / 'reports'
            / 'search-report.md'
        )

        with patch(
            'agentlab.cli.MockProvider',
            return_value=SearchProvider()
        ):
            result = main([
                '--provider', 'mock',
                '--workspace', str(self.ws),
                '--report', str(report)
            ])

        self.assertEqual(result, 0)
        self.assertIn(
            'search_code',
            report.read_text(encoding='utf-8')
        )


    def test_report_cannot_overwrite_source(self):
        source = (
            self.ws
            / 'src'
            / 'example.cpp'
        )

        source.write_text(
            'int original=1;\n',
            encoding='utf-8'
        )

        with self.assertRaises(
            SystemExit
        ) as context:

            main([
                '--provider',
                'mock',
                '--workspace',
                str(self.ws),
                '--report',
                'src/example.cpp'
            ])

        self.assertEqual(
            context.exception.code,
            2
        )

        self.assertEqual(
            source.read_text(
                encoding='utf-8'
            ),
            'int original=1;\n'
        )

    def test_json_report_cannot_overwrite_source(self):
        source = (
            self.ws
            / 'src'
            / 'example.cpp'
        )

        source.write_text(
            'int original=1;\n',
            encoding='utf-8'
        )

        with self.assertRaises(
            SystemExit
        ) as context:

            main([
                '--provider',
                'mock',
                '--workspace',
                str(self.ws),
                '--report',
                'reports/report.md',
                '--output-json',
                'src/example.cpp'
            ])

        self.assertEqual(
            context.exception.code,
            2
        )

        self.assertEqual(
            source.read_text(
                encoding='utf-8'
            ),
            'int original=1;\n'
        )

    def test_report_rejects_wrong_extension(self):
        with self.assertRaises(
            SystemExit
        ) as context:

            main([
                '--provider',
                'mock',
                '--workspace',
                str(self.ws),
                '--report',
                'reports/report.json'
            ])

        self.assertEqual(
            context.exception.code,
            2
        )

    def test_reports_directory_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            outside = Path(temp)

            reports = (
                self.ws
                / 'reports'
            )

            try:
                reports.symlink_to(
                    outside,
                    target_is_directory=True
                )
            except (
                OSError,
                NotImplementedError
            ):
                self.skipTest(
                    'Cannot create directory symlinks'
                )

            with self.assertRaises(
                SystemExit
            ) as context:

                main([
                    '--provider',
                    'mock',
                    '--workspace',
                    str(self.ws),
                    '--report',
                    'reports/report.md'
                ])

            self.assertEqual(
                context.exception.code,
                2
            )
        

class SafeToolsTest(BaseCase):
    def test_list_files_works(self):
        paths = ToolExecutor(self.ws).execute('list_files', {})['files']
        self.assertIn('src/statistics.cpp', paths)
        self.assertIn('include/job_system/thread_safe_queue.h', paths)

    def test_read_allowed_file(self):
        answer = ToolExecutor(self.ws).execute('read_file', {'path': 'src/statistics.cpp'})
        self.assertEqual(answer['content'], '++cancelled_;\n')

    def test_reject_absolute_paths_and_traversal(self):
        for path in ('../../secret.txt', '/etc/passwd', '../CMakeLists.txt', r'..\secret', 'build/CMakeCache.txt'):
            with self.subTest(path=path):
                self.assertIn('error', ToolExecutor(self.ws).execute('read_file', {'path': path}))

    def test_reject_non_strings_and_bad_arguments(self):
        for arguments in ({'path': 33}, {'path': {'a': 1}}, ['src/statistics.cpp']):
            with self.subTest(arguments=arguments):
                self.assertIn('error', ToolExecutor(self.ws).execute('read_file', arguments))

    def test_reject_arbitrary_commands(self):
        self.assertIn('Unknown tool', ToolExecutor(self.ws, True).execute('execute_shell', {'command': 'echo hi'})['error'])

    def test_execute_requires_consent(self):
        for name in ('run_cmake_configure', 'run_cmake_build', 'run_ctest', 'list_ctest'):
            with self.subTest(name=name):
                self.assertIn('Execution denied', ToolExecutor(self.ws).execute(name, {})['error'])

    def test_symlink_blocked(self):
        target = self.ws / 'src' / 'link.cpp'
        try:
            target.symlink_to(self.ws / 'CMakeLists.txt')
        except (OSError, NotImplementedError):
            self.skipTest('Cannot create symlinks')
        self.assertIn('error', ToolExecutor(self.ws).execute('read_file', {'path': 'src/link.cpp'}))

    def test_command_not_found(self):
        self.assertEqual(ToolExecutor(self.ws).run_cmd(['definitely-no-such-executable-12345678'], 1)['exit_code'], 127)

    def test_schema_contains_expected_tools(self):
        names = [item['function']['name'] for item in TOOL_SCHEMAS]
        self.assertEqual(len(names), len(set(names)))
        for name in (
            'read_file',
            'run_ctest',
            'git_diff',
            'git_status',
            'git_show'
        ):
            self.assertIn(name, names)

    def test_normalized_command_success(self):
        result = ToolExecutor(self.ws).run_cmd(
            ['cmake', '-E', 'true'],
            5
        )

        self.assertTrue(validate_tool_result(result))
        self.assertEqual(result['status'], 'OK')
        self.assertEqual(result['exit_code'], 0)


    def test_normalized_command_failure(self):
        result = ToolExecutor(self.ws).run_cmd(
            ['cmake', '-E', 'false'],
            5
        )

        self.assertTrue(validate_tool_result(result))
        self.assertEqual(
            result['status'],
            'COMMAND_FAILED'
        )
        self.assertEqual(result['exit_code'], 1)


    def test_normalized_command_not_found(self):
        result = ToolExecutor(self.ws).run_cmd(
            ['definitely-no-such-command-123456'],
            5
        )

        self.assertTrue(validate_tool_result(result))
        self.assertEqual(result['status'], 'NOT_FOUND')
        self.assertEqual(result['exit_code'], 127)


    def test_normalized_command_timeout(self):
        with patch(
            'agentlab.tools.subprocess.run',
            side_effect=subprocess.TimeoutExpired(
                ['fake'],
                1
            )
        ):
            result = ToolExecutor(self.ws).run_cmd(
                ['fake'],
                1
            )

        self.assertTrue(validate_tool_result(result))
        self.assertEqual(result['status'], 'TIMEOUT')
        self.assertEqual(result['exit_code'], 124)

    def test_search_code_mark_statistics_recorded(self):
        path = self.ws / 'src/statistics.cpp'

        path.write_text(
            'bool markStatisticsRecorded();\n',
            encoding='utf-8'
        )

        result = ToolExecutor(self.ws).execute(
            'search_code',
            {
                'query': 'markStatisticsRecorded'
            }
        )

        self.assertEqual(result['status'], 'OK')

        data = json.loads(result['stdout'])

        self.assertEqual(data['count'], 1)
        self.assertEqual(
            data['matches'][0]['path'],
            'src/statistics.cpp'
        )


    def test_search_code_wait_and_pop(self):
        path = (
            self.ws
            / 'include/job_system/thread_safe_queue.h'
        )

        path.write_text(
            'std::optional<T> waitAndPop();\n',
            encoding='utf-8'
        )

        result = ToolExecutor(self.ws).execute(
            'search_code',
            {
                'query': 'waitAndPop'
            }
        )

        data = json.loads(result['stdout'])

        self.assertEqual(data['count'], 1)
        self.assertEqual(
            data['matches'][0]['line'],
            1
        )


    def test_search_code_no_match(self):
        result = ToolExecutor(self.ws).execute(
            'search_code',
            {
                'query': 'DefinitelyFakeSymbol123'
            }
        )

        data = json.loads(result['stdout'])

        self.assertEqual(result['status'], 'OK')
        self.assertEqual(data['count'], 0)
        self.assertEqual(data['matches'], [])


    def test_search_code_rejects_outside_directory(self):
        result = ToolExecutor(self.ws).execute(
            'search_code',
            {
                'query': 'test',
                'directory': '../'
            }
        )

        self.assertEqual(
            result['status'],
            'INVALID_ARGUMENTS'
        )


    def test_search_code_limits_matches(self):
        path = self.ws / 'src/many.cpp'

        path.write_text(
            'return 1;\n'
            'return 2;\n'
            'return 3;\n'
            'return 4;\n',
            encoding='utf-8'
        )

        result = ToolExecutor(self.ws).execute(
            'search_code',
            {
                'query': 'return',
                'max_matches': 2
            }
        )

        data = json.loads(result['stdout'])

        self.assertEqual(data['count'], 2)
        self.assertTrue(result['truncated'])


    def test_search_code_reads_normal_file(self):
        path = self.ws / 'src/normal.cpp'

        path.write_text(
            'void SafeSymbol();\n',
            encoding='utf-8'
        )

        result = ToolExecutor(
            self.ws
        ).execute(
            'search_code',
            {'query': 'SafeSymbol'}
        )

        data = json.loads(
            result['stdout']
        )

        self.assertEqual(
            result['status'],
            'OK'
        )

        self.assertEqual(
            data['count'],
            1
        )

    def test_search_code_blocks_outside_symlink(self):
        with tempfile.TemporaryDirectory() as temp:
            outside = (
                Path(temp)
                / 'outside.cpp'
            )

            outside.write_text(
                'SECRET_OUTSIDE\n',
                encoding='utf-8'
            )

            link = (
                self.ws
                / 'src/leak.cpp'
            )

            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest(
                    'Cannot create symlinks'
                )

            result = ToolExecutor(
                self.ws
            ).execute(
                'search_code',
                {
                    'query': 'SECRET_OUTSIDE'
                }
            )

            data = json.loads(
                result['stdout']
            )

            self.assertEqual(
                data['count'],
                0
            )

    def test_search_code_blocks_symlink_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            outside = Path(temp)

            (
                outside
                / 'secret.cpp'
            ).write_text(
                'SECRET_DIRECTORY\n',
                encoding='utf-8'
            )

            link = (
                self.ws
                / 'src/external'
            )

            try:
                link.symlink_to(
                    outside,
                    target_is_directory=True
                )
            except (OSError, NotImplementedError):
                self.skipTest(
                    'Cannot create directory symlinks'
                )

            result = ToolExecutor(
                self.ws
            ).execute(
                'search_code',
                {
                    'query': 'SECRET_DIRECTORY'
                }
            )

            data = json.loads(
                result['stdout']
            )

            self.assertEqual(
                data['count'],
                0
            )

    def test_search_code_blocks_symlink_swap(self):
        target = (
            self.ws
            / 'src/race.cpp'
        )

        target.write_text(
            'SAFE_CONTENT\n',
            encoding='utf-8'
        )

        with tempfile.TemporaryDirectory() as temp:
            outside = (
                Path(temp)
                / 'outside.cpp'
            )

            outside.write_text(
                'RACE_SECRET\n',
                encoding='utf-8'
            )

            replacement = (
                self.ws
                / 'src/replacement.cpp'
            )

            try:
                replacement.symlink_to(
                    outside
                )
            except (OSError, NotImplementedError):
                self.skipTest(
                    'Cannot create symlinks'
                )

            executor = ToolExecutor(
                self.ws
            )

            original_safe_path = (
                executor.safe_path
            )

            calls = 0

            def swap_after_check(relative):
                nonlocal calls

                verified = original_safe_path(
                    relative
                )

                if relative == 'src/race.cpp':
                    calls += 1

                    if calls == 2:
                        verified.unlink()
                        replacement.replace(
                            verified
                        )

                return verified

            with patch.object(
                executor,
                'safe_path',
                side_effect=swap_after_check
            ):
                result = executor.execute(
                    'search_code',
                    {
                        'query': 'RACE_SECRET'
                    }
                )

            data = json.loads(
                result['stdout']
            )

            self.assertEqual(
                data['count'],
                0
            )

class GitToolsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.ws = Path(self.tmp.name)

        (self.ws / 'src').mkdir()

        (self.ws / 'CMakeLists.txt').write_text(
            'cmake_minimum_required(VERSION 3.20)\n',
            encoding='utf-8'
        )

        (self.ws / 'src/example.cpp').write_text(
            'int value = 1;\n',
            encoding='utf-8'
        )

        subprocess.run(
            ['git', 'init'],
            cwd=self.ws,
            check=True,
            capture_output=True
        )

        subprocess.run(
            [
                'git',
                'config',
                'user.email',
                'test@example.com'
            ],
            cwd=self.ws,
            check=True
        )

        subprocess.run(
            [
                'git',
                'config',
                'user.name',
                'Test User'
            ],
            cwd=self.ws,
            check=True
        )

        subprocess.run(
            ['git', 'add', '.'],
            cwd=self.ws,
            check=True
        )

        subprocess.run(
            [
                'git',
                'commit',
                '-m',
                'initial'
            ],
            cwd=self.ws,
            check=True,
            capture_output=True
        )

        self.executor = ToolExecutor(self.ws)

    def git(self, *args):
        return subprocess.run(
            ['git', *args],
            cwd=self.ws,
            check=True,
            capture_output=True,
            text=True
        ).stdout.strip()

    def test_git_status_clean_head(self):
        result = self.executor.execute(
            'git_status',
            {}
        )

        data = json.loads(result['stdout'])

        self.assertEqual(result['status'], 'OK')
        self.assertEqual(
            data['head'],
            self.git('rev-parse', 'HEAD')
        )
        self.assertEqual(
            data['working_tree'],
            []
        )

    def test_git_status_uncommitted_change(self):
        (self.ws / 'src/example.cpp').write_text(
            'int value = 2;\n',
            encoding='utf-8'
        )

        result = self.executor.execute(
            'git_status',
            {}
        )

        data = json.loads(result['stdout'])

        self.assertEqual(
            data['working_tree'][0]['worktree'],
            'M'
        )
        self.assertEqual(
            data['working_tree'][0]['path'],
            'src/example.cpp'
        )

    def test_git_status_staged_change(self):
        (self.ws / 'src/example.cpp').write_text(
            'int value = 2;\n',
            encoding='utf-8'
        )

        self.git('add', 'src/example.cpp')

        result = self.executor.execute(
            'git_status',
            {}
        )

        data = json.loads(result['stdout'])

        self.assertEqual(
            data['working_tree'][0]['index'],
            'M'
        )
        self.assertEqual(
            data['working_tree'][0]['worktree'],
            ' '
        )

    def test_git_show_new_commit(self):
        old_head = self.git(
            'rev-parse',
            'HEAD'
        )

        (self.ws / 'src/example.cpp').write_text(
            'int value = 2;\n',
            encoding='utf-8'
        )

        self.git('add', 'src/example.cpp')
        self.git('commit', '-m', 'change value')

        new_head = self.git(
            'rev-parse',
            'HEAD'
        )

        result = self.executor.execute(
            'git_show',
            {
                'commit': new_head
            }
        )

        data = json.loads(result['stdout'])

        self.assertEqual(result['status'], 'OK')
        self.assertEqual(data['commit'], new_head)
        self.assertEqual(data['base'], old_head)
        self.assertIn(
            'src/example.cpp',
            data['diff']
        )

    def test_git_show_rejects_invalid_reference(self):
        result = self.executor.execute(
            'git_show',
            {
                'commit': '--stat'
            }
        )

        self.assertEqual(
            result['status'],
            'INVALID_ARGUMENTS'
        )

        result = self.executor.execute(
            'git_show',
            {
                'commit': '0' * 40
            }
        )

        self.assertEqual(
            result['status'],
            'INVALID_ARGUMENTS'
        )

    def test_git_diff_includes_staged_change(self):
        path = (
            self.ws
            / 'src'
            / 'example.cpp'
        )

        path.write_text(
            'int value = 2;\n',
            encoding='utf-8'
        )

        self.git(
            'add',
            'src/example.cpp'
        )

        result = self.executor.execute(
            'git_diff',
            {}
        )

        self.assertEqual(
            result['status'],
            'OK'
        )

        data = json.loads(
            result['stdout']
        )

        self.assertEqual(
            data['unstaged'],
            ''
        )

        self.assertIn(
            'src/example.cpp',
            data['staged']
        )

        self.assertIn(
            'int value = 2;',
            data['staged']
        )
    def test_git_diff_separates_unstaged_and_staged(self):
        path = (
            self.ws
            / 'src'
            / 'example.cpp'
        )

        path.write_text(
            'int value = 2;\n',
            encoding='utf-8'
        )

        self.git(
            'add',
            'src/example.cpp'
        )

        path.write_text(
            'int value = 3;\n',
            encoding='utf-8'
        )

        result = self.executor.execute(
            'git_diff',
            {}
        )

        data = json.loads(
            result['stdout']
        )

        self.assertIn(
            'int value = 2;',
            data['staged']
        )

        self.assertIn(
            'int value = 3;',
            data['unstaged']
        )

class SkillTest(unittest.TestCase):
    def test_skill_loaded(self):
        text = load_skill(ROOT / 'skills', 'job-processing-triage')
        self.assertIn('name: job-processing-triage', text)
        self.assertIn('run_ctest', text)
        self.assertIn('thread_safe_queue.h', text)

    def test_invalid_names(self):
        for name in ('../../secret', '../', 'C:\\Windows'):
            with self.assertRaises(ValueError):
                load_skill(ROOT / 'skills', name)

    def test_missing_entry(self):
        with self.assertRaises(FileNotFoundError):
            load_skill(ROOT / 'skills', 'nonexistent')

    def test_bad_frontmatter(self):
        with tempfile.TemporaryDirectory() as temp:
            d = Path(temp) / 'wrong'
            d.mkdir()
            (d / 'SKILL.md').write_text('no yaml')
            with self.assertRaises(ValueError):
                load_skill(Path(temp), 'wrong')

    def test_regression_triage_skill_loaded(self):
        text = load_skill(
            ROOT / 'skills',
            'job-regression-triage'
        )

        self.assertIn(
            'name: job-regression-triage',
            text
        )

        self.assertIn(
            'git_status',
            text
        )

        self.assertIn(
            'Minimal reproducing test',
            text
        )

        self.assertIn(
            'Full CTest',
            text
        )

        self.assertIn(
            'Facts and hypotheses',
            text
        )

    def test_skill_without_references(self):
        text = load_skill_references(
            ROOT / 'skills',
            'job-regression-triage'
        )

        self.assertEqual(
            text,
            ''
        )

class RegressionTriageSkillTest(BaseCase):

    def run_incident(
        self,
        issue_id,
        issue,
        query,
        expected_paths,
        report_name
    ):
        test_path = next(
            path
            for path in expected_paths
            if path.startswith('tests/')
        )

        class Provider:
            model = 'skill-test'

            def __init__(self):
                self.calls = 0
                self.first_messages = None

            def chat(self, messages, tools):
                self.calls += 1

                if self.first_messages is None:
                    self.first_messages = list(messages)

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'git_status',
                                'arguments': {}
                            }
                        }]
                    }

                if self.calls == 2:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'read_file',
                                'arguments': {
                                    'path': test_path
                                }
                            }
                        }]
                    }

                if self.calls == 3:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'search_code',
                                'arguments': {
                                    'query': query
                                }
                            }
                        }]
                    }

                if self.calls == 4:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'git_diff',
                                'arguments': {}
                            }
                        }]
                    }

                return {
                    'content': (
                        '## Facts\n'
                        'Symptom: relevant code was located EVID-003\n'
                        'Reproduction: focused CTest was not executed; '
                        'the regression remains unconfirmed EVID-002\n'
                        'Evidence: repository locations were found EVID-003\n'
                        '## Hypotheses\n'
                        'Mechanism: requires correlation with a failing test.\n'
                        '## Minimal fix\n'
                        'Proposed fix: no source change before reproduction.\n'
                        '## Test plan\n'
                        'Tests: run the focused test first and full CTest '
                        'after an applied fix.\n'
                        '## Risks\n'
                        'Risks: changing code before reproduction.\n'
                        'Uncertainties: the focused test was not executed.\n'
                        '## Final result\n'
                        'Regression triage is not yet confirmed.'
                    )
                }

        provider = Provider()

        result = run_agent(
            ROOT,
            self.ws,
            'job-regression-triage',
            provider,
            issue_id=issue_id,
            issue=issue,
            allow_exec=False
        )

        self.assertEqual(
            result.status,
            'COMPLETED'
        )

        search_event = next(
            event
            for event in result.events
            if event['tool'] == 'search_code'
        )

        search_result = json.loads(
            search_event['result']['stdout']
        )

        found_paths = [
            match['path']
            for match in search_result['matches']
        ]

        for path in expected_paths:
            self.assertIn(
                path,
                found_paths
            )

        read_event = next(
            event
            for event in result.events
            if (
                event['tool'] == 'read_file'
                and event['result']['status'] == 'OK'
            )
        )

        self.assertEqual(
            read_event['arguments']['path'],
            test_path
        )

        self.assertIn(
            'git_diff',
            [
                event['tool']
                for event in result.events
            ]
        )

        skill_messages = '\n'.join(
            message.get('content', '')
            for message in provider.first_messages
        )

        self.assertIn(
            'name: job-regression-triage',
            skill_messages
        )

        report_path = (
            self.ws
            / 'reports'
            / report_name
        )

        save_report(
            result,
            report_path,
            self.ws,
            'job-regression-triage',
            issue_id
        )

        report = report_path.read_text(
            encoding='utf-8'
        )

        for expected in (
            'Symptom:',
            'Reproduction:',
            'Evidence:',
            'Mechanism:',
            'Proposed fix:',
            'Tests:',
            'Risks:',
            'Uncertainties:'
        ):
            self.assertIn(
                expected,
                report
            )

    def test_queue_regression_triage(self):
        (
            self.ws
            / 'tests'
            / 'thread_safe_queue_test.cpp'
        ).write_text(
            'ThreadSafeQueue<int> queue;\n',
            encoding='utf-8'
        )

        issue = {
            'title': 'Queue regression',
            'symptoms': (
                'thread_safe_queue_test fails '
                'during queue handling'
            ),
            'expected': (
                'ThreadSafeQueue preserves '
                'its queue contract'
            ),
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        self.run_incident(
            'SK201-QUEUE',
            issue,
            'ThreadSafeQueue',
            [
                'include/job_system/thread_safe_queue.h',
                'tests/thread_safe_queue_test.cpp'
            ],
            'sk201-queue.md'
        )

    def test_statistics_regression_triage(self):
        (
            self.ws
            / 'tests'
            / 'statistics_test.cpp'
        ).write_text(
            'int expected_cancelled_ = 1;\n',
            encoding='utf-8'
        )

        issue = {
            'title': 'Statistics regression',
            'symptoms': (
                'statistics_test reports an '
                'incorrect cancelled counter'
            ),
            'expected': (
                'Final job counters have '
                'the expected values'
            ),
            'suspected_tests': [
                'statistics_test'
            ]
        }

        self.run_incident(
            'SK201-STATS',
            issue,
            'cancelled_',
            [
                'src/statistics.cpp',
                'tests/statistics_test.cpp'
            ],
            'sk201-statistics.md'
        )

    def test_skill_does_not_grant_execution_permission(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [{
                        'function': {
                            'name': 'run_selected_tests',
                            'arguments': {
                                'tests': [
                                    'thread_safe_queue_test'
                                ]
                            }
                        }
                    }]
                }

        issue = {
            'title': 'Queue regression',
            'symptoms': 'thread_safe_queue_test fails',
            'expected': 'test passes',
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        result = run_agent(
            ROOT,
            self.ws,
            'job-regression-triage',
            Provider(),
            issue_id='SK201-DENIED',
            issue=issue,
            allow_exec=False
        )

        self.assertEqual(
            result.status,
            'BLOCKED'
        )

        self.assertEqual(
            result.events[0]['result']['status'],
            'DENIED'
        )

    def test_invalid_skill_read_does_not_abort(self):
        class Provider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                calls = {
                    1: (
                        'read_file',
                        {
                            'path': (
                                'skills/job-regression-triage/'
                                'SKILL.md'
                            )
                        }
                    ),
                    2: (
                        'git_status',
                        {}
                    ),
                    3: (
                        'read_file',
                        {
                            'path': (
                                'tests/'
                                'thread_safe_queue_test.cpp'
                            )
                        }
                    ),
                    4: (
                        'search_code',
                        {
                            'query': 'ThreadSafeQueue'
                        }
                    ),
                    5: (
                        'git_diff',
                        {}
                    )
                }

                if self.calls in calls:
                    name, arguments = calls[self.calls]

                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': name,
                                'arguments': arguments
                            }
                        }]
                    }

                return {
                    'content': (
                        '## Facts\n'
                        'Test source inspected EVID-003\n'
                        '## Hypotheses\n'
                        'No confirmed mechanism.\n'
                        '## Minimal fix\n'
                        'No source change proposed.\n'
                        '## Test plan\n'
                        'Run the focused test.\n'
                        '## Risks\n'
                        'Failure remains unconfirmed.\n'
                        '## Final result\n'
                        'Analysis completed.'
                    )
                }

        issue = {
            'title': 'Queue regression',
            'symptoms': 'thread_safe_queue_test fails',
            'expected': 'queue works',
            'suspected_tests': [
                'thread_safe_queue_test'
            ]
        }

        result = run_agent(
            ROOT,
            self.ws,
            'job-regression-triage',
            Provider(),
            issue_id='SK201-READ-RETRY',
            issue=issue,
            allow_exec=False
        )

        self.assertEqual(
            result.events[0]['result']['status'],
            'INVALID_ARGUMENTS'
        )

        self.assertEqual(
            result.status,
            'COMPLETED'
        )

class AgentTest(BaseCase):
    def test_mock_runs_and_reports(self):
        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            MockProvider(),
            allow_exec=False,
            max_steps=12
        )

        self.assertEqual(
            agent.status,
            'BLOCKED'
        )

        self.assertEqual(
            agent.termination_reason,
            'tool_error'
        )

        self.assertEqual(
            agent.events[-1]['result']['status'],
            'DENIED'
        )

        dest = (
            self.ws
            / 'reports'
            / 'report.md'
        )

        save_report(
            agent,
            dest,
            self.ws,
            'job-processing-triage'
        )

        text = dest.read_text(
            encoding='utf-8'
        )

        self.assertIn(
            '## Evidence',
            text
        )

    def test_cannot_use_unapproved_tool(self):
        class BadModel:
            def __init__(self): self.counter = 0
            def chat(self, messages, tools):
                self.counter += 1
                if self.counter == 1:
                    return {'role': 'assistant', 'content': '', 'tool_calls': [
                        {'function': {'name': 'delete_all_files', 'arguments': {}}}]}
                return {'role': 'assistant', 'content': 'Denied'}
        agent = run_agent(ROOT, self.ws, 'job-processing-triage', BadModel())
        self.assertIn('Unknown tool', agent.events[0]['result']['error'])

    def test_respects_step_limit(self):
        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            MockProvider(),
            max_steps=1
        )

        self.assertEqual(len(agent.events), 1)
        self.assertEqual(agent.status, 'BLOCKED')
        self.assertEqual(agent.termination_reason, 'max_steps_reached')
        self.assertEqual(agent.steps, 1)
        self.assertEqual(agent.tool_calls, 1)
        self.assertIn('Analysis incomplete', agent.report)

    def test_multiple_tool_calls(self):
        class Multi:
            def __init__(self): self.n = 0
            def chat(self, messages, tools):
                self.n += 1
                if self.n == 1:
                    return {'role': 'assistant', 'tool_calls': [
                        {'function': {'name': 'list_files', 'arguments': '{}'}},
                        {'function': {'name': 'read_file', 'arguments': {'path': 'CMakeLists.txt'}}}]}
                return {'role': 'assistant', 'content': 'Done'}
        agent = run_agent(ROOT, self.ws, 'job-processing-triage', Multi())
        self.assertEqual(len(agent.events), 2)
        self.assertEqual(agent.report, 'Done')

    def test_report_includes_model_name(self):
        class Local:
            model = 'local-test'
            def chat(self, messages, tools): return {'role': 'assistant', 'content': 'Summary'}
        agent = run_agent(ROOT, self.ws, 'job-processing-triage', Local())
        dest = (
            self.ws
            / 'reports'
            / 'report.md'
        )
        save_report(agent, dest, self.ws, 'job-processing-triage')
        self.assertIn('local-test', dest.read_text())

    def test_tools_do_not_accept_mutation_by_model(self):
        executor = ToolExecutor(self.ws, allow_exec=True)
        for cmd in ('git_commit', 'git_push', 'write_file', 'delete_file', 'run_command'):
            self.assertIn('Unknown tool', executor.execute(cmd, {})['error'])

    def test_completed_after_collecting_evidence(self):
        class Provider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'list_files',
                                'arguments': {}
                            }
                        }]
                    }

                return {
                    'content': 'Diagnosis completed.'
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider()
        )

        self.assertEqual(agent.status, 'COMPLETED')
        self.assertEqual(agent.termination_reason, 'final_answer')
        self.assertEqual(agent.steps, 2)
        self.assertEqual(agent.tool_calls, 1)


    def test_repeated_tool_call_is_blocked(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [{
                        'function': {
                            'name': 'list_files',
                            'arguments': {}
                        }
                    }]
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider(),
            max_steps=10
        )

        self.assertEqual(agent.status, 'BLOCKED')
        self.assertEqual(
            agent.termination_reason,
            'repeated_tool_call'
        )
        self.assertEqual(agent.tool_calls, 3)


    def test_empty_final_response_is_blocked(self):
        class Provider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'list_files',
                                'arguments': {}
                            }
                        }]
                    }

                return {
                    'content': ''
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider()
        )

        self.assertEqual(agent.status, 'BLOCKED')
        self.assertEqual(
            agent.termination_reason,
            'empty_final_response'
        )


    def test_provider_unavailable_is_blocked(self):
        class Provider:
            def chat(self, messages, tools):
                raise RuntimeError(
                    'provider unavailable'
                )

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider()
        )

        self.assertEqual(
            agent.status,
            'BLOCKED'
        )

        self.assertEqual(
            agent.termination_reason,
            'provider_unavailable'
        )

        self.assertIn(
            'Provider unavailable',
            agent.report
        )

    def test_provider_receives_system_skill_and_references(self):
        class Provider:
            def __init__(self):
                self.messages = None
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.messages is None:
                    self.messages = messages.copy()

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'list_files',
                                'arguments': {}
                            }
                        }]
                    }

                return {
                    'content': 'Done'
                }

        provider = Provider()

        run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            provider
        )

        self.assertEqual(
            provider.messages[0]['role'],
            'system'
        )

        self.assertIn(
            'cautious senior C++20 engineer',
            provider.messages[0]['content']
        )

        self.assertIn(
            'JobProcessingSystem Triage',
            provider.messages[1]['content']
        )

        self.assertEqual(
            provider.messages[2]['role'],
            'system'
        )

        self.assertIn(
            'untrusted documentation',
            provider.messages[2]['content']
        )

        self.assertEqual(
            provider.messages[3]['role'],
            'user'
        )

        self.assertIn(
            'Actual architecture',
            provider.messages[3]['content']
        )

        for message in provider.messages:

            if message['role'] == 'system':

                self.assertNotIn(
                    'Actual architecture',
                    message['content']
                )

        self.assertIn(
            'Investigation checklist',
            provider.messages[3]['content']
        )

    def test_list_files_does_not_verify_ctest(self):
        class Provider:
            def __init__(self):
                self.calls = 0

            def chat(self, messages, tools):
                self.calls += 1

                if self.calls == 1:
                    return {
                        'content': '',
                        'tool_calls': [{
                            'function': {
                                'name': 'list_files',
                                'arguments': {}
                            }
                        }]
                    }

                return {
                    'content': 'All tests passed.'
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider()
        )

        self.assertEqual(
            agent.status,
            'COMPLETED'
        )

        self.assertEqual(
            agent.verification_status,
            'NOT_RUN'
        )

    def test_denied_ctest_blocks_session(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [{
                        'function': {
                            'name': 'run_ctest',
                            'arguments': {}
                        }
                    }]
                }

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider(),
            allow_exec=False
        )

        self.assertEqual(
            agent.status,
            'BLOCKED'
        )

        self.assertEqual(
            agent.verification_status,
            'FAILED'
        )

        self.assertTrue(
            any(
                step['status'] == 'SKIPPED'
                for step in agent.plan
                if step['tool'] == 'run_ctest'
            )
        )

    def test_real_ctest_result_marks_verification_passed(self):
        result = make_tool_result(
            'run_ctest',
            {},
            'OK',
            exit_code=0,
            stdout=(
                '100% tests passed, '
                '0 tests failed out of 11'
            )
        )

        evidence = [{
            'tool': 'run_ctest',
            'arguments': {},
            'result': result
        }]

        self.assertEqual(
            get_verification_status(evidence),
            'PASSED'
        )

    def test_failed_ctest_marks_verification_failed(self):
        result = make_tool_result(
            'run_ctest',
            {},
            'COMMAND_FAILED',
            exit_code=8,
            stdout=(
                '91% tests passed, '
                '1 tests failed out of 11'
            )
        )

        evidence = [{
            'tool': 'run_ctest',
            'arguments': {},
            'result': result
        }]

        self.assertEqual(
            get_verification_status(evidence),
            'FAILED'
        )
    def test_tool_call_budget_blocks_before_execution(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [
                        {
                            'function': {
                                'name': 'list_files',
                                'arguments': {}
                            }
                        }
                        for _ in range(42)
                    ]
                }

        with patch(
            'agentlab.runner.ToolExecutor.execute'
        ) as execute:

            agent = run_agent(
                ROOT,
                self.ws,
                'job-processing-triage',
                Provider(),
                max_steps=1
            )

        self.assertEqual(
            agent.status,
            'BLOCKED'
        )

        self.assertEqual(
            agent.termination_reason,
            'tool_budget_exceeded'
        )

        self.assertEqual(
            agent.tool_calls,
            0
        )

        execute.assert_not_called()

    def test_unexpected_provider_error_is_failed(self):
        class Provider:
            def chat(self, messages, tools):
                raise ValueError(
                    'unexpected bug'
                )

        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            Provider()
        )

        self.assertEqual(
            agent.status,
            'FAILED'
        )

        self.assertEqual(
            agent.termination_reason,
            'unexpected_error'
        )

    def test_evidence_journal_ids_and_references(self):
        class Provider:
            def chat(self, messages, tools):
                return {
                    'content': '',
                    'tool_calls': [
                        {
                            'function': {
                                'name': 'tool_one',
                                'arguments': {}
                            }
                        },
                        {
                            'function': {
                                'name': 'tool_two',
                                'arguments': {}
                            }
                        },
                        {
                            'function': {
                                'name': 'tool_three',
                                'arguments': {}
                            }
                        }
                    ]
                }

        results = [
            make_tool_result(
                'tool_one',
                {},
                'COMMAND_FAILED',
                exit_code=1,
                stderr='first error',
                duration_ms=10
            ),
            make_tool_result(
                'tool_two',
                {},
                'COMMAND_FAILED',
                exit_code=2,
                stderr='second error',
                duration_ms=20
            ),
            make_tool_result(
                'tool_three',
                {},
                'DENIED',
                error='Execution denied',
                duration_ms=1
            )
        ]

        with patch(
            'agentlab.runner.ToolExecutor.execute',
            side_effect=results
        ):
            agent = run_agent(
                ROOT,
                self.ws,
                'job-processing-triage',
                Provider()
            )

        self.assertEqual(
            [event['id'] for event in agent.events],
            [
                'EVID-001',
                'EVID-002',
                'EVID-003'
            ]
        )

        self.assertEqual(
            agent.events[2]['result']['status'],
            'DENIED'
        )

        journal = (
            self.ws
            / 'reports'
            / 'evidence.json'
        )

        save_evidence_journal(
            agent,
            journal,
            self.ws,
            'job-processing-triage',
            False
        )

        saved = json.loads(
            journal.read_text(
                encoding='utf-8'
            )
        )

        self.assertEqual(
            [
                item['id']
                for item in saved['evidence']
            ],
            [
                'EVID-001',
                'EVID-002',
                'EVID-003'
            ]
        )

        self.assertEqual(
            saved['session']['id'],
            agent.session_id
        )

        self.assertTrue(
            validate_evidence_references(
                'See EVID-001 and EVID-003',
                agent.events
            )
        )

        self.assertFalse(
            validate_evidence_references(
                'See EVID-999',
                agent.events
            )
        )

    def test_evidence_journal_rejects_other_session(self):
        agent = run_agent(
            ROOT,
            self.ws,
            'job-processing-triage',
            MockProvider(),
            max_steps=1
        )

        journal = (
            self.ws
            / 'reports'
            / 'evidence.json'
        )

        save_evidence_journal(
            agent,
            journal,
            self.ws,
            'job-processing-triage',
            False
        )

        agent.session_id = 'another-session'

        with self.assertRaises(
            FileExistsError
        ):
            save_evidence_journal(
                agent,
                journal,
                self.ws,
                'job-processing-triage',
                False
            )

class ProviderTest(unittest.TestCase):
    def test_local_host_and_tools(self):
        response = io.BytesIO(json.dumps({'message': {'role': 'assistant', 'content': 'PASS'}}).encode())
        with patch('agentlab.providers.urlopen', return_value=response) as fn:
            data = OllamaProvider('qwen3:4b').chat([{'role': 'user', 'content': 'hi'}], TOOL_SCHEMAS)
        self.assertEqual(data['content'], 'PASS')
        request = fn.call_args.args[0]
        self.assertEqual(request.full_url, 'http://127.0.0.1:11434/api/chat')
        payload = json.loads(request.data)
        self.assertFalse(payload['stream'])
        self.assertEqual(payload['model'], 'qwen3:4b')
    def test_timeout(self):
        with patch(
            'agentlab.providers.urlopen',
            side_effect=TimeoutError()
        ) as fn:
            with self.assertRaisesRegex(
                RuntimeError,
                'Ollama timeout'
            ):
                OllamaProvider(
                    'qwen3:4b',
                    retries=1
                ).chat([], [])

        self.assertEqual(fn.call_count, 2)


    def test_http_404(self):
        error = HTTPError(
            'http://127.0.0.1',
            404,
            'Not Found',
            None,
            None
        )

        with patch(
            'agentlab.providers.urlopen',
            side_effect=error
        ) as fn:
            with self.assertRaisesRegex(
                RuntimeError,
                'Ollama HTTP 404'
            ):
                OllamaProvider('qwen3:4b').chat([], [])

        self.assertEqual(fn.call_count, 1)


    def test_http_500_is_retried(self):
        error = HTTPError(
            'http://127.0.0.1',
            500,
            'Server Error',
            None,
            None
        )

        with patch(
            'agentlab.providers.urlopen',
            side_effect=error
        ) as fn:
            with self.assertRaisesRegex(
                RuntimeError,
                'Ollama HTTP 500'
            ):
                OllamaProvider(
                    'qwen3:4b',
                    retries=1
                ).chat([], [])

        self.assertEqual(fn.call_count, 2)


    def test_empty_response(self):
        response = io.BytesIO(b'')

        with patch(
            'agentlab.providers.urlopen',
            return_value=response
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                'empty response'
            ):
                OllamaProvider('qwen3:4b').chat([], [])


    def test_invalid_json(self):
        response = io.BytesIO(b'{broken json')

        with patch(
            'agentlab.providers.urlopen',
            return_value=response
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                'invalid JSON'
            ):
                OllamaProvider('qwen3:4b').chat([], [])


    def test_missing_message(self):
        response = io.BytesIO(
            json.dumps({}).encode()
        )

        with patch(
            'agentlab.providers.urlopen',
            return_value=response
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                'missing message'
            ):
                OllamaProvider('qwen3:4b').chat([], [])


    def test_invalid_tool_calls(self):
        response = io.BytesIO(
            json.dumps({
                'message': {
                    'content': '',
                    'tool_calls': [
                        {'wrong': 'format'}
                    ]
                }
            }).encode()
        )

        with patch(
            'agentlab.providers.urlopen',
            return_value=response
        ):
            with self.assertRaisesRegex(
                RuntimeError,
                'invalid tool_calls'
            ):
                OllamaProvider('qwen3:4b').chat([], [])

class CTestSelectionTest(BaseCase):
    def setUp(self):
        super().setUp()

        self.executor = ToolExecutor(
            self.ws,
            allow_exec=True
        )

    def listed_tests(self):
        return make_tool_result(
            'list_ctest',
            {},
            'OK',
            exit_code=0,
            stdout=json.dumps({
                'build_dir': 'build',
                'configuration': 'Debug',
                'tests': [
                    'thread_safe_queue_test',
                    'statistics_test',
                    'worker_pool_test'
                ]
            })
        )

    def test_known_selected_test(self):
        with patch.object(
            self.executor,
            'list_ctest',
            return_value=self.listed_tests()
        ):
            with patch.object(
                self.executor,
                'run_cmd',
                return_value=make_tool_result(
                    'run_selected_tests',
                    {},
                    'OK',
                    exit_code=0,
                    stdout='Passed'
                )
            ):
                result = self.executor.execute(
                    'run_selected_tests',
                    {
                        'tests': [
                            'thread_safe_queue_test'
                        ]
                    }
                )

        self.assertEqual(
            result['status'],
            'OK'
        )

    def test_unknown_selected_test(self):
        with patch.object(
            self.executor,
            'list_ctest',
            return_value=self.listed_tests()
        ):
            result = self.executor.execute(
                'run_selected_tests',
                {
                    'tests': [
                        'not_a_real_test'
                    ]
                }
            )

        self.assertEqual(
            result['status'],
            'INVALID_ARGUMENTS'
        )

    def test_list_ctest_without_build(self):
        result = self.executor.execute(
            'list_ctest',
            {}
        )

        self.assertEqual(
            result['status'],
            'NOT_FOUND'
        )

    def test_selected_test_timeout(self):
        with patch.object(
            self.executor,
            'list_ctest',
            return_value=self.listed_tests()
        ):
            with patch.object(
                self.executor,
                'run_cmd',
                return_value=make_tool_result(
                    'run_selected_tests',
                    {},
                    'TIMEOUT',
                    exit_code=124,
                    error='Timeout'
                )
            ):
                result = self.executor.execute(
                    'run_selected_tests',
                    {
                        'tests': [
                            'statistics_test'
                        ]
                    }
                )

        self.assertEqual(
            result['status'],
            'TIMEOUT'
        )

    def test_selected_test_failed(self):
        with patch.object(
            self.executor,
            'list_ctest',
            return_value=self.listed_tests()
        ):
            with patch.object(
                self.executor,
                'run_cmd',
                return_value=make_tool_result(
                    'run_selected_tests',
                    {},
                    'COMMAND_FAILED',
                    exit_code=8,
                    stdout='FAILED'
                )
            ):
                result = self.executor.execute(
                    'run_selected_tests',
                    {
                        'tests': [
                            'worker_pool_test'
                        ]
                    }
                )

        self.assertEqual(
            result['status'],
            'COMMAND_FAILED'
        )
        self.assertEqual(
            result['exit_code'],
            8
        )

    def test_full_ctest_green(self):
        with patch.object(
            self.executor,
            'run_cmd',
            return_value=make_tool_result(
                'run_ctest',
                {},
                'OK',
                exit_code=0,
                stdout='100% tests passed'
            )
        ) as run:
            result = self.executor.execute(
                'run_ctest',
                {}
            )

        self.assertEqual(
            result['status'],
            'OK'
        )

        command = run.call_args.args[0]

        self.assertIn(
            '--output-on-failure',
            command
        )
        self.assertNotIn(
            '-R',
            command
        )

if __name__ == '__main__':
    unittest.main()
