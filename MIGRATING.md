# Migrating existing installations

The public version stores state in `$XDG_STATE_HOME/vps-edit` by default. If an older private installation used `~/.vps-ops`, preserve access to its edit history by exporting the old state directory before running `log` or `restore`:

```bash
export VPS_EDIT_HOME="$HOME/.vps-ops"
vps-edit log
```

Put the export in the shell or service environment before replacing the old executable. Verify `vps-edit log` and run a restore dry-run before removing any old files.

Backups already recorded in JSONL logs keep their absolute paths. Moving the backup files separately breaks those restore records.


## Upgrading from 0.1.0 to 0.2.0

Existing commands keep their strict defaults. `--text` is still literal and does not decode `\n`. Use the new `--text-escaped` option only when escape decoding is intended.

Whole-file replacement still requires an explicit guard, but it may now be either `--expect-sha256 HASH` or `--current`. The latter protects against changes made after the command reads the target without requiring a separately calculated hash.

`apply-patch` updates existing UTF-8 files only. It does not create, delete, or rename files. Multi-file patches are validated before writing and are atomic per file, not a cross-file filesystem transaction.
