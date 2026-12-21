# Contributing to Narrare

Thanks for your interest in contributing! **Narrare** is an AI-powered creative
writing environment — local-first, fully customizable, and MIT-licensed. We
welcome contributions of all kinds: bug reports, features, documentation, and
more.

## Getting Started

Requirements and setup commands — Owner:
[docs/dev/QUICKSTART.md#requirements](docs/dev/QUICKSTART.md#requirements) and
[docs/dev/QUICKSTART.md#run-it](docs/dev/QUICKSTART.md#run-it): copy
`.env.example` to `.env`, then `just dev-setup` and `just dev`, and open
<http://localhost:3100>.

## Branch Model

- All work happens on **feature branches** created from `main`.
- Branch naming uses a prefix followed by a short description:
  `feat/`, `fix/`, `chore/`, `docs/`, `refactor/`, `test/`
  (e.g. `feat/kb-versioning`, `fix/login-timeout`).
- Keep branches focused — one logical change per branch makes review faster.

**Merging:** a pull request whose branch meets the commit standard —
conventional commits, green at every commit — is merged with a **merge
commit**: the commits land on `main` unchanged, commit references stay
valid, and release-please sees every conventional commit. A pull request
that does not meet the standard (typical for drive-by contributions) is
**squashed**, with a conventional-commit title that becomes the changelog
entry. Auto-merge is off: a green PR waits for a human to merge it. Direct pushes to
`main` are fine for documentation-only changes (`*.md`), and the
`Screenshots` and `Demo videos` workflows push their generated assets
directly (see [Before You PR](#before-you-pr)). Everything else goes through
a pull request, because only CI runs the E2E and the web build before the
merge.

## Conventional Commits

Every commit message follows the [Conventional Commits](https://www.conventionalcommits.org/)
format:

```
feat(core): add prompt cascade resolution

User-visible: Prompt cascades can be resolved per project.

fix(api): resolve session timeout on idle

User-visible: An idle session no longer times out mid-save.

docs: update deployment guide

User-visible: The deployment guide names the container ports.

chore(deps): bump ruff to 0.15
```

The type drives the auto-generated changelog and semantic versioning. The types
that land in the release notes — `feat`, `fix`, `perf` and `docs` — must state
what a user can now do or read: a real `User-visible:` line in the commit body.
The commit-message hook refuses a missing line and a placeholder value (`none`,
`n/a`, `-`, `nothing`, `tbd`); whether a sentence is honest stays review's call.

Work no user can observe — including internal production code, tooling, CI,
tests, dependencies, plans, specs, issue tracking and process — uses a hidden type:
`chore`, `refactor`, `test`, `ci`, `build` or `style`. A development document is
`chore(docs): …`; only documentation a user reads is `docs: …`. The same rule
applies to scopes that name development work (`ci`, `tooling`, `tests`, `e2e`,
`gates`, `repo`, `deps`, `hooks`, `plan`, `process`, `epics`): they belong
under a hidden type even when the change is a feature or a fix to that tooling.

The scope convention lives in [`AGENTS.md`](AGENTS.md) and is checked in review.

## Internationalization (i18n)

The normative i18n rules are rule 5 — Owner:
[docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules).
This section is the practice for meeting it. The generator merges the shell's
and shared text in `i18n/<code>.json` and a capability's own text in
`app/capabilities/<id>/web/i18n/<code>.json` into
`web/lib/generated/catalogs.ts` for the source language and into one lazy module
per other language under `web/lib/generated/catalogs/`, which the shell loads
when that language is first read. For example, `settings.*` lives in the
settings capability even though the shell's bar renders it.

- **Prefix keys with their feature namespace**, not the capability id:
  `novels.heading`, `settings.language`, `knowledge.type.character`. The file
  path carries capability ownership; the key keeps the feature readable.
- **Sort keys alphabetically** (rule 5 — Owner:
  [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules))
  in every catalog file. The generator refuses an unsorted file, so a new key
  lands where it belongs instead of at the end.
- **Write a branch for every plural and ordinal category its language has**
  (rule 5 — Owner:
  [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules)).
  For a message with `{count, plural, …}` or `{rank, selectordinal, …}`,
  `Intl.PluralRules("<code>")` reports the categories the language
  distinguishes — `{type: "ordinal"}` for `selectordinal` — and the message
  writes a branch for each. A lone `many` may be left out where the language's
  complete set is exactly `one/many/other`: `many` there means the copy for
  large numbers, which the message does not need, not that French could never
  need one. `other` remains the runtime fallback. `web/lib/catalogRules.test.ts`
  refuses a message that skips a required category and names the language, key
  and category.
- **Watch ICU quoting.** A lone `'` starts a quoted literal: `'{name}'` prints
  the braces, not the value. Use typographic quotes in prose or escape them.
- **Name languages in their own words** via `locale.name` (Deutsch, Français,
  English); the switcher shows the endonym whatever the app currently speaks.
- **Never hardcode a locale list** (rule 5 — Owner:
  [docs/_shared/CONSTRAINTS.md#the-nine-rules](docs/_shared/CONSTRAINTS.md#the-nine-rules)).
  The languages and their display order come from `i18n/registry/locales.json`.
  The generator refuses a registry entry
  without a catalog and a catalog without an entry, and writes the list into
  the generated views on the next `just generate`.
- **Format through `web/lib/format.ts`.** `formatDate`, `formatNumber` and
  `formattingLocale` keep the chosen language and take the browser's regional
  variant when it agrees (`de` + `de-AT` → `de-AT`). Do not call
  `toLocaleString` with a hand-written locale.
- **Formal variants are sparse.** A string whose formal wording differs lives
  in `i18n/overlays/formality/<code>.json`; a key absent there falls through
  to the base catalog. English has no overlay, and there is no de/fr key
  parity: French already speaks the neutral register in its base.

Adding a language means one line in `i18n/registry/locales.json`, one central
catalog plus one file per capability that owns keys, then `just generate`.
Translating all keys is the work; registering the language is not.

## Changing the Schema

The models — `app/kernel/contracts/models.py`, `app/kernel/jobs/models.py`,
`app/kernel/llm/models.py`, `app/kernel/prompts/models.py`, and a capability's
`models.py` when that capability owns tables, all registered on the `Base` in
`app/kernel/db/base.py` — are the single declaration of the schema, and
the migration history is how a model change reaches a database that already
holds data (the decision:
[ADR-103](docs/architecture/decisions/ADR-103-schema-migrations.md)). A schema
change ships as two files in **one commit** — the model change and its revision:

1. **Change the models.**
2. **Draft the revision:** `just db-revision "add chapters.word_count"`.
3. **Read the draft — it is a draft, not the change.** Autogenerate cannot know
   your intent, so fix what it gets wrong:
   - a rename arrives as a drop plus an add — make it `op.alter_column` with
     `new_column_name` (plus whatever data move it needs);
   - a partial index needs its `postgresql_where`;
   - a `Vector()` column renders as `pgvector.sqlalchemy.Vector()` — the
     revision template already imports it;
   - a downgrade ships without a body: the pre-migration dump is the way
     back (design D6, ADR-103) — raise, like the baseline's `downgrade()`;
   - data moves (backfills, re-embeddings, rebuilds) are jobs, never revisions.
4. **Run the migration tests:** `just test-file app/kernel/db/tests/test_migrations.py`.
   They prove that upgrading an empty
   database to head equals the models, that the 0.2.0 snapshot bootstraps
   with its prose intact, and that drifted or ahead databases are
   refused at startup. Operator note: the first bootstrap of an
   unversioned database — one with tables but no history — needs
   `CREATE DATABASE` (and extension rights) on the *server*, not just on
   its own database: the comparison replays the baseline revision on a
   scratch database beside it, and without that right the bootstrap
   refuses with the way out (grant the right, or `alembic stamp`).
5. **Refresh the release snapshot at release time:** create a scratch database
   (`ensure_database` in `app/kernel/db/testsupport.py`), bring it to head with
   `NARRE_DATABASE_URL=<scratch-url> just db-init`, then `pg_dump
   --schema-only --no-owner --no-privileges` it into
   `app/kernel/db/tests/fixtures/schema_<version>.sql` and strip the
   `CREATE EXTENSION` lines and pg_dump's
   `\restrict`/`\unrestrict` guards (the mechanics are documented where the
   snapshot is loaded). From the release after 0.2.0 the snapshot carries the
   `alembic_version` row: schema-only `pg_dump` never emits data, so after
   dumping (leaving the table in place) append the row by hand —
   `INSERT INTO public.alembic_version (version_num) VALUES ('<release head
   revision>');` — so the next release's gate exercises the versioned replay
   (the recorded revision, upgraded) directly instead of the 0.2.0 fixture's
   baseline stamp.
   `pg_dump` comes from `postgresql-client-17` (the container image ships 18
   for backups) — see [Getting Started](#getting-started).
6. **Commit both files together** — the commit message states *why* the
   schema changed; one that does not is a review finding.

## Before You PR

Before requesting review, follow the
[targeted local workflow](TESTING.md#local-feedback), including the E2E proof
the change owes. Run that proof path bounded: `just test-e2e-local <node>…`
under its five-minute budget (with `NARRE_E2E_ATTACH` set it refuses with exit
2; the attached workflow uses `just test-e2e-file <node>`). Name the exact
paths you ran in the PR's Verification table and mark partial or not-run
results as such; after a timeout a standalone targeted green run may resolve
an open mandatory path,
but it is not a green full suite. `just verify affected` remains the explicit
full local choice. Use a pull request for product code and test infrastructure
changes. Required PR checks cover the full Python and web suites, the build,
and the affected E2E suites on code PRs. Maintainers may push documentation-only
changes directly, because the push workflow on `main` does not run browser
E2E. A change is documentation-only when
`python3 scripts/affected.py --docs-only --worktree` prints `true`; a Markdown
file elsewhere in the tree does not count.

Git hooks are installed by `just dev-setup`. On commit they scan staged changes
for secrets and check the message. Python files trigger Ruff and Python type
checks; web and locale files trigger a web typecheck and affected web tests.
On push, `uv-lock` always checks the lockfile;
`pyright-full` runs when the push touches Python or dependency files. A feature
branch push without a PR does not run CI. Bypassing a hook (`--no-verify`) is
forbidden. A new hook type reaches an existing clone through
`pre-commit install --install-hooks` once.

**The README's images.** On a fresh checkout, `uv run playwright install chromium`
once — `just dev-setup` installs the Python package, not the browser itself. Then
`just screenshots` boots the same stack the E2E suites use, loads the bundled
demo novel, captures every master frame listed in
`scripts/screenshot_manifest.py` into `assets/screenshots/`, and regenerates the
collection index at [docs/screenshots/README.md](docs/screenshots/README.md). Run
it when a surface a frame shows has changed: the asset tests pin the image paths,
captions and dimensions, but they cannot prove the pixels still show the current UI.
Two captures produce identical bytes here. Fonts are bundled under
`web/public/fonts` — the UI sans, the brand serif and IBM Plex Mono — and the ⌘
mark is an SVG, so a capture does not read the machine's font packages. Whether a
runner renders the same bytes is what the `Screenshots` workflow answers: it
regenerates the masters and commits the changed frames straight to `main`; a
run whose frames are unchanged pushes at most the empty
`Captured-from`-advancing commit (the capture base moved, no byte did).

The same recipe runs as the `Screenshots` workflow. Every push to `main` starts
its short `decide` job, which skips capture unless a UI-relevant path changed
(`web/` or `app/capabilities/*/web/` — except the files under those prefixes
that cannot change a frame: test and spec files, the `web/lib/test/` helpers,
typecheck-only config and non-English catalogs — `i18n/en.json`,
`scripts/screenshots.py` or `scripts/screenshot_manifest.py`) or a commit
footer overrides the decision. The decide range widens to the last successful
run of this workflow when that commit is an ancestor of the pushed commit, so
a UI change in a push displaced by a newer queued push still triggers capture.
A change to a path a frame shows recaptures only that frame's shot or shots; a
shared or unmapped UI path recaptures every frame, and the index is always
complete.
Manual dispatch and the Sunday schedule (`0 6 * * 0`) always capture every
frame from `main`: a dispatch from a feature branch still checks out `main`,
so the commit carries only frames and the index captured against `main`,
never feature-branch commits. A push instead captures the commit that
triggered it — the commit the decide job selected shots against — so a
newer `main` commit that renames or removes a shot cannot break that
selection; the run log notes the captured commit alongside the triggering
event, ref and commit. When a run changes a frame or the index, the job
commits them straight to `main` with `scripts/media_push.py`: no pull
request is opened and nothing waits for a merge, because the payload is
generated, deterministic output with no review value — the images are
deliberately reviewed nowhere. The helper stamps the capture commit as a
`Captured-from` trailer, fetches `main`, refuses to overwrite a newer
capture (main's last commit touching those paths wins, and the run ends with
a notice instead of pushing), rebases onto `main`, and retries up to three
times when `main` moved; it never force-pushes. The workflow is
advisory and never a required check. The footer `Screenshots: regenerate`
forces a run; `Screenshots: skip` suppresses one
unless a UI path changed too. Footers are read from the pushed commits, never
from a merge commit's generated body, so a pull request title cannot trigger a
capture. The workspace frames show the AI Assistant dock as not yet
available; that is the real UI and stays visible in the captures — never
crop it out to imply a feature the app does not have.

**The demo films.** `just demo-video` captures and renders one recipe from
`docs/demos/` into `assets/video/`; it boots the same real stack as the
screenshots and needs system `ffmpeg` 5 or newer for alignment and the
review sheets. The same recipe
set runs as the `Demo videos` workflow, advisory like `Screenshots` and never
a required check. Films regenerate only on request: a manual dispatch always
renders every shipped film, and a push to `main` renders only when one of its
non-merge commits carries the `Demo videos: regenerate` footer — the decide
job (`scripts/demo_video_decide.py`) scans the pushed commit messages for
that footer, never a merge commit's generated body. A commit that changes
what a film shows (the recipes in `docs/demos/` name the filmed surfaces)
should carry the footer; without it the films stay as committed, so a push
that touches only film paths — including the direct media commit that lands
the films themselves — renders nothing. Each recipe renders in its own matrix
job; the publish job collects the films and commits them straight to `main`
the same way the screenshots do — no pull request, and no review before they
land: the films are deliberately reviewed nowhere. The
`demo-sheets-<recipe>` artifacts (and the timing tables in the render logs)
are how to inspect a film after the fact, and how to review a manual
`just demo-video` run before you commit its output.

**What runs on every commit:** The secret scan (`scripts/check_secrets.py
--staged`) checks the staged blobs against `.gitleaks.toml` and blocks the
commit. CI scans the push and PR range (`gitleaks-action` in `_lint.yml`), and
`python3 scripts/check_secrets.py` scans the whole history. A few documented
example keys from old v1 docs (present only in the git history) are allowlisted
in `.gitleaks.toml`; the allowlist must stay as long as a scan reads the
history.

## PR Process

1. Push your feature branch and open a Pull Request against `main`. Title it as the
   sentence the change deserves — plain language, not a commit subject: the title is
   deliberately **not** conventional. GitHub writes it into the merge commit's body,
   and release-please would parse a conventional title there as a second change.
   `Phase 0`, `Wave 1`, task ids and internal programme names say how the work was
   planned, not what it does; they belong to the plan, and at most to the body as a
   reference.
2. Fill in the PR template (`.github/PULL_REQUEST_TEMPLATE.md`). For UI or
   AI-touching changes, complete the **UX review** section; delete it otherwise.
3. **PR checklist:**
   - [ ] `just check` passes (lint + types)
   - [ ] Tests pass (`just test`, `just test-frontend`) and the capability E2E
     proof ran (`just test-e2e-local <node>…`; partial or not-run paths named)
   - [ ] Conventional commit, and a real `User-visible:` line for `feat`, `fix`,
     `perf` and `docs` (development-only work uses a hidden type)
   - [ ] No bypass of the hooks was used for any commit
4. CI runs on every PR and on every push to `main`: lint and types, the
   integration tests and the web build. A push that touches only `assets/**`
   and `docs/screenshots/**` is the one exception — `ci.yml` and
   `release-please.yml` ignore those paths on `push: main`, so a media commit
   runs neither. The E2E runs on the PR — in parallel
   per capability behind one `e2e` check, for the capabilities the change
   touches: all of them when a shared surface moved (`SHARED` in
   `scripts/affected.py` names the set); the `settings` smoke for a CI-only
   change, none of them for a documentation-only change. A push to `main`
   owes no E2E: what it merges is the tree the PR tested, and a direct push
   is covered by the nightly, which tests everything but only when `main`
   moved since the last one. Coverage is measured on `main`.
   There is no bypass.
5. Address review feedback with new commits.

## Git merge drivers

This repository ships merge drivers for JSON catalogs and generated files.
Configure them once per clone:

```bash
git config merge.narrare-json.name "Narrare JSON merge"
git config merge.narrare-json.driver "uv run python scripts/merge_json.py --base %O --ours %A --theirs %B"
git config merge.narrare-generated.name "Narrare generated merge"
git config merge.narrare-generated.driver "uv run python scripts/merge_json.py --generated --path %P --base %O --ours %A --theirs %B"
```

The generated driver rebuilds the capability views and `openapi.json`
in-process. `web/lib/api/schema.d.ts` is produced by the Node
`openapi-typesafe` step and stays manual: after a merge that touches it, run
`just generate`.

## Code of Conduct

This project follows the
[Contributor Covenant 2.1](https://www.contributor-covenant.org/version/2/1/code_of_conduct/).
By participating in this project you agree to uphold its terms. Please be
respectful and constructive.

## Need Help?

- **The nine standing rules:** [`docs/_shared/CONSTRAINTS.md`](docs/_shared/CONSTRAINTS.md)
- **Structure and boundaries:** the
  [v2 architecture spec](docs/superpowers/specs/2026-10-21-narrare-v2-architecture-design.md)
  — §14 records where the built system is simpler than it describes
- **Architecture decisions:** [`docs/architecture/decisions/`](docs/architecture/decisions/)
- **Where the product stands:** [`ROADMAP.md`](ROADMAP.md) for the order, and
  [`docs/features/INDEX.md`](docs/features/INDEX.md) for every feature's state
- **Product history of the v1 era:** [`docs/archive/v1/features/`](docs/archive/v1/features/)
  (kept as an archive; v2 capability documentation is generated, not migrated)
- **AI-assisted development:** [`AGENTS.md`](AGENTS.md) documents the agent
  layer and the conventions for working with AI coding tools on this project.

Happy writing! 🚀
