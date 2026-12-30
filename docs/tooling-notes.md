# Local tooling notes

The workspace holds downloaded engineering collections (Superpowers, Graphify, RTK,
Context7 mirrors, UI-UX-Pro-Max, Spec-Kit, Task-Master and others). They were collected for
Claude Code and similar agents. They are **not** installed into this repository.

## What was verified

- Each collection is a normal Git checkout with Markdown instructions. Superpowers stores one
  `skills/<name>/SKILL.md` per skill. These files are readable and useful as reference text.
- Claude Code specific parts do not run in this environment: plugin manifests, hooks, slash
  commands, MCP server wiring and agent definitions. Nothing from these collections is executed
  here, and nothing is copied into the repository.
- No project-level `.agents/skills` directory exists in BlackCoat V2, so no local skill is
  auto-loaded. Freebuff's own account skills are used through its own skill mechanism.

## How the collections were used in this batch

- Engineering method: incremental batches, failing test first where practical, root-cause
  fixes (for example the React `currentTarget` bug found by a failing test).
- Verification: the repository's own commands (ruff, pytest, npm lint/typecheck/test/build)
  and a real browser through Freebuff's preview tools, not through any downloaded plugin.
- The PostgreSQL check is a repository script (`scripts/verify_postgres_migrations.py`), not a
  third-party tool.

## Rules for future sessions

1. Read a `SKILL.md` before using it; do not assume a Claude Code plugin works here.
2. Never run setup scripts from a downloaded collection.
3. Prefer the repository's own scripts and checks over new tooling.
4. Do not copy collection files into this repository; reference them from the workspace.
