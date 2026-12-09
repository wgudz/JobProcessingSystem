import hashlib
import json
import tempfile
import unittest

from pathlib import Path
from unittest.mock import patch

from agentlab.skill_loader import (
    load_skill_bundle,
    load_skill,
    load_skill_references,
    MAX_REFERENCE_FILES,
    MAX_REFERENCE_BYTES,
    MAX_MANIFEST_BYTES
)

from agentlab.runner import (
    run_agent,
    save_report,
    save_json_report,
    save_evidence_journal
)


class SkillReferencesTest(unittest.TestCase):

    def setUp(self):

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

        self.root = Path(self.tmp.name)
        self.skills = self.root / 'skills'
        self.skill = self.skills / 'example-skill'
        self.references = self.skill / 'references'

        self.references.mkdir(parents=True)

        self.instructions = (
            '---\n'
            'name: example-skill\n'
            'description: Test Skill\n'
            '---\n'
            'Test instructions.\n'
        )

        (self.skill / 'SKILL.md').write_text(
            self.instructions,
            encoding='utf-8'
        )

    def manifest(self, references):

        data = {
            'version': '1.0',
            'references': references
        }

        (self.skill / 'references.json').write_text(
            json.dumps(data),
            encoding='utf-8'
        )

    def write_reference(self, name, content):

        path = self.references / name

        path.write_bytes(
            content.encode('utf-8')
        )

        return path

    def load(self):

        return load_skill_bundle(
            self.skills,
            'example-skill'
        )

    def make_symlink(
        self,
        link,
        target,
        directory=False
    ):

        try:
            link.symlink_to(
                target,
                target_is_directory=directory
            )

        except (OSError, NotImplementedError) as exc:
            self.skipTest(
                f'Symlinks unavailable: {exc}'
            )

    def test_valid_reference(self):

        content = 'Example documentation.'

        self.write_reference(
            'architecture.md',
            content
        )

        self.manifest([
            'references/architecture.md'
        ])

        bundle = self.load()

        self.assertEqual(
            bundle.name,
            'example-skill'
        )

        self.assertEqual(bundle.version, '1.0')

        self.assertEqual(
            bundle.instructions,
            self.instructions
        )

        self.assertEqual(len(bundle.references), 1)

        document = bundle.references[0]

        self.assertEqual(
            document.content,
            content
        )

        self.assertEqual(
            document.sha256,
            hashlib.sha256(
                content.encode('utf-8')
            ).hexdigest()
        )

        self.assertNotIn(
            content,
            bundle.instructions
        )

    def test_no_manifest(self):

        self.write_reference(
            'unused.md',
            'Not declared.'
        )

        bundle = self.load()

        self.assertEqual(
            bundle.version,
            'unversioned'
        )

        self.assertEqual(bundle.references, ())
        self.assertEqual(bundle.skipped, ())

    def test_undeclared_file_is_not_loaded(self):

        self.write_reference('allowed.md', 'Allowed.')
        self.write_reference('hidden.md', 'Not allowed.')

        self.manifest([
            'references/allowed.md'
        ])

        bundle = self.load()

        self.assertEqual(
            [doc.path for doc in bundle.references],
            ['references/allowed.md']
        )

    def test_missing_reference(self):

        self.manifest([
            'references/missing.md'
        ])

        with self.assertRaises(FileNotFoundError):
            self.load()

    def test_invalid_reference_paths(self):

        invalid_paths = [
            '../../secret.md',
            'references/../secret.md',
            'references/../../secret.md',
            '/etc/secret.md',
            r'C:\Users\secret.md',
            'C:/Users/secret.md',
            r'C:secret.md',
            r'\\server\share\secret.md',
            r'references\secret.md',
            'references/sub/secret.md',
            'references/file.txt',
            'references/file.md:stream',
            'references/NUL.md',
            'references/CON.md',
            'references/*.md',
            'references/file.md\x00',
            'SKILL.md'
        ]

        for path in invalid_paths:

            with self.subTest(path=path):

                self.manifest([path])

                with self.assertRaises(ValueError):
                    self.load()

    def test_invalid_path_rejected_before_file_read(self):

        secret = self.root / 'secret.md'

        secret.write_text(
            'PRIVATE CONTENT',
            encoding='utf-8'
        )

        self.write_reference(
            'valid.md',
            'Valid document.'
        )

        self.manifest([
            'references/valid.md',
            str(secret.resolve())
        ])

        original_open = Path.open
        opened = []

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

            with self.assertRaises(ValueError):
                self.load()

        self.assertNotIn(secret.resolve(), opened)

        self.assertNotIn(
            (self.references / 'valid.md').resolve(),
            opened
        )

    def test_external_reference_symlink(self):

        outside = self.root / 'secret.md'

        outside.write_text(
            'PRIVATE CONTENT',
            encoding='utf-8'
        )

        self.make_symlink(
            self.references / 'linked.md',
            outside
        )

        self.manifest([
            'references/linked.md'
        ])

        with self.assertRaises(ValueError):
            self.load()

    def test_external_directory_symlink(self):

        self.references.rmdir()

        outside = self.root / 'outside'
        outside.mkdir()

        (outside / 'secret.md').write_text(
            'PRIVATE CONTENT',
            encoding='utf-8'
        )

        self.make_symlink(
            self.references,
            outside,
            directory=True
        )

        self.manifest([
            'references/secret.md'
        ])

        with self.assertRaises(ValueError):
            self.load()

    def test_cross_skill_symlink(self):

        other_skill = (
            self.skills / 'other-skill' / 'references'
        )

        other_skill.mkdir(parents=True)

        outside = other_skill / 'other.md'

        outside.write_text(
            'Other Skill.',
            encoding='utf-8'
        )

        self.make_symlink(
            self.references / 'linked.md',
            outside
        )

        self.manifest([
            'references/linked.md'
        ])

        with self.assertRaises(ValueError):
            self.load()

    def test_manifest_symlink(self):

        outside = self.root / 'manifest.json'

        outside.write_text(
            '{"version":"1.0","references":[]}',
            encoding='utf-8'
        )

        self.make_symlink(
            self.skill / 'references.json',
            outside
        )

        with self.assertRaises(ValueError):
            self.load()

    def test_duplicate_reference(self):

        self.write_reference(
            'example.md',
            'Documentation.'
        )

        for duplicate in (
            'references/example.md',
            'references/EXAMPLE.md'
        ):

            with self.subTest(duplicate=duplicate):

                self.manifest([
                    'references/example.md',
                    duplicate
                ])

                with self.assertRaises(ValueError):
                    self.load()

    def test_document_limit(self):

        paths = []

        for i in range(MAX_REFERENCE_FILES + 2):

            filename = f'doc{i}.md'

            self.write_reference(
                filename,
                'Document content.'
            )

            paths.append(
                'references/' + filename
            )

        self.manifest(paths)

        metadata = self.load().metadata()

        self.assertEqual(
            metadata['reference_count'],
            MAX_REFERENCE_FILES
        )

        self.assertEqual(
            len(metadata['references_skipped']),
            2
        )

        self.assertIn(
            'document_limit',
            metadata['limits_reached']
        )

    def test_exact_byte_limit(self):

        self.write_reference(
            'full.md',
            'a' * MAX_REFERENCE_BYTES
        )

        self.manifest([
            'references/full.md'
        ])

        metadata = self.load().metadata()

        self.assertEqual(
            metadata['reference_bytes'],
            MAX_REFERENCE_BYTES
        )

        self.assertEqual(
            metadata['reference_count'],
            1
        )

        self.assertIn(
            'byte_limit',
            metadata['limits_reached']
        )

    def test_combined_byte_limit(self):

        self.write_reference(
            'first.md',
            'a' * (MAX_REFERENCE_BYTES - 100)
        )

        self.write_reference(
            'second.md',
            'b' * 101
        )

        self.write_reference(
            'third.md',
            'c' * 100
        )

        self.manifest([
            'references/first.md',
            'references/second.md',
            'references/third.md'
        ])

        metadata = self.load().metadata()

        self.assertEqual(
            metadata['reference_count'],
            2
        )

        self.assertEqual(
            metadata['reference_bytes'],
            MAX_REFERENCE_BYTES
        )

        self.assertEqual(
            metadata['references_skipped'],
            [{
                'path': 'references/second.md',
                'reason': 'byte_limit'
            }]
        )

    def test_utf8_byte_count(self):

        content = '\u0105' * 100

        self.write_reference(
            'unicode.md',
            content
        )

        self.manifest([
            'references/unicode.md'
        ])

        metadata = self.load().metadata()

        self.assertEqual(
            metadata['reference_bytes'],
            200
        )

    def test_oversized_manifest(self):

        path = self.skill / 'references.json'

        path.write_bytes(
            b' ' * (MAX_MANIFEST_BYTES + 1)
        )

        with self.assertRaises(ValueError):
            self.load()

    def test_oversized_reference(self):

        self.write_reference(
            'large.md',
            'a' * (MAX_REFERENCE_BYTES + 1)
        )

        self.manifest([
            'references/large.md'
        ])

        metadata = self.load().metadata()

        self.assertEqual(
            metadata['reference_count'],
            0
        )

        self.assertEqual(
            metadata['reference_bytes'],
            0
        )

        self.assertIn(
            'byte_limit',
            metadata['limits_reached']
        )

    def test_legacy_api(self):

        self.write_reference(
            'example.md',
            'Reference content.'
        )

        self.manifest([
            'references/example.md'
        ])

        instructions = load_skill(
            self.skills,
            'example-skill'
        )

        references = load_skill_references(
            self.skills,
            'example-skill'
        )

        self.assertEqual(
            instructions,
            self.instructions
        )

        self.assertIn(
            'Reference content.',
            references
        )

        self.assertNotIn(
            'Reference content.',
            instructions
        )
    def test_reference_metadata_in_reports(self):

        self.write_reference(
            'loaded.md',
            'REFERENCE_CONTENT_MARKER'
        )

        self.write_reference(
            'oversized.md',
            'x' * (MAX_REFERENCE_BYTES + 1)
        )

        self.manifest([
            'references/loaded.md',
            'references/oversized.md'
        ])

        project_root = Path(
            __file__
        ).resolve().parent.parent

        agentlab_dir = self.root / 'agentlab'
        agentlab_dir.mkdir()

        (agentlab_dir / 'test_map.json').write_bytes(
            (
                project_root
                / 'agentlab'
                / 'test_map.json'
            ).read_bytes()
        )

        (self.root / 'CMakeLists.txt').write_text(
            'cmake_minimum_required(VERSION 3.20)\n'
            'project(test NONE)\n',
            encoding='utf-8'
        )

        class Provider:

            model = 'reference-test'

            def chat(self, messages, tools):

                self.messages = messages.copy()

                return {
                    'content': 'Test report.'
                }

        provider = Provider()

        result = run_agent(
            self.root,
            self.root,
            'example-skill',
            provider,
            allow_exec=False
        )

        metadata = result.skill_metadata

        selection = result.skill_selection

        self.assertEqual(
            selection['selected'],
            'example-skill'
        )

        self.assertEqual(
            selection['mode'],
            'manual'
        )

        self.assertEqual(
            selection['path'],
            'skills/example-skill/SKILL.md'
        )

        self.assertEqual(
            selection['version'],
            metadata['version']
        )

        self.assertEqual(
            selection['instructions_sha256'],
            metadata['instructions_sha256']
        )

        system_context = '\n'.join(
            message['content']
            for message in provider.messages
            if message['role'] == 'system'
        )

        user_context = '\n'.join(
            message['content']
            for message in provider.messages
            if message['role'] == 'user'
        )

        self.assertNotIn(
            'REFERENCE_CONTENT_MARKER',
            system_context
        )

        self.assertIn(
            'REFERENCE_CONTENT_MARKER',
            user_context
        )

        self.assertNotIn(
            'references/oversized.md',
            user_context
        )

        self.assertNotIn(
            'references/oversized.md',
            system_context
        )

        self.assertEqual(
            metadata,
            self.load().metadata()
        )

        self.assertEqual(
            metadata['reference_count'],
            1
        )

        self.assertEqual(
            metadata['references_skipped'],
            [{
                'path': 'references/oversized.md',
                'reason': 'byte_limit'
            }]
        )

        self.assertIn(
            'byte_limit',
            metadata['limits_reached']
        )

        reports = self.root / 'reports'
        reports.mkdir(exist_ok=True)

        markdown = reports / 'report.md'
        machine = reports / 'report.json'
        journal = reports / 'evidence.json'

        save_report(
            result,
            markdown,
            self.root,
            'example-skill'
        )

        save_json_report(
            result,
            machine,
            self.root,
            'example-skill'
        )

        save_evidence_journal(
            result,
            journal,
            self.root,
            'example-skill',
            False
        )

        for path in (machine, journal):

            data = json.loads(
                path.read_text(encoding='utf-8')
            )

            self.assertEqual(
                data['skill_metadata'],
                metadata
            )

            self.assertEqual(
                data['skill_selection'],
                selection
            )

        text = markdown.read_text(
            encoding='utf-8'
        )

        for expected in (
            'Skill version: `1.0`',
            'references/loaded.md',
            'references/oversized.md',
            'Limits reached: byte_limit'
        ):

            self.assertIn(expected, text)

        self.assertNotIn(
            'REFERENCE_CONTENT_MARKER',
            text
        )

        self.assertIn(
            'Selection mode: `manual`',
            text
        )

        self.assertIn(
            'Skill path: `skills/example-skill/SKILL.md`',
            text
        )

if __name__ == '__main__':
    unittest.main()