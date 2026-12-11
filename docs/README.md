# Narrare documentation

Where everything lives, and what each place is for.

## Using the application

- [User guide](user/guide.md) — first-run setup, the bookshelf, writing and
  continuation, Zen, providers, and the remaining surfaces.
- [Glossary](user/glossary.md) — the vocabulary the interface and the guide use.
- [Troubleshooting](user/troubleshooting.md) — startup, origins, keys,
  extensions, upgrades, and provider or embedding errors.
- [Reverse proxy and TLS](user/reverse-proxy.md) — TLS termination and
  authentication in front of Narrare, and the proxy origin to allow.
- [Import and export](user/import-export.md) — exporting a book from the
  shelf, and moving a project archive between instances over the API.
- [Installing Narrare](user/install.md) — the container, the database,
  upgrades and restore.
- [German user docs](user/de/install.md) and [French user docs](user/fr/install.md)
  — translations of the user pages in German and French.
- [Capability index](user/INDEX.md) — the app's surfaces, generated from the
  capability facts.
- [Screenshot collection](screenshots/README.md) — every capture of the running
  application, grouped by area.
- [Maintainer demo videos](demos/README.md) — reusable live-demo recipes and the
  guided videos rendered from them.
- [Feature inventory](features/INDEX.md) — every feature, and whether it exists yet.

## Where it is going

- [Roadmap](../ROADMAP.md) — where the product stands, what feature complete means,
  and the order in which the gaps close.

## Installing and running it

[Installing Narrare](user/install.md) is the installation path: the container,
the database, upgrades and restore. [TESTING.md](../TESTING.md) covers the test
layers, the gates and how to run each of them.

For a developer checkout, the [contributor quickstart](dev/QUICKSTART.md) goes
from a fresh clone to a running stack and points at the rule pages.

## Architecture

- [Constraints](_shared/CONSTRAINTS.md) — the nine standing rules, the shape of a
  capability, and the governance budget.
- [Architecture spec](superpowers/specs/2026-10-21-narrare-v2-architecture-design.md)
  — why the boundaries sit where they do.
- [Decisions](architecture/decisions/INDEX.md) — the choices that are expensive
  to reverse.
- [The GitHub surface](architecture/github.md) — workflows, the ruleset, the
  repository settings, and which signal is advisory.

## Security

- [Security policy](../SECURITY.md) — how to report a vulnerability privately,
  what is in scope, and what is not.
- [Dependency updates](architecture/github.md#dependabot) — how Dependabot,
  the nightly audit and the monthly tool-pin check fit together.

## The design record

`superpowers/` holds the dated plans, specs and reports of finished work
packages — read one only when a comment points at it. Its
[follow-ups page](superpowers/follow-ups.md) indexes the open bugs, enhancements and epics.

[`design/stitch/`](design/stitch/README.md) holds the exported Stitch design
drafts of the shell — 78 screens by area, the design system behind them, and
the project documents Stitch produced.

[`archive/`](archive/README.md) holds what a live document replaced: the v1
feature corpus today, with its user stories and old code paths. Read it for
history, never for rules.
