import unittest

from scripts.evaluate_skill_quality import (
    evaluate_text,
    evaluate_trace,
    model_final,
    HEADINGS
)


class SkillQualityTest(unittest.TestCase):

    def test_complete_report(self):

        text = '\n\n'.join(
            f'## {heading}\nClaim EVID-001'
            for heading in HEADINGS
        )

        result = evaluate_text(
            text,
            [{'id': 'EVID-001'}]
        )

        self.assertEqual(
            result['required_sections'], 6
        )

        self.assertEqual(
            result['missing_sections'], []
        )

        self.assertEqual(
            result['facts_without_reference_count'], 0
        )

    def test_missing_reference(self):

        result = evaluate_text(
            '## Facts\n- Tests passed.',
            []
        )

        self.assertEqual(
            result['facts_without_reference_count'], 1
        )

    def test_unknown_reference(self):

        result = evaluate_text(
            '## Facts\n- Tests passed EVID-999.',
            [{'id': 'EVID-001'}]
        )

        self.assertEqual(
            result['unknown_evidence_ids'],
            ['EVID-999']
        )

        self.assertEqual(
            result['facts_without_reference_count'], 1
        )

    def test_missing_sections(self):

        result = evaluate_text(
            '## Facts\nExample',
            []
        )

        self.assertEqual(
            len(result['missing_sections']), 5
        )

    def test_empty_section(self):

        result = evaluate_text(
            '## Facts\n\n## Risks\nExample',
            []
        )

        self.assertEqual(
            result['empty_sections'],
            ['Facts']
        )

    def test_unknown_and_unavailable_tools(self):

        calls = [
            {'function': {'name': 'fake_tool'}},
            {'function': {'name': 'git_diff'}},
            {'function': {'name': 'git_status'}}
        ]

        trace = [{
            'available_tools': ['git_status'],
            'response': {
                'tool_calls': calls
            },
            'blocked_tool_calls': calls[:2]
        }]

        result = evaluate_trace(
            trace,
            {'git_status', 'git_diff'}
        )

        self.assertEqual(
            result['unknown_tool_count'], 1
        )

        self.assertEqual(
            result['unavailable_tool_count'], 2
        )

        self.assertEqual(
            result['blocked_tool_count'], 2
        )

    def test_missing_final_response(self):

        self.assertIsNone(
            model_final({}, [])
        )

        self.assertIsNone(
            evaluate_text(None, [])
        )

    def test_rejected_final_is_evaluated(self):

        report = {
            'rejected_final': 'Incorrect report'
        }

        self.assertEqual(
            model_final(report, []),
            'Incorrect report'
        )


if __name__ == '__main__':

    unittest.main()