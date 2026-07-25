import argparse
import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock


MODULE_PATH = Path(__file__).resolve().parents[1] / 'vps_edit.py'
SPEC = importlib.util.spec_from_file_location('vps_edit', MODULE_PATH)
vps_edit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(vps_edit)


class VpsEditTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.root = Path(self.tempdir.name)
        vps_edit.LOG_DIR = self.root / 'logs'
        vps_edit.BACKUP_LOG = vps_edit.LOG_DIR / 'edits.jsonl'
        vps_edit.OPS_ROOT = self.root / 'ops'
        vps_edit.BACKUP_ROOT = vps_edit.OPS_ROOT / 'backups'
        vps_edit.LOCK_DIR = self.root / 'locks'

    def tearDown(self):
        self.tempdir.cleanup()

    def args(self, **overrides):
        values = {
            'expect_sha256': None,
            'dry_run': False,
            'check_command': None,
            'no_check': False,
            'yes': True,
            'force': False,
            'index': None,
            'path': None,
        }
        values.update(overrides)
        return argparse.Namespace(**values)

    def test_replace_lines_adds_missing_boundary_newline(self):
        old = 'a\nb\nc\n'
        result = vps_edit.replace_line_slice(old, old.splitlines(keepends=True), 2, 2, 'B')
        self.assertEqual(result, 'a\nB\nc\n')

    def test_replace_lines_inherits_crlf(self):
        old = 'a\r\nb\r\nc\r\n'
        result = vps_edit.replace_line_slice(old, old.splitlines(keepends=True), 2, 2, 'B\nD\n')
        self.assertEqual(result, 'a\r\nB\r\nD\r\nc\r\n')
        self.assertNotIn('\n', result.replace('\r\n', ''))

    def test_replace_lines_preserves_missing_eof_newline(self):
        old = 'a\nb\nc'
        result = vps_edit.replace_line_slice(old, old.splitlines(keepends=True), 2, 2, 'B\n')
        self.assertEqual(result, 'a\nB\nc')

    def test_replace_lines_can_delete_a_line(self):
        old = 'a\nb\nc\n'
        result = vps_edit.replace_line_slice(old, old.splitlines(keepends=True), 2, 2, '')
        self.assertEqual(result, 'a\nc\n')

    def test_replace_around_line_window_uses_inclusive_end(self):
        old = 'a\nmarker\nc\nd\n'
        lines = old.splitlines(keepends=True)
        start = 0
        end = 3
        result = vps_edit.replace_line_slice(old, lines, start + 1, end, 'replacement')
        self.assertEqual(result, 'replacement\nd\n')

    def test_expected_line_range_matches_requested_range(self):
        lines = 'a\nb\nc\n'.splitlines(keepends=True)
        result = vps_edit.resolve_expected_line_range(lines, 2, 2, 'b\n')
        self.assertEqual(result, (2, 2, False))

    def test_expected_line_range_uniquely_relocates(self):
        lines = 'inserted\na\nb\nc\n'.splitlines(keepends=True)
        result = vps_edit.resolve_expected_line_range(lines, 2, 2, 'b\n')
        self.assertEqual(result, (3, 3, True))

    def test_expected_line_range_rejects_no_match(self):
        lines = 'a\nb\nc\n'.splitlines(keepends=True)
        with self.assertRaises(SystemExit):
            vps_edit.resolve_expected_line_range(lines, 2, 2, 'missing\n')

    def test_expected_line_range_rejects_multiple_matches(self):
        lines = 'other\na\nb\na\nb\n'.splitlines(keepends=True)
        with self.assertRaises(SystemExit):
            vps_edit.resolve_expected_line_range(lines, 1, 2, 'a\nb\n')

    def test_expected_line_range_rejects_line_count_mismatch(self):
        lines = 'a\nb\nc\n'.splitlines(keepends=True)
        with self.assertRaises(SystemExit):
            vps_edit.resolve_expected_line_range(lines, 2, 2, 'b\nc\n')

    def test_expected_line_range_ignores_newline_style(self):
        lines = 'a\r\nb\r\nc\r\n'.splitlines(keepends=True)
        result = vps_edit.resolve_expected_line_range(lines, 2, 2, 'b\n')
        self.assertEqual(result, (2, 2, False))

    def test_failed_check_does_not_write_or_log(self):
        path = self.root / 'sample.py'
        path.write_text('value = 1\n', encoding='utf-8')
        args = self.args(check_command='python3 -c "import sys; sys.exit(7)"')

        with self.assertRaises(SystemExit):
            vps_edit.apply_text_change(path, 'value = 1\n', 'value =\n', 'test', args)

        self.assertEqual(path.read_text(encoding='utf-8'), 'value = 1\n')
        self.assertFalse(vps_edit.BACKUP_LOG.exists())
        self.assertEqual(list(self.root.glob('.sample.vps-edit.*.py')), [])

    def test_successful_check_commits_candidate(self):
        path = self.root / 'sample.py'
        path.write_text('value = 1\n', encoding='utf-8')
        args = self.args(check_command='python3 -m py_compile {file}')

        vps_edit.apply_text_change(path, 'value = 1\n', 'value = 2\n', 'test', args)

        self.assertEqual(path.read_text(encoding='utf-8'), 'value = 2\n')
        self.assertTrue(vps_edit.BACKUP_LOG.exists())
        self.assertEqual(list(self.root.glob('.sample.vps-edit.*.py')), [])

    def test_automatic_python_check_rejects_invalid_candidate(self):
        path = self.root / 'automatic.py'
        path.write_text('value = 1\n', encoding='utf-8')

        with self.assertRaises(SystemExit):
            vps_edit.apply_text_change(path, 'value = 1\n', 'value =\n', 'test', self.args())

        self.assertEqual(path.read_text(encoding='utf-8'), 'value = 1\n')
        self.assertFalse(vps_edit.BACKUP_LOG.exists())

    def test_automatic_javascript_check_accepts_valid_candidate(self):
        path = self.root / 'automatic.js'
        path.write_text('const value = 1;\n', encoding='utf-8')

        vps_edit.apply_text_change(
            path,
            'const value = 1;\n',
            'const value = 2;\n',
            'test',
            self.args(),
        )

        self.assertEqual(path.read_text(encoding='utf-8'), 'const value = 2;\n')

    def test_check_command_cannot_modify_candidate(self):
        path = self.root / 'sample.txt'
        path.write_text('before\n', encoding='utf-8')
        args = self.args(check_command='printf changed > {file}')

        with self.assertRaises(SystemExit):
            vps_edit.apply_text_change(path, 'before\n', 'after\n', 'test', args)

        self.assertEqual(path.read_text(encoding='utf-8'), 'before\n')
        self.assertFalse(vps_edit.BACKUP_LOG.exists())


    def test_candidate_setup_failure_removes_temp_file(self):
        path = self.root / 'sample.txt'
        path.write_text('before\n', encoding='utf-8')

        with mock.patch.object(vps_edit.os, 'chown', side_effect=PermissionError('denied')):
            with self.assertRaises(SystemExit):
                vps_edit.make_candidate(path, b'after\n')

        self.assertEqual(path.read_text(encoding='utf-8'), 'before\n')
        self.assertEqual(list(self.root.glob('.sample.vps-edit.*.txt')), [])

    def test_log_failure_reports_committed_change_and_backup(self):
        path = self.root / 'sample.txt'
        path.write_text('before\n', encoding='utf-8')
        stderr = io.StringIO()

        with mock.patch.object(vps_edit, 'write_record', side_effect=OSError('disk full')):
            with redirect_stderr(stderr), self.assertRaises(SystemExit) as raised:
                vps_edit.apply_text_change(
                    path, 'before\n', 'after\n', 'test', self.args(),
                )

        self.assertEqual(raised.exception.code, 1)
        self.assertEqual(path.read_text(encoding='utf-8'), 'after\n')
        backups = list(vps_edit.BACKUP_ROOT.glob('**/*.bak'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(encoding='utf-8'), 'before\n')
        self.assertIn('was changed, but the edit log could not be written', stderr.getvalue())
        self.assertIn(str(backups[0]), stderr.getvalue())

if __name__ == '__main__':
    unittest.main()
