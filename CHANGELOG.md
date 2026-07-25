# Changelog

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
