# vps-edit

`vps-edit` is a single-file Linux CLI for guarded edits to existing UTF-8 text files. It checks that the content you intended to edit is still present, validates a candidate file, creates a verified backup, and atomically replaces the target.

It is intended for shell automation, remote operators, and coding agents that need a smaller and more auditable write surface than a general-purpose editor.

## Strengths and trade-offs

### Strengths

- Guarded edits reduce stale-file and wrong-location changes by checking expected content, context, SHA-256, or the current file before writing.
- Every successful edit creates a verified backup and an audit record with before/after hashes, making recovery straightforward.
- Candidate files are validated before atomic replacement. Built-in checks cover Python, JavaScript, JSON, and shell syntax, with custom checks available.
- `apply-patch` validates all candidates before writing, creates one backup per changed file, and attempts rollback if a later replacement fails.
- It preserves LF/CRLF/CR style, EOF newline state, mode, owner, and group.
- It is lightweight: one Python script, no Python packages, services, or system-configuration changes.

### Trade-offs and limits

- It is more deliberate than `sed` or an interactive editor: callers must provide expected content, context, a hash, or an explicit selection.
- It targets existing UTF-8 text files, not binary files, arbitrary encodings, or AST-aware refactoring.
- Patch mode intentionally rejects file creation, deletion, renames, absolute paths, and paths escaping the selected directory.
- Multi-file patching is not a filesystem transaction. Replacements are atomic and rollback is attempted, but a severe system or filesystem failure can still leave partial results.
- Syntax checks do not replace project builds, linters, migrations, integration tests, or service-health checks.
- It is not a sandbox or privilege boundary. The caller keeps the same permissions, and `--check-command` runs trusted shell input.
- Atomic replacement may not preserve ACLs, extended attributes, capabilities, SELinux labels, hard-link identity, or sparse layout.

In short, `vps-edit` trades some editing speed and convenience for explicit guards, verified recovery points, auditability, and safer automation.

## Requirements

- Linux or another Unix with `fcntl.flock`
- Python 3.9 or newer
- Optional: Node.js for automatic JavaScript syntax checks

There are no Python package dependencies.

## Install

### One-command install

Install the pinned `v0.2.0` release system-wide:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.2.0/install.sh | sudo sh
vps-edit --version
```

The versioned installer downloads the matching `vps_edit.py`, verifies its embedded SHA-256, compiles it, and atomically installs it. It does not create a service or modify SSH, Nginx, or other system configuration.

Install for only the current user by omitting `sudo`:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.2.0/install.sh | sh
export PATH="$HOME/.local/bin:$PATH"
```

Upgrade, verify, or uninstall with the same pinned installer:

```bash
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.2.0/install.sh | sudo sh -s -- upgrade
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.2.0/install.sh | sudo sh -s -- verify
curl -fsSL https://raw.githubusercontent.com/niiaua/vps-edit/v0.2.0/install.sh | sudo sh -s -- uninstall --yes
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

For short multiline content, keep `--text` literal or explicitly decode common escapes with `--text-escaped`:

```bash
vps-edit replace app.py \
  --expect-old-text-escaped 'DEBUG = True\nTRACE = True' \
  --text-escaped 'DEBUG = False\nTRACE = False'
```

`--text` never interprets `\n`; this preserves compatibility and prevents accidental escape decoding. For larger blocks, files or stdin avoid shell quoting ambiguity:

```bash
vps-edit replace-lines app.py 40 replacement.txt --expect-old original.txt --dry-run
vps-edit replace-lines app.py 40 replacement.txt --expect-old original.txt
```

Replace an entire file using either an explicit compare-and-swap hash or the content read when the command starts:

```bash
vps-edit replace-file app.py replacement.py --expect-sha256 HASH
cat replacement.py | vps-edit replace-file app.py --current
```

`--current` removes the manual hashing step but still verifies that the target did not change while the candidate was prepared. Actual pipes and redirected regular files are read automatically; `/dev/null` is not treated as implicit replacement input.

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

Select repeated text explicitly instead of making the match unique by hand:

```bash
vps-edit replace app.jsx --expect-old-text 'className="card"' \
  --text 'className="panel"' --occurrence 2
vps-edit replace styles.css --expect-old-text 'color: red' \
  --text 'color: blue' --all
```

Use `--ignore-space` only when indentation or line wrapping is expected to differ. Exact matching remains the default.

Apply several JSX/CSS or multi-file changes in one command. Both common `*** Begin Patch` input and standard unified/git diff input are accepted:

```bash
cat changes.patch | vps-edit apply-patch -d /path/to/project --dry-run
cat changes.patch | vps-edit apply-patch -d /path/to/project

git diff -- src/App.jsx src/styles.css | \
  vps-edit apply-patch -d /path/to/project
```

All target files are parsed and candidate-validated before writing. Multiple hunks for one file produce one backup and one history record for that file. Existing UTF-8 files can be updated; patch-based creation, deletion, rename, absolute paths, and paths escaping `--directory` are rejected.

Review history and recover:

```bash
vps-edit log app.py -n 10
vps-edit restore app.py --dry-run
vps-edit restore app.py
```

Use an explicit `--index N` to restore an older record shown by the filtered log. A restore creates its own pre-restore backup and log record.

## Input semantics

- Replacement input can come from a file, `-`/`--stdin`, literal `--text`, escaped `--text-escaped`, or `--delete`. Actual pipes and redirected regular files are auto-detected where documented.
- `--text-escaped` and `--expect-old-text-escaped` interpret only `\n`, `\r`, `\t`, `\\`, and escaped quotes; other escape sequences are rejected. Unicode text is preserved.
- Repeated exact matches remain rejected by default. Use `--occurrence N` or `--all` to select them explicitly. `--ignore-space` makes whitespace runs equivalent only when requested.
- `--expect-old-text` is convenient for one line. Prefer `--expect-old FILE`, escaped text, or patch input for multiline blocks.
- `replace` deletes exact characters. Deleting text without its newline can leave a blank line.
- `replace-lines --delete` deletes complete selected lines.
- All text inputs inherit the target's LF, CRLF, or CR style. Line-based and whole-file edits also preserve whether the target ends with a newline.
- `replace-file` requires either `--expect-sha256` or `--current`; `insert-*` requires exact surrounding context; `replace-around` requires the exact selected old window.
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

The replacement is atomically visible to other processes on normal local filesystems. `apply-patch` validates every candidate first, locks targets in stable order, and creates one backup per changed file. Each file replacement is atomic, but the group is not a filesystem transaction; if a later replacement fails, the tool attempts to restore already replaced files from the new backups and reports any rollback failure. This is not a crash-consistency or power-loss durability guarantee: files and parent directories are not `fsync`ed.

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
