# Contributing

Keep changes focused on predictable edits, recovery, and a small audit surface. The runtime must remain a dependency-free Python file.

Before submitting a change:

```bash
python3 -m py_compile vps_edit.py
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Add tests for both the successful path and the failure invariant: rejected edits must leave the target bytes, backup count, and log unchanged. Changes to newline, matching, backup, locking, validation, or restore behavior should include a subprocess-level CLI test.

Do not weaken an existing guard silently. New bypasses must be explicit CLI flags and documented in the threat model.
