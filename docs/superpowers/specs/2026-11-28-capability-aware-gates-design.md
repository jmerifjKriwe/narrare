# Capability-aware gates and an attach-safe chat E2E

**Status:** approved by the product owner on 2026-11-28. Change 2 of the
proportional development-path work; depends on Change 1, merged in PR #1048.

## Goal

Make E2E selection distinguish a known capability from a capability that owns a
browser suite, make attached runs serial, restore a real release-browser gate
with one attach-safe chat app test, and remove the worker/coverage/timing
documentation drift around those decisions.

## Non-goals

- No new product route, API endpoint, schema, migration, chat screen, message
  table, fake provider, or worker environment variable.
- No revival of the removed `/chat` UI.
- No second full verification after review fixes; the full gate runs once
  before the first review, then only covering tests.

## Resolver contract

- A capability is known when `app/capabilities/<name>/capability.yaml` exists.
- A known capability with `app/capabilities/<name>/e2e/` owes that suite.
- A known capability without `e2e/` owes the `settings` smoke suite so shared
  startup stays covered; if no smoke suite exists, it fails open to every suite.
- `--all`, `--paths all`, `--json --all`, and the nightly matrix name only
  suite-owning capabilities.
- An unknown changed path still owes every suite (fail-open), including an
  unknown capability directory.
- An explicit unknown scope such as `--paths chatt` is a usage error: exit 2 with
  argparse usage on stderr.
- `web/scripts/**` and `web/lib/test/**` are narrow tooling exceptions checked
  before the shared `web/` surface. Alone they owe nothing; beside a shared web
  path the shared surface wins and every suite is owed.
- `app/kernel/testing/**` remains shared through `app/kernel/`.

### Interfaces

- `known_capabilities() -> set[str]`
- `suite_capabilities(known: set[str] | None = None) -> set[str]`
- `resolve(paths, *, known=None, suites=None, release=False) -> Resolution`
- `TOOLING: tuple[str, ...] = ("web/scripts/", "web/lib/test/")`

When `known` is supplied without `suites`, preserve the older mapping-test
contract by treating it as the suite set. The CLI always passes both explicitly.

## Attached E2E contract

- `just test-e2e` sets `workers=0` whenever `NARRE_E2E_ATTACH` is non-empty,
  regardless of the second argument or memory heuristic.
- Without attach, preserve current behavior: explicit second argument, else the
  memory-based one/two-worker heuristic.
- There is no `NARRE_E2E_WORKERS` variable. `_e2e.yml` passes `2` as the recipe's
  second argument and removes the ignored environment entry.

## Chat app E2E

Files:

- `app/capabilities/chat/e2e/__init__.py`
- `app/capabilities/chat/e2e/conftest.py`
- `app/capabilities/chat/e2e/test_chat_e2e.py`

One test:

```text
test_the_image_shell_retrieves_and_streams_a_sourced_answer
```

Markers: `pytest.mark.e2e`, `pytest.mark.timeout(120)`.

### Fixtures

- `DATABASE = testsupport.test_database()`.
- `stack()` calls `acquire_stack("chat", database=DATABASE, seed_user=ATTACH)`.
- Attach: return the stack unchanged; no reset, no API/Vite spawn, no stop/start.
- Spawn: one `reset(DATABASE)`, then `POST /api/setup` with exactly
  `{"novel_title": "Das Chat-Buch"}` and expect 201.

### Assertions

1. Browser loads `WEB_URL`; `#root` and `main#main` are visible; no `pageerror`.
2. Attach only: served HTML contains `/assets/` and not `/main.tsx`.
3. `/openapi.json` returns 200 JSON.
4. `alembic_version` equals `head_revision()`.
5. `/api/settings/driver` equals `{"kind": "fake"}`.
6. Upload one unique Markdown passage through `POST /api/knowledge/documents`.
   The 201 `DocumentRead` response has exactly `id`, `title`, `created_at`,
   `byte_size`, `chunk_count`; assert title, byte size and one chunk.
7. Assert the `documents` row and its `chunks` row, including the passage text.
8. Call `/api/chat/ask` from the browser with `page.evaluate` and async `fetch`,
   body exactly `{"question": question}`. Require status 200 and
   `text/event-stream`.
9. Parse SSE `data:` frames. The first frame's source list includes the uploaded
   `chunk_id`, `document_title`, and passage text; existing attached sources are
   allowed. At least two `delta` frames concatenate to the first returned
   source's text. `event: done` is present; `event: error` is absent.
10. The newest `llm_calls` row for `chat.ask` is `ok` and its `response_text`
    equals that first returned source text. The audit commit is synchronous
    before `DONE_FRAME`, so no polling is needed after the complete response body.
11. No new `pageerror`; `assert_accessible(page)` passes.

Persistence means the existing `llm_calls` audit row plus `documents`/`chunks`.
No chat transcript table is added.

## Container startup

`container-e2e` keeps `just test-e2e chat`. The image starts with the existing
configuration keys:

- `NARRE_LLM_PROVIDER=fake`
- `NARRE_EMBEDDING_PROVIDER=fake`

Existing database, secret, keyring and update-check settings remain. Evidence
captures `providers llm=fake embedding=fake` from the startup log.

## Documentation drift

- PRs keep the actual coverage run required by Sonar; correct the comments that
  claim otherwise.
- Remove stale suite counts and historical per-suite timings.
- Document seven suites after this change:
  `chat`, `knowledge`, `planning`, `prompts`, `settings`, `setup`, `writing`.
- Document chat as a backend capability with an app-level shell/API/DB/retrieval/
  streaming E2E, not a chat screen.
- Document attached runs as serial and worker selection as second argument or
  memory heuristic.

## Delivery and review

- Work starts in a clean isolated worktree from merged `narrare/main`.
- One atomic hidden `ci(gates)` commit contains spec, plan, resolver, tests,
  justfile, workflows, docs and chat suite.
- Before first review: `just verify all`, a real image attach run, actionlint and
  YAML parsing.
- First review pins Tree A. One consolidated fix round produces Tree B and runs
  only covering tests. One scoped re-review reads only A→B.
- Reviewer is read-only and returns text; the coordinator records it.
- Evidence lives under `.superpowers/sdd/2026-11-28-capability-aware-gates/` and
  is not committed.
- Commit only after the scoped re-review is green. No force push; leave the PR
  for the owner.

## Acceptance

- Resolver tests cover known suite-less capabilities, explicit unknown scopes,
  tooling exceptions, shared-web precedence and fail-open unknown paths.
- Chat is discovered as the seventh suite.
- Spawn chat E2E and normal `just test-e2e chat` pass.
- Attached chat E2E passes with `-n 0`, fake providers and no reset/spawn.
- `just verify all`, actionlint and YAML parsing pass before review.
- No stale worker, coverage, timing or six-suite claims remain in the edited
  documentation.
