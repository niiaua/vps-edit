# Migrating existing installations

The public version stores state in `$XDG_STATE_HOME/vps-edit` by default. If an older private installation used `~/.vps-ops`, preserve access to its edit history by exporting the old state directory before running `log` or `restore`:

```bash
export VPS_EDIT_HOME="$HOME/.vps-ops"
vps-edit log
```

Put the export in the shell or service environment before replacing the old executable. Verify `vps-edit log` and run a restore dry-run before removing any old files.

Backups already recorded in JSONL logs keep their absolute paths. Moving the backup files separately breaks those restore records.
