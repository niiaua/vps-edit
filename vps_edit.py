#!/usr/bin/env python3
import argparse
import difflib
import fcntl
import hashlib
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


VERSION = '0.1.0'
XDG_STATE_HOME = Path(os.environ.get('XDG_STATE_HOME', Path.home() / '.local' / 'state'))
OPS_ROOT = Path(os.environ.get('VPS_EDIT_HOME', XDG_STATE_HOME / 'vps-edit')).expanduser()
LOG_DIR = OPS_ROOT / 'logs'
BACKUP_LOG = LOG_DIR / 'edits.jsonl'
LOCK_DIR = OPS_ROOT / 'locks'
BACKUP_ROOT = (
    Path(os.environ['VPS_EDIT_BACKUP_DIR']).expanduser()
    if 'VPS_EDIT_BACKUP_DIR' in os.environ
    else OPS_ROOT / 'backups'
)

PROTECTED_MARKERS = [
    '/etc/nginx/',
    '/etc/systemd/',
    '/etc/ssh/',
    '/usr/local/etc/xray/',
]
PROTECTED_NAMES = ['.env', '.env.local', 'id_rsa', 'authorized_keys']


def now_stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def die(message, code=2):
    print(f'vps-edit: {message}', file=sys.stderr)
    raise SystemExit(code)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def read_bytes(path):
    try:
        return path.read_bytes()
    except OSError as exc:
        die(f'cannot read {path}: {exc}')


def decode_text(data, path):
    try:
        return data.decode('utf-8')
    except UnicodeDecodeError as exc:
        die(f'{path} is not utf-8 text: {exc}')


def detect_newline(text):
    crlf = text.count('\r\n')
    lf = text.count('\n') - crlf
    cr = text.count('\r') - crlf
    if crlf >= lf and crlf >= cr and crlf:
        return '\r\n'
    if cr > lf and cr:
        return '\r'
    return '\n'


def normalize_newlines(text, newline):
    return text.replace('\r\n', '\n').replace('\r', '\n').replace('\n', newline)


def ends_with_newline(text):
    return text.endswith(('\n', '\r'))


def preserve_eof_newline(old_text, new_text, newline):
    if not new_text:
        return new_text
    if ends_with_newline(old_text):
        return new_text if ends_with_newline(new_text) else new_text + newline
    while ends_with_newline(new_text):
        new_text = new_text[:-2] if new_text.endswith('\r\n') else new_text[:-1]
    return new_text


def normalize_for_target(old_text, input_text, *, preserve_eof=False):
    newline = detect_newline(old_text)
    normalized = normalize_newlines(input_text, newline)
    if preserve_eof:
        normalized = preserve_eof_newline(old_text, normalized, newline)
    return normalized


def replace_line_slice(old_text, lines, start, end, block):
    newline = detect_newline(old_text)
    normalized = normalize_newlines(block, newline)
    suffix = lines[end:]
    if normalized and suffix and not ends_with_newline(normalized):
        normalized += newline
    new_text = ''.join(lines[:start - 1]) + normalized + ''.join(suffix)
    return preserve_eof_newline(old_text, new_text, newline)


def line_contents(text):
    return text.splitlines()


def resolve_expected_line_range(lines, start, end, expected_text):
    expected = line_contents(expected_text)
    if not expected:
        die('expected old content must contain at least one line')
    requested_count = end - start + 1
    if len(expected) != requested_count:
        die(
            f'expected old content has {len(expected)} lines, but requested range '
            f'{start}-{end} has {requested_count}'
        )

    current = [line.rstrip('\r\n') for line in lines]
    requested = current[start - 1:end]
    if requested == expected:
        return start, end, False

    width = len(expected)
    matches = [
        idx + 1
        for idx in range(len(current) - width + 1)
        if current[idx:idx + width] == expected
    ]
    if len(matches) != 1:
        die(
            f'expected old content did not match requested range {start}-{end} '
            f'and matched {len(matches)} ranges in the file'
        )
    relocated_start = matches[0]
    return relocated_start, relocated_start + width - 1, True


def resolve_file(path_arg):
    path = Path(path_arg).expanduser().resolve()
    if not path.exists():
        die(f'file does not exist: {path}')
    if not path.is_file():
        die(f'not a regular file: {path}')
    return path


def is_protected(path):
    text = str(path)
    if any(marker in text for marker in PROTECTED_MARKERS):
        return True
    return path.name in PROTECTED_NAMES


def require_confirm(path, args):
    if is_protected(path) and not getattr(args, 'yes', False):
        die(f'protected path requires --yes: {path}')


def ensure_private_dir(path):
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)


@contextmanager
def target_lock(path):
    ensure_private_dir(OPS_ROOT)
    ensure_private_dir(LOCK_DIR)
    key = hashlib.sha256(str(path).encode('utf-8')).hexdigest()
    lock_path = LOCK_DIR / f'{key}.lock'
    with lock_path.open('a+b') as lock_file:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def require_unchanged(path, expected_data, stage):
    current_data = read_bytes(path)
    if current_data != expected_data:
        die(
            f'{path} changed {stage}; original file was not overwritten '
            f'(expected {sha256_bytes(expected_data)}, actual {sha256_bytes(current_data)})'
        )


def backup_file(path, before_hash):
    ensure_private_dir(OPS_ROOT)
    ensure_private_dir(BACKUP_ROOT)
    ensure_private_dir(LOG_DIR)
    target_key = hashlib.sha256(str(path).encode('utf-8')).hexdigest()[:16]
    backup_dir = BACKUP_ROOT / target_key
    ensure_private_dir(backup_dir)
    stamp = now_stamp()
    backup = backup_dir / f'{path.name}.{stamp}.bak'
    suffix = 1
    while backup.exists():
        backup = backup_dir / f'{path.name}.{stamp}.{suffix}.bak'
        suffix += 1
    shutil.copy2(path, backup)
    os.chmod(backup, 0o600)
    backup_hash = sha256_bytes(read_bytes(backup))
    if backup_hash != before_hash:
        try:
            backup.unlink()
        except OSError:
            pass
        die(f'backup verification failed: expected {before_hash}, actual {backup_hash}')
    return backup


def write_record(record):
    ensure_private_dir(OPS_ROOT)
    ensure_private_dir(LOG_DIR)
    with BACKUP_LOG.open('a', encoding='utf-8') as fh:
        os.chmod(BACKUP_LOG, 0o600)
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        fh.write(json.dumps(record, ensure_ascii=False) + '\n')
        fh.flush()


def record_committed_change(record, path, backup):
    try:
        write_record(record)
    except OSError as exc:
        die(
            f'{path} was changed, but the edit log could not be written: {exc}; '
            f'recovery backup: {backup}',
            code=1,
        )

def diff_text(path, old, new):
    return ''.join(difflib.unified_diff(
        old.splitlines(keepends=True),
        new.splitlines(keepends=True),
        fromfile=f'{path} (before)',
        tofile=f'{path} (after)',
    ))


def make_candidate(path, new_data):
    candidate = None
    try:
        suffix = path.suffix or '.tmp'
        fd, name = tempfile.mkstemp(
            prefix=f'.{path.stem}.vps-edit.',
            suffix=suffix,
            dir=path.parent,
        )
        candidate = Path(name)
        with os.fdopen(fd, 'wb') as fh:
            fh.write(new_data)
        stat = path.stat()
        os.chown(candidate, stat.st_uid, stat.st_gid)
        os.chmod(candidate, stat.st_mode & 0o7777)
        return candidate
    except OSError as exc:
        if candidate is not None:
            try:
                candidate.unlink(missing_ok=True)
            except OSError:
                pass
        die(f'cannot create candidate file for {path}: {exc}')


def validate_candidate(path, candidate, expected_data, args):
    if getattr(args, 'no_check', False):
        return
    check_command = getattr(args, 'check_command', None)
    if not check_command:
        suffix = path.suffix.lower()
        if suffix == '.py':
            check_command = (
                "python3 -c 'import pathlib,sys; source=pathlib.Path(sys.argv[1]).read_text(encoding=\"utf-8\"); "
                "compile(source, sys.argv[1], \"exec\")' {file}"
            )
        elif suffix in ('.js', '.mjs', '.cjs'):
            check_command = 'node --check {file}'
        elif suffix == '.json':
            check_command = (
                "python3 -c 'import json,sys; "
                "json.load(open(sys.argv[1], encoding=\"utf-8\"))' {file}"
            )
        elif suffix in ('.sh', '.bash'):
            check_command = 'bash -n {file}'
        else:
            return
    quoted_candidate = shlex.quote(str(candidate))
    command = check_command.replace('{file}', quoted_candidate)
    env = os.environ.copy()
    env['VPS_EDIT_FILE'] = str(candidate)
    result = subprocess.run(command, shell=True, cwd=path.parent, env=env)
    if result.returncode != 0:
        die(f'check command failed with exit code {result.returncode}; original file was not changed')
    if read_bytes(candidate) != expected_data:
        die('check command modified the candidate; original file was not changed')


def apply_text_change(path, old_text, new_text, operation, args):
    if old_text == new_text:
        die('edit produced no changes')
    before_data = old_text.encode('utf-8')
    before_hash = sha256_bytes(before_data)
    if getattr(args, 'expect_sha256', None) and args.expect_sha256 != before_hash:
        die(f'sha256 mismatch: expected {args.expect_sha256}, actual {before_hash}')
    require_confirm(path, args)
    new_data = new_text.encode('utf-8')
    candidate = make_candidate(path, new_data)
    try:
        validate_candidate(path, candidate, new_data, args)
        with target_lock(path):
            require_unchanged(path, before_data, 'while the edit was being prepared')
            if getattr(args, 'dry_run', False):
                after_hash = sha256_bytes(new_data)
                print(f'dry-run: {path}')
                print(f'before_sha256: {before_hash}')
                print(f'after_sha256: {after_hash}')
                print('diff:')
                print(diff_text(path, old_text, new_text), end='')
                return
            backup = backup_file(path, before_hash)
            require_unchanged(path, before_data, 'while its backup was being created')
            os.replace(candidate, path)
    finally:
        if candidate.exists():
            candidate.unlink()
    after_hash = sha256_bytes(new_data)
    record = {
        'time': now_iso(),
        'operation': operation,
        'path': str(path),
        'backup': str(backup),
        'before_sha256': before_hash,
        'after_sha256': after_hash,
    }
    record_committed_change(record, path, backup)
    print(f'edited: {path}')
    print(f'backup: {backup}')
    print(f'before_sha256: {before_hash}')
    print(f'after_sha256: {after_hash}')
    print('diff:')
    print(diff_text(path, old_text, new_text), end='')


def load_text_file(path_arg):
    path = Path(path_arg).expanduser().resolve()
    if not path.exists() or not path.is_file():
        die(f'text file does not exist: {path}')
    return decode_text(read_bytes(path), path)


def load_input(path_arg, *, inline=None, stdin=False, delete=False, label='text'):
    selected = sum((inline is not None, stdin or path_arg == '-', delete))
    if selected > 1:
        die(f'{label}: choose only one of a file, inline text, stdin, or --delete')
    if delete:
        return ''
    if inline is not None:
        return inline
    if stdin or path_arg == '-':
        try:
            return sys.stdin.read()
        except OSError as exc:
            die(f'cannot read stdin: {exc}')
    if path_arg is None:
        die(f'{label}: provide a file, -, inline text, or --delete')
    return load_text_file(path_arg)


def load_replacement(args, path_arg):
    return load_input(
        path_arg,
        inline=getattr(args, 'text', None),
        stdin=getattr(args, 'stdin', False),
        delete=getattr(args, 'delete', False),
        label='replacement',
    )


def load_block_arg(path_arg, args):
    """Compatibility wrapper for the original command handlers."""
    return load_replacement(args, path_arg)


def load_expected(args, file_attr='expect_old', text_attr='expect_old_text'):
    return load_input(
        getattr(args, file_attr, None),
        inline=getattr(args, text_attr, None),
        label='expected old content',
    )


def cmd_check(args):
    path = resolve_file(args.path)
    data = read_bytes(path)
    text = None
    try:
        text = data.decode('utf-8')
    except UnicodeDecodeError:
        pass
    print(f'path: {path}')
    print(f'size: {len(data)}')
    print(f'sha256: {sha256_bytes(data)}')
    print(f'protected: {str(is_protected(path)).lower()}')
    print(f'mtime_utc: {datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()}')
    if text is not None:
        print(f'lines: {len(text.splitlines())}')
    else:
        print('lines: binary/non-utf8')


def cmd_replace(args):
    path = resolve_file(args.path)
    old_text = decode_text(read_bytes(path), path)
    if getattr(args, 'expect_old', None) or getattr(args, 'expect_old_text', None) is not None:
        old = load_expected(args)
    else:
        if args.old_file is None:
            die('old content: provide OLD_FILE or --expect-old/--expect-old-text')
        old = load_text_file(args.old_file)
    old = normalize_for_target(old_text, old)
    new = normalize_for_target(old_text, load_replacement(args, args.new_file))
    count = old_text.count(old)
    if count != 1:
        die(f'old text must match exactly once, matched {count}')
    apply_text_change(path, old_text, old_text.replace(old, new, 1), 'replace', args)


def resolve_marker_offset(old_text, marker, expected_context):
    context_count = old_text.count(expected_context)
    if context_count != 1:
        die(f'expected context must match exactly once, matched {context_count}')
    marker_count = expected_context.count(marker)
    if marker_count != 1:
        die(f'marker must match exactly once inside expected context, matched {marker_count}')
    return old_text.index(expected_context) + expected_context.index(marker)


def cmd_insert(args, before):
    path = resolve_file(args.path)
    old_text = decode_text(read_bytes(path), path)
    block = normalize_for_target(old_text, load_replacement(args, args.text_file))
    expected_context = normalize_for_target(old_text, load_expected(
        args, file_attr='expect_context', text_attr='expect_context_text'
    ))
    idx = resolve_marker_offset(old_text, args.marker, expected_context)
    if before:
        new_text = old_text[:idx] + block + old_text[idx:]
        op = 'insert-before'
    else:
        idx += len(args.marker)
        new_text = old_text[:idx] + block + old_text[idx:]
        op = 'insert-after'
    apply_text_change(path, old_text, new_text, op, args)


def parse_replace_lines_args(args, expected_text):
    if args.text_file is not None:
        try:
            end = int(args.end_or_file)
        except (TypeError, ValueError):
            die('END must be an integer in the legacy PATH START END NEW_FILE form')
        replacement_file = args.text_file
    else:
        end = args.start + len(line_contents(expected_text)) - 1
        replacement_file = args.end_or_file
    return end, replacement_file


def cmd_replace_lines(args):
    path = resolve_file(args.path)
    old_text = decode_text(read_bytes(path), path)
    lines = old_text.splitlines(keepends=True)
    expected_text = load_expected(args)
    end, replacement_file = parse_replace_lines_args(args, expected_text)
    if args.start < 1 or end < args.start:
        die(f'invalid line range {args.start}-{end}')
    actual_start, actual_end, relocated = resolve_expected_line_range(
        lines, args.start, end, expected_text
    )
    block = load_replacement(args, replacement_file)
    new_text = replace_line_slice(old_text, lines, actual_start, actual_end, block)
    if relocated:
        print(
            f'replace-lines: relocated requested range {args.start}-{end} '
            f'to {actual_start}-{actual_end}'
        )
    apply_text_change(path, old_text, new_text, 'replace-lines', args)


def cmd_replace_around(args):
    path = resolve_file(args.path)
    old_text = decode_text(read_bytes(path), path)
    lines = old_text.splitlines(keepends=True)
    matches = [idx for idx, line in enumerate(lines) if args.marker in line]
    if len(matches) != 1:
        die(f'marker must match exactly one line, matched {len(matches)}')
    center = matches[0]
    context = max(0, args.context)
    start = max(0, center - context)
    end = min(len(lines), center + context + 1)
    expected_text = load_expected(args)
    actual_start, actual_end, relocated = resolve_expected_line_range(
        lines, start + 1, end, expected_text
    )
    if relocated:
        die('expected old window moved away from the unique marker')
    start, end = actual_start - 1, actual_end
    block = load_replacement(args, args.text_file)
    new_text = replace_line_slice(old_text, lines, start + 1, end, block)
    apply_text_change(path, old_text, new_text, 'replace-around', args)


def cmd_replace_file(args):
    path = resolve_file(args.path)
    old_text = decode_text(read_bytes(path), path)
    replacement = load_replacement(args, args.text_file)
    new_text = normalize_for_target(old_text, replacement, preserve_eof=True)
    apply_text_change(path, old_text, new_text, 'replace-file', args)

def read_edit_records():
    if not BACKUP_LOG.exists():
        return []
    records = []
    with BACKUP_LOG.open('r', encoding='utf-8') as fh:
        for line_no, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                print(f'vps-edit: skipping invalid log line {line_no}', file=sys.stderr)
                continue
            records.append(record)
    return records


def select_records(args):
    records = read_edit_records()
    if getattr(args, 'path', None):
        wanted = str(Path(args.path).expanduser().resolve())
        records = [record for record in records if record.get('path') == wanted]
    return records


def cmd_log(args):
    records = select_records(args)
    if not records:
        print('no edit records')
        return
    limit = args.limit if args.limit > 0 else len(records)
    shown = records[-limit:]
    start_index = len(records) - len(shown) + 1
    for idx, record in enumerate(shown, start_index):
        print(f'#{idx} {record.get("time", "-")} {record.get("operation", "-")}')
        print(f'path: {record.get("path", "-")}')
        print(f'backup: {record.get("backup", "-")}')
        print(f'before_sha256: {record.get("before_sha256", "-")}')
        print(f'after_sha256: {record.get("after_sha256", "-")}')


def record_for_restore(args):
    records = select_records(args)
    if not records:
        die('no matching edit records')
    if args.index is None:
        return records[-1]
    if args.index < 1 or args.index > len(records):
        die(f'index {args.index} out of range; matched {len(records)} records')
    return records[args.index - 1]


def cmd_restore(args):
    record = record_for_restore(args)
    path = resolve_file(record.get('path', ''))
    require_confirm(path, args)
    current_data = read_bytes(path)
    current_hash = sha256_bytes(current_data)
    if args.expect_sha256 and args.expect_sha256 != current_hash:
        die(f'sha256 mismatch: expected {args.expect_sha256}, actual {current_hash}')
    expected = record.get('after_sha256')
    direct_restore = args.index is not None
    if expected and current_hash != expected and not direct_restore and not args.force:
        die(
            f'current sha256 mismatch: expected latest edited file {expected}, '
            f'actual {current_hash}; choose an explicit --index for a direct historical restore'
        )
    backup = Path(record.get('backup', '')).expanduser().resolve()
    if not backup.exists() or not backup.is_file():
        die(f'backup file missing: {backup}')
    backup_data = read_bytes(backup)
    backup_hash = sha256_bytes(backup_data)
    before_hash = record.get('before_sha256')
    if before_hash and backup_hash != before_hash:
        die(f'backup sha256 mismatch: expected {before_hash}, actual {backup_hash}')
    if current_data == backup_data:
        die('selected restore version is identical to the current file')
    candidate = make_candidate(path, backup_data)
    try:
        validate_candidate(path, candidate, backup_data, args)
        with target_lock(path):
            require_unchanged(path, current_data, 'while the restore was being prepared')
            if args.dry_run:
                current_text = decode_text(current_data, path)
                backup_text = decode_text(backup_data, backup)
                print(f'dry-run restore: {path}')
                print(f'index: {args.index if direct_restore else "latest"}')
                print(f'backup: {backup}')
                print(f'current_sha256: {current_hash}')
                print(f'restored_sha256: {backup_hash}')
                print('diff:')
                print(diff_text(path, current_text, backup_text), end='')
                return
            restore_backup = backup_file(path, current_hash)
            require_unchanged(path, current_data, 'while its pre-restore backup was being created')
            os.replace(candidate, path)
    finally:
        if candidate.exists():
            candidate.unlink()
    restore_record = {
        'time': now_iso(),
        'operation': 'restore',
        'path': str(path),
        'backup': str(restore_backup),
        'restored_from': str(backup),
        'restored_index': args.index,
        'before_sha256': current_hash,
        'after_sha256': backup_hash,
    }
    record_committed_change(restore_record, path, restore_backup)
    print(f'restored: {path}')
    print(f'index: {args.index if direct_restore else "latest"}')
    print(f'from_backup: {backup}')
    print(f'pre_restore_backup: {restore_backup}')
    print(f'before_sha256: {current_hash}')
    print(f'after_sha256: {backup_hash}')
def add_common(parser, *, allow_delete=True, require_sha256=False):
    parser.add_argument('--expect-sha256', required=require_sha256)
    parser.add_argument('--dry-run', action='store_true', help='show diff without writing')
    parser.add_argument('--stdin', action='store_true', help='read replacement from stdin')
    parser.add_argument('--text', help='use inline replacement text')
    if allow_delete:
        parser.add_argument('--delete', action='store_true', help='replace selected content with nothing')
    parser.add_argument(
        '--check-command',
        help='validate candidate before writing; use {file} or $VPS_EDIT_FILE for its path',
    )
    parser.add_argument('--no-check', action='store_true', help='skip automatic syntax validation')
    parser.add_argument('--yes', action='store_true', help='allow protected paths')


def add_expected_old(parser, *, required=True):
    group = parser.add_mutually_exclusive_group(required=required)
    group.add_argument('--expect-old', help='file containing exact original content')
    group.add_argument('--expect-old-text', help='exact original content supplied inline')


def main():
    parser = argparse.ArgumentParser(description='Guarded, atomic text edits with backups and recovery')
    parser.add_argument('--version', action='version', version=f'%(prog)s {VERSION}')
    sub = parser.add_subparsers(dest='cmd', required=True)

    p = sub.add_parser('check', help='show file metadata and sha256')
    p.add_argument('path')
    p.set_defaults(func=cmd_check)

    p = sub.add_parser('replace', help='replace one exact text block')
    p.add_argument('path')
    p.add_argument('old_file', nargs='?', help='legacy positional old-content file')
    p.add_argument('new_file', nargs='?', help='replacement file, or - for stdin')
    add_expected_old(p, required=False)
    add_common(p)
    p.set_defaults(func=cmd_replace)

    p = sub.add_parser('insert-before')
    p.add_argument('path')
    p.add_argument('marker')
    p.add_argument('text_file', nargs='?', help='insert file, or - for stdin')
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--expect-context')
    group.add_argument('--expect-context-text')
    add_common(p, allow_delete=False)
    p.set_defaults(func=lambda args: cmd_insert(args, before=True))

    p = sub.add_parser('insert-after')
    p.add_argument('path')
    p.add_argument('marker')
    p.add_argument('text_file', nargs='?', help='insert file, or - for stdin')
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument('--expect-context')
    group.add_argument('--expect-context-text')
    add_common(p, allow_delete=False)
    p.set_defaults(func=lambda args: cmd_insert(args, before=False))
    p = sub.add_parser('replace-lines', help='replace guarded lines; END is optional')
    p.add_argument('path')
    p.add_argument('start', type=int)
    p.add_argument('end_or_file', nargs='?', help='legacy END, or NEW_FILE when END is inferred')
    p.add_argument('text_file', nargs='?', help='legacy NEW_FILE when END is supplied')
    add_expected_old(p)
    add_common(p)
    p.set_defaults(func=cmd_replace_lines)

    p = sub.add_parser('replace-around', help='replace the line window around one marker')
    p.add_argument('path')
    p.add_argument('marker')
    p.add_argument('text_file', nargs='?', help='replacement file, or - for stdin')
    p.add_argument('-C', '--context', type=int, default=8)
    add_expected_old(p)
    add_common(p)
    p.set_defaults(func=cmd_replace_around)

    p = sub.add_parser('replace-file', help='replace an entire file guarded by its sha256')
    p.add_argument('path')
    p.add_argument('text_file', nargs='?', help='replacement file, or - for stdin')
    add_common(p, require_sha256=True)
    p.set_defaults(func=cmd_replace_file)

    p = sub.add_parser('log', help='show recent vps-edit records')
    p.add_argument('path', nargs='?', help='optional file path filter')
    p.add_argument('-n', '--limit', type=int, default=10)
    p.set_defaults(func=cmd_log)

    p = sub.add_parser('restore', help='restore a file from a vps-edit backup')
    p.add_argument('path', nargs='?', help='optional file path filter; defaults to latest edit')
    p.add_argument(
        '--index',
        type=int,
        help='direct restore to the version before #N from the filtered log',
    )
    p.add_argument('--expect-sha256', help='require the current file to have this sha256')
    p.add_argument('--dry-run', action='store_true', help='show restore diff without writing')
    p.add_argument(
        '--force',
        action='store_true',
        help='allow default latest restore despite mismatch; prefer explicit --index',
    )
    p.add_argument('--check-command', help='validate restore candidate; use {file} for its path')
    p.add_argument('--no-check', action='store_true', help='skip automatic syntax validation')
    p.add_argument('--yes', action='store_true', help='allow protected paths')
    p.set_defaults(func=cmd_restore)

    args = parser.parse_args()
    args.func(args)


if __name__ == '__main__':
    main()
