# Contributor quickstart

From a fresh clone to a running stack, and to the pages that own the rules. The
rule files linked below are authoritative; this page only points at them.

## Orientation

- [AGENTS.md](../../AGENTS.md) — the dispatch rules, the lanes, issue taxonomy and
  Git.
- [docs/_shared/CONSTRAINTS.md](../_shared/CONSTRAINTS.md) — the five standing
  rules and the shape of a capability.
- [CONTRIBUTING.md](../../CONTRIBUTING.md) — setup, branch model, commits, PR
  process, schema changes and i18n.
- [TESTING.md](../../TESTING.md) — the test layers and the gates.

## Run it

```bash
just dev-setup
just dev
```

`just dev-setup` prepares the Python environment, the web dependencies, the git
hooks, the Postgres services and the schema. `just dev` serves the API on :8000
and the web app on :3100; open <http://localhost:3100>.

## Daily gates

```bash
just check              # lint and types
just test-file <path>   # one test file or node
just verify             # the suites the change touches
```

`just verify all` runs everything, and `just --list` is the whole command
surface.

## Where the rest is

- **Schema changes** — see
  [Changing the Schema](../../CONTRIBUTING.md#changing-the-schema)
- **i18n** — see
  [Internationalization](../../CONTRIBUTING.md#internationalization-i18n)
- **Screenshots** — see [docs/screenshots/README.md](../screenshots/README.md)
  and [Before You PR](../../CONTRIBUTING.md#before-you-pr)
- **Merge drivers** — see
  [Git merge drivers](../../CONTRIBUTING.md#git-merge-drivers)
- **Issues and epics** — [AGENTS.md: Issues](../../AGENTS.md#issues) and
  [docs/superpowers/follow-ups.md](../superpowers/follow-ups.md)
- **Lanes** — [AGENTS.md: Frontend & UI](../../AGENTS.md#frontend--ui)
- **Git and commits** — [AGENTS.md: Git](../../AGENTS.md#git)
