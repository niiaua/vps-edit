# Changelog

## 0.2.0 - 2026-07-26

- Added `apply-patch` for common `*** Begin Patch`, standard unified diff, and common `git diff` update patches.
- Multiple hunks for the same file now share one candidate validation, backup, and history record.
- Multi-file patches validate every candidate before writing, lock targets in stable order, and attempt rollback if a later replacement fails.
- Added automatic real-pipe/redirect input for replacement and patch workflows without treating `/dev/null` as implicit content.
- Added explicit `--text-escaped` and `--expect-old-text-escaped` for safe multiline escapes while keeping `--text` literal.
- Added `replace --occurrence N`, `--all`, and opt-in `--ignore-space` for repeated or formatting-drifted text.
- Added `replace-file --current` to avoid manual SHA-256 calculation while retaining the commit-time unchanged check.
- Patch paths are confined to `--directory`; creation, deletion, rename, absolute paths, path escape, malformed hunk counts, and ambiguous contexts are rejected.
- Added tests for JSX/CSS-like patch content, missing EOF newlines, Unicode escapes, repeated matches, path escape, and all-candidates-before-write behavior.

## 0.1.0 - 2026-07-25

- Guarded exact, line-range, marker-window, and insertion edits.
- Optional SHA-256 compare-and-swap guard, required for whole-file replacement.
- Required content guards for exact, line-range, marker-window, and insertion edits.
- Unique relocation for line blocks after line-number drift.
- Explicit deletion, inline text, file, and stdin input modes, including guarded whole-file replacement.
- LF, CRLF, CR, and EOF-newline behavior is preserved across edit modes.
- Automatic Python, JavaScript, JSON, and shell candidate checks.
- Verified backups, private JSONL history, dry runs, and restore.
- Same-directory candidates, per-target locks, and atomic replacement.
- XDG-compatible state with environment overrides.
- State directories are `0700`; backup, lock, and log files are `0600`.
- Candidate setup failures remove temporary files; target mode bits are restored after ownership.
- Tests cover guarded rejection paths, newline edge cases, concurrent log appends, and restore.
- Version-pinned installer with SHA-256 verification, upgrade, verification, and uninstall actions.
