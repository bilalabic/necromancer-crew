# Security policy

## Reporting a vulnerability

Please report security problems privately, not in a public issue.

Use [GitHub private vulnerability reporting](https://github.com/bilalabic/necromancer-crew/security/advisories/new) for this repository. Include what you found, the steps to reproduce it, and the commit you tested. You will get an answer within a week.

## What counts

- A way to get past the `necro-guard` hook: reading or writing a real `.env` file, or a force push, that the hook should deny.
- An install or sync script that overwrites or deletes a file it did not write.
- A token or key committed to this repository.

## What does not

- A push started by a program whose command line does not show it. The README states that the guard is friction against two accidents, not a sandbox.
- Findings in the third-party skills, which stay byte-identical to upstream. Report those to their authors.