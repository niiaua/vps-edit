# Security policy

Do not disclose a vulnerability in a public issue if it could cause unguarded writes, backup disclosure, command execution beyond documented `--check-command` behavior, or unsafe restore behavior.

Use the repository's GitHub private vulnerability reporting form when it is available. If it is unavailable, open a public issue asking the maintainer to establish private contact, without including vulnerability details. Include the affected version, operating system, command, expected behavior, observed behavior, and a minimal reproducer in the private report.

Security fixes should include a regression test proving that the rejected operation leaves the target, backups, and log unchanged.
