# vps-edit

`vps-edit` is a single-file Linux CLI for guarded edits to existing UTF-8 text files. It checks that the content you intended to edit is still present, validates a candidate file, creates a verified backup, and atomically replaces the target.

It is intended for shell automation, remote operators, and coding agents that need a smaller and more auditable write surface than a general-purpose editor.

## Requirements

- Linux or another Unix with `fcntl.flock`
- Python 3.9 or newer
- Optional: Node.js for automatic JavaScript syntax checks

There are no Python package dependencies.

## Install

### One-command install

Install the pinned `v0.1.0` release system-wide:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.1.0/install.sh | sudo sh
vps-edit --version
```

The versioned installer downloads the matching `vps_edit.py`, verifies its embedded SHA-256, compiles it, and atomically installs it. It does not create a service or modify SSH, Nginx, or other system configuration.

Install for only the current user by omitting `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.1.0/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
```

Upgrade, verify, or uninstall with the same pinned installer:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.1.0/install.sh | sudo sh -s -- upgrade
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.1.0/install.sh | sudo sh -s -- verify
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.1.0/install.sh | sudo sh -s -- uninstall --yes
```

Review `install.sh` before piping it to a shell if that better fits your trust model. A manual installation remains fully supported.

### Manual install

```bash
install -Dm755 vps_edit.py "$HOME/.local/bin/vps-edit"
export PATH="$HOME/.local/bin:$PATH"
vps-edit --help
```

For a system-wide installation:

```bash
sudo install -m755 vps_edit.py /usr/local/bin/vps-edit
```

State defaults to `$XDG_STATE_HOME/vps-edit`, or `~/.local/state/vps-edit`. Override it with `VPS_EDIT_HOME`. Override only the backup location with `VPS_EDIT_BACKUP_DIR`.

## Typical workflow

Inspect the target and capture its hash:

```bash
vps-edit check app.py
```

Preview and apply an exact single-line replacement:

```bash
vps-edit replace app.py \
  --expect-old-text 'DEBUG = True' \
  --text 'DEBUG = False' \
  --expect-sha256 HASH \
  --dry-run

vps-edit replace app.py \
  --expect-old-text 'DEBUG = True' \
  --text 'DEBUG = False' \
  --expect-sha256 HASH
```

For multiline content, files or stdin avoid shell quoting ambiguity:

```bash
vps-edit replace-lines app.py 40 replacement.txt --expect-old original.txt --dry-run
vps-edit replace-lines app.py 40 replacement.txt --expect-old original.txt
```

Replace an entire file using its current hash as a compare-and-swap guard:

```bash
vps-edit replace-file app.py replacement.py --expect-sha256 HASH --dry-run
vps-edit replace-file app.py replacement.py --expect-sha256 HASH
```

`END` is inferred from the number of lines in `original.txt`. The original form remains supported:

```bash
vps-edit replace-lines app.py 40 46 replacement.txt --expect-old original.txt
```

Delete complete guarded lines:

```bash
vps-edit replace-lines app.py 40 --expect-old original.txt --delete
```

Insert with both a unique marker and an exact surrounding-context guard:

```bash
printf '%s\n' 'new setting' | \
  vps-edit insert-before config.ini '[server]' - --expect-context context.txt
```

Replace a line window around a unique marker. `-C 2` selects the marker line plus up to two lines on each side:

```bash
vps-edit replace-around app.py 'def handler' replacement.txt -C 2 \
  --expect-old original-window.txt
```

Review history and recover:

```bash
vps-edit log app.py -n 10
vps-edit restore app.py --dry-run
vps-edit restore app.py
```

Use an explicit `--index N` to restore an older record shown by the filtered log. A restore creates its own pre-restore backup and log record.

## Input semantics

- Replacement input can come from a file, `-`/`--stdin`, `--text`, or `--delete`.
- `--expect-old-text` is convenient for one line. Prefer `--expect-old FILE` for multiline blocks.
- `replace` deletes exact characters. Deleting text without its newline can leave a blank line.
- `replace-lines --delete` deletes complete selected lines.
- All text inputs inherit the target's LF, CRLF, or CR style. Line-based and whole-file edits also preserve whether the target ends with a newline.
- `replace-file` always requires `--expect-sha256`; `insert-*` requires exact surrounding context; `replace-around` requires the exact selected old window.
- Inserted text is otherwise preserved as supplied. The tool does not guess or trim blank lines.

## Validation

Before writing, `vps-edit` automatically checks:

| Suffix | Checker |
| --- | --- |
| `.py` | Python compile |
| `.js`, `.mjs`, `.cjs` | `node --check` |
| `.json` | Python JSON parser |
| `.sh`, `.bash` | `bash -n` |

Use `--check-command 'command {file}'` for another checker. The command runs in the target's directory and receives the candidate path through `{file}` and `VPS_EDIT_FILE`. A checker must not modify the candidate. Use `--no-check` only when another validation step is intentional.

These are single-file syntax checks. They do not replace project builds, tests, TypeScript checks, linters, migrations, or service health checks.

## Safety model

Successful edits follow this sequence:

1. Read and hash the original file.
2. Require the command's content guard and any supplied SHA-256; whole-file replacement always requires SHA-256.
3. Write a same-directory candidate with the target's mode and ownership.
4. Validate the candidate.
5. Lock the resolved target path and verify its bytes have not changed.
6. Create and hash a backup.
7. Verify the target again and commit with same-filesystem `os.replace`.
8. Append the before/after hashes and backup path to the edit log.

The replacement is atomically visible to other processes on normal local filesystems. This is not a crash-consistency or power-loss durability guarantee: files and parent directories are not `fsync`ed.

## Threat model and limits

`vps-edit` reduces accidental stale, ambiguous, or syntactically invalid edits. It is not a privilege boundary or sandbox.

- Anyone who can run it has the same file permissions as the invoking user.
- `--check-command` executes a shell command and must be treated as trusted input.
- Sensitive system paths and common credential filenames require `--yes`; this is a deliberate-action guard, not authorization.
- Only existing regular UTF-8 files are supported. New-file creation and binary editing are out of scope.
- Paths are resolved before editing, so a symbolic link's target is edited and the link itself is not preserved as the replaced object.
- Mode, owner, and group are copied to the candidate. ACLs, extended attributes, capabilities, SELinux labels, hard-link identity, and sparse layout are not guaranteed to survive replacement.
- Cooperative per-target locks serialize `vps-edit` processes. Byte checks detect most changes from non-cooperating writers, but there is an unavoidable race between the final check and `os.replace`; coordinate other writers when strict serialization is required.
- The edit log is appended after the atomic replacement. If logging fails at that point, the command exits nonzero and reports that the target changed plus the recovery backup path; inspect the target before retrying.
- Backups and logs may contain sensitive file contents and paths. State directories are `0700`; backup, lock, and log files are `0600`. Protect and prune them according to your retention policy.

## Development

```bash
python3 -m py_compile vps_edit.py
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

The test suite uses temporary target and state directories. It covers LF/CRLF and EOF behavior across exact, line, insertion, and whole-file edits; required guards; exact and relocated matches; context and ambiguity rejection; checker failures; SHA mismatch; private file and directory permissions; mode preservation; concurrent log appends; backups; and restore.

## Repository

Source, releases, and issue tracking: <https://github.com/niiaua/vps-edit>

## License

MIT. See [LICENSE](LICENSE).
