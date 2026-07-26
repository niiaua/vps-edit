import hashlib
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / 'vps_edit.py'


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        self.state = self.root / 'state'
        self.target = self.root / 'target.txt'
        self.target.write_text('alpha\nbeta\ngamma\n', encoding='utf-8')
        self.env = os.environ | {'VPS_EDIT_HOME': str(self.state)}

    def tearDown(self):
        self.tempdir.cleanup()

    def run_cli(self, *args, input_text=None, check=True):
        return subprocess.run(
            [str(SCRIPT), *map(str, args)],
            input=input_text,
            text=True,
            capture_output=True,
            env=self.env,
            check=check,
        )

    def records(self):
        path = self.state / 'logs' / 'edits.jsonl'
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]

    def test_version(self):
        result = self.run_cli('--version')
        self.assertEqual(result.stdout.strip(), 'vps_edit.py 0.2.0')

    def test_inferred_range_inline_replacement_and_delete(self):
        self.run_cli(
            'replace-lines', self.target, '2',
            '--expect-old-text', 'beta', '--text', 'BETA',
        )
        self.run_cli(
            'replace-lines', self.target, '2',
            '--expect-old-text', 'BETA', '--delete',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'alpha\ngamma\n')
        self.assertEqual(len(self.records()), 2)

    def test_legacy_replace_lines_form_remains_supported(self):
        old = self.root / 'old.txt'
        new = self.root / 'new.txt'
        old.write_text('beta\n', encoding='utf-8')
        new.write_text('BETA\n', encoding='utf-8')
        self.run_cli('replace-lines', self.target, '2', '2', new, '--expect-old', old)
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'alpha\nBETA\ngamma\n')

    def test_insert_context_guard_and_stdin(self):
        context = self.root / 'context.txt'
        context.write_text('beta\ngamma\n', encoding='utf-8')
        self.run_cli(
            'insert-before', self.target, 'gamma', '-',
            '--expect-context', context, input_text='middle\n',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'alpha\nbeta\nmiddle\ngamma\n')

    def test_sha_mismatch_changes_nothing(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'replace', self.target, '--expect-old-text', 'beta', '--text', 'BETA',
            '--expect-sha256', '0' * 64, check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])
        self.assertEqual(list((self.state / 'backups').glob('**/*')) if (self.state / 'backups').exists() else [], [])

    def test_log_and_restore_round_trip(self):
        before_hash = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.run_cli('replace', self.target, '--expect-old-text', 'beta', '--text', 'BETA')
        dry_run = self.run_cli('restore', self.target, '--dry-run')
        self.assertIn('dry-run restore:', dry_run.stdout)
        self.run_cli('restore', self.target)
        self.assertEqual(hashlib.sha256(self.target.read_bytes()).hexdigest(), before_hash)
        self.assertEqual([r['operation'] for r in self.records()], ['replace', 'restore'])

    def test_state_permissions_are_private(self):
        self.run_cli('replace', self.target, '--expect-old-text', 'beta', '--text', 'BETA')
        self.assertEqual((self.state / 'logs').stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.state / 'logs' / 'edits.jsonl').stat().st_mode & 0o777, 0o600)


    def test_state_root_and_backup_permissions_are_private(self):
        self.state.mkdir(mode=0o755)
        self.run_cli('replace', self.target, '--expect-old-text', 'beta', '--text', 'BETA')
        self.assertEqual(self.state.stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.state / 'backups').stat().st_mode & 0o777, 0o700)
        backup = next((self.state / 'backups').glob('**/*.bak'))
        lock = next((self.state / 'locks').glob('*.lock'))
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)

    def test_replace_lines_preserves_crlf_and_missing_eof_newline(self):
        self.target.write_bytes(b'alpha\r\nbeta\r\ngamma')
        self.run_cli(
            'replace-lines', self.target, '2',
            '--expect-old-text', 'beta', '--text', 'BETA\nextra',
        )
        self.assertEqual(self.target.read_bytes(), b'alpha\r\nBETA\r\nextra\r\ngamma')

    def test_insert_preserves_supplied_blank_lines(self):
        self.run_cli(
            'insert-before', self.target, 'gamma', '-',
            '--expect-context-text', 'beta\ngamma\n', input_text='middle\n\n',
        )
        self.assertEqual(
            self.target.read_text(encoding='utf-8'),
            'alpha\nbeta\nmiddle\n\ngamma\n',
        )

    def test_insert_context_mismatch_has_no_side_effects(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'insert-before', self.target, 'gamma', '-',
            '--expect-context-text', 'changed\ngamma\n', input_text='middle\n', check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])
        self.assertFalse((self.state / 'backups').exists())

    def test_replace_around_rejects_mismatched_window_without_writing(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'replace-around', self.target, 'beta', '--text', 'BETA', '-C', '1',
            '--expect-old-text', 'wrong\nbeta\ngamma\n', check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])
        self.assertFalse((self.state / 'backups').exists())

    def test_replace_requires_guarded_old_content(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'replace', self.target, '--text', 'BETA', check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn('old content: provide OLD_FILE', result.stderr)
        self.assertNotIn('Traceback', result.stderr)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])
        self.assertFalse((self.state / 'backups').exists())

    def test_replace_normalizes_expected_and_replacement_to_crlf(self):
        self.target.write_bytes(b'alpha\r\nbeta\r\ngamma\r\n')
        self.run_cli(
            'replace', self.target,
            '--expect-old-text', 'beta\ngamma', '--text', 'BETA\nGAMMA',
        )
        self.assertEqual(self.target.read_bytes(), b'alpha\r\nBETA\r\nGAMMA\r\n')

    def test_replace_file_preserves_crlf_and_missing_eof_newline(self):
        self.target.write_bytes(b'alpha\r\nbeta')
        before_hash = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.run_cli(
            'replace-file', self.target, '--text', 'one\ntwo\n',
            '--expect-sha256', before_hash,
        )
        self.assertEqual(self.target.read_bytes(), b'one\r\ntwo')
        self.assertEqual(self.records()[-1]['operation'], 'replace-file')

    def test_replace_file_can_empty_the_target(self):
        before_hash = hashlib.sha256(self.target.read_bytes()).hexdigest()
        self.run_cli('replace-file', self.target, '--delete', '--expect-sha256', before_hash)
        self.assertEqual(self.target.read_bytes(), b'')

    def test_replace_file_requires_sha_guard(self):
        before = self.target.read_bytes()
        result = self.run_cli('replace-file', self.target, '--text', 'new', check=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn('--expect-sha256', result.stderr)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])
        self.assertFalse((self.state / 'backups').exists())

    def test_insert_requires_context_guard(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'insert-before', self.target, 'gamma', '--text', 'middle\n', check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn('--expect-context', result.stderr)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])

    def test_replace_around_requires_old_window_guard(self):
        before = self.target.read_bytes()
        result = self.run_cli(
            'replace-around', self.target, 'beta', '--text', 'BETA', check=False,
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn('--expect-old', result.stderr)
        self.assertEqual(self.target.read_bytes(), before)
        self.assertEqual(self.records(), [])

    def test_edit_preserves_full_mode(self):
        self.target.chmod(0o6750)
        self.run_cli(
            'replace', self.target, '--expect-old-text', 'beta', '--text', 'BETA',
        )
        self.assertEqual(self.target.stat().st_mode & 0o7777, 0o6750)

    def test_concurrent_edits_append_complete_log_records(self):
        processes = []
        targets = []
        for index in range(12):
            target = self.root / f'concurrent-{index}.txt'
            target.write_text('before\n', encoding='utf-8')
            targets.append(target)
            processes.append(subprocess.Popen(
                [
                    str(SCRIPT), 'replace', str(target),
                    '--expect-old-text', 'before', '--text', 'after',
                ],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=self.env,
            ))
        failures = []
        for process in processes:
            stdout, stderr = process.communicate(timeout=20)
            if process.returncode != 0:
                failures.append((process.returncode, stdout, stderr))
        self.assertEqual(failures, [])
        self.assertTrue(all(target.read_text(encoding='utf-8') == 'after\n' for target in targets))
        records = self.records()
        self.assertEqual(len(records), 12)
        self.assertTrue(all(record['operation'] == 'replace' for record in records))

    def test_escaped_multiline_text_and_unicode_stay_intact(self):
        self.target.write_text('开头\n旧值\n结尾\n', encoding='utf-8')
        self.run_cli(
            'replace', self.target,
            '--expect-old-text-escaped', r'旧值\n结尾',
            '--text-escaped', r'新值\n第二行',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), '开头\n新值\n第二行\n')

    def test_literal_text_does_not_decode_backslash_n(self):
        self.run_cli(
            'replace', self.target,
            '--expect-old-text', 'beta', '--text', r'BETA\nLITERAL',
        )
        self.assertIn(r'BETA\nLITERAL', self.target.read_text(encoding='utf-8'))

    def test_replace_repeated_text_by_occurrence_and_all(self):
        self.target.write_text('same\nsame\nsame\n', encoding='utf-8')
        self.run_cli(
            'replace', self.target, '--expect-old-text', 'same',
            '--text', 'SECOND', '--occurrence', '2',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'same\nSECOND\nsame\n')
        self.run_cli(
            'replace', self.target, '--expect-old-text', 'same',
            '--text', 'ALL', '--all',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'ALL\nSECOND\nALL\n')

    def test_ignore_space_is_explicit_and_preserves_replacement(self):
        self.target.write_text('const value =  one  +\n  two;\n', encoding='utf-8')
        self.run_cli(
            'replace', self.target,
            '--expect-old-text-escaped', r'value = one +\ntwo',
            '--text', 'value = result', '--ignore-space',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'const value = result;\n')

    def test_replace_file_current_reads_pipe_without_manual_sha(self):
        self.run_cli(
            'replace-file', self.target, '--current', input_text='piped\ncontent\n',
        )
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'piped\ncontent\n')

    def test_apply_patch_custom_multi_hunk_one_backup_per_file(self):
        self.target.write_text('alpha\nbeta\ngamma\nbeta\n', encoding='utf-8')
        patch = '''*** Begin Patch
*** Update File: target.txt
@@
 alpha
-beta
+BETA
 gamma
*** Update File: target.txt
@@
 gamma
-beta
+SECOND
*** End Patch
'''
        self.run_cli('apply-patch', '-d', self.root, input_text=patch)
        self.assertEqual(
            self.target.read_text(encoding='utf-8'),
            'alpha\nBETA\ngamma\nSECOND\n',
        )
        self.assertEqual(len(list((self.state / 'backups').glob('**/*.bak'))), 1)
        self.assertEqual(len(self.records()), 1)
        self.assertEqual(self.records()[0]['operation'], 'apply-patch')

    def test_apply_patch_standard_git_diff_from_pipe(self):
        patch = '''diff --git a/target.txt b/target.txt
index 1111111..2222222 100644
--- a/target.txt
+++ b/target.txt
@@ -1,3 +1,3 @@
 alpha
-beta
+BETA
 gamma
'''
        self.run_cli('apply-patch', '-d', self.root, input_text=patch)
        self.assertEqual(self.target.read_text(encoding='utf-8'), 'alpha\nBETA\ngamma\n')

    def test_apply_patch_validates_all_files_before_writing(self):
        first = self.root / 'first.py'
        second = self.root / 'second.py'
        first.write_text('value = 1\n', encoding='utf-8')
        second.write_text('other = 2\n', encoding='utf-8')
        patch = '''*** Begin Patch
*** Update File: first.py
@@
-value = 1
+value = 3
*** Update File: second.py
@@
-other = 2
+other =
*** End Patch
'''
        result = self.run_cli('apply-patch', '-d', self.root, input_text=patch, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(first.read_text(encoding='utf-8'), 'value = 1\n')
        self.assertEqual(second.read_text(encoding='utf-8'), 'other = 2\n')
        self.assertEqual(self.records(), [])
        self.assertFalse((self.state / 'backups').exists())

    def test_apply_patch_rejects_path_escape(self):
        outside = self.root.parent / 'outside-vps-edit-test.txt'
        outside.write_text('safe\n', encoding='utf-8')
        self.addCleanup(outside.unlink, missing_ok=True)
        patch = '''*** Begin Patch
*** Update File: ../outside-vps-edit-test.txt
@@
-safe
+changed
*** End Patch
'''
        result = self.run_cli('apply-patch', '-d', self.root, input_text=patch, check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('escapes --directory', result.stderr)
        self.assertEqual(outside.read_text(encoding='utf-8'), 'safe\n')

    def test_apply_patch_preserves_missing_eof_newline(self):
        self.target.write_bytes(b'alpha\nbeta')
        patch = '''--- a/target.txt
+++ b/target.txt
@@ -1,2 +1,2 @@
 alpha
-beta
\\ No newline at end of file
+BETA
\\ No newline at end of file
'''
        self.run_cli('apply-patch', '-d', self.root, input_text=patch)
        self.assertEqual(self.target.read_bytes(), b'alpha\nBETA')

    def test_apply_patch_does_not_confuse_content_with_file_headers(self):
        self.target.write_text(
            '--- old-looking-content\n+++ old-plus-content\nkeep\n', encoding='utf-8',
        )
        patch = '''--- a/target.txt
+++ b/target.txt
@@ -1,3 +1,3 @@
---- old-looking-content
-+++ old-plus-content
+--- new-looking-content
++++ new-plus-content
 keep
'''
        self.run_cli('apply-patch', '-d', self.root, input_text=patch)
        self.assertEqual(
            self.target.read_text(encoding='utf-8'),
            '--- new-looking-content\n+++ new-plus-content\nkeep\n',
        )


if __name__ == '__main__':
    unittest.main()
