# Streaming Seams and the Canon Roster — Design Note

**Status:** Approved in conversation, 2026-11-29. **Type:** Design note for a behavior-preserving refactor, in the form of `docs/superpowers/specs/2026-11-09-complexity-seam-refactor-design.md`.

**Plan:** `2026-11-29-refactoring-seams.md`, beside this note. The two move together: this note to `docs/superpowers/specs/`, the plan to `docs/superpowers/plans/`.

## Intent

The next cut is the free chat with streaming and the prose sink (`ROADMAP.md:83-85`). It adds a fourth stream producer to the backend and a third stream consumer to the web. Today the tail of every stream — the deltas, one terminal frame, the deterministic close of the audited generator — is spelled three times in the routers, and the web's reading of that contract is spelled twice. Cutting each seam before the next copy exists is the purpose of Tasks 1 and 2. Beside them, one open follow-up (#922) names the scaffolding two canon pages still spell twice: Task 3.

This is not a cleanup wave. It is what remains of a review of every refactoring candidate against `main` and the roadmap: what has a present cost or a named trigger is cut, the rest is left alone with the trigger that would reopen it.

## Where `main` stands (`429802b54`, re-verified 2026-11-29)

| Candidate | Status | Consequence |
|---|---|---|
| Backend frame tail | Three copies: `chat/router.py:77-117`, `writing/router.py:97-140`, `prompts/router.py:243-278` | Task 1 |
| Web stream reading | Two consumers: `writing/web/workspace.ts:693-747`, `prompts/web/promptsQuery.ts:337-374` | Task 2 |
| Knowledge surface scaffolding | Twins: `LoreGraphPage.tsx:134-135,166-167,399-444`, `DossiersPage.tsx:74-82,97-116,131-160`; open follow-up #922 | Task 3 |
| Structured answer in the kernel | Done by W9: `app/kernel/llm/structured.py:85-139` | none |
| `chat/capability.yaml` without a surface | Done by W9 | none |
| E2E install boilerplate | Five byte-identical copies, no new suite since W9 | left alone; reopens with a sixth suite or the next change to the install sequence |
| Job-audit callbacks | `knowledge/jobs.py:363-386`, `:495-516` | left alone; reopens with contract 2.1 (`ROADMAP.md:114`) |
| Query invalidation seam, word-count SQL, entity roster reads | unchanged, no present cost | left alone |

## Goals

- The three seams exist once: `answer_events` in `app/kernel/llm/streaming.py`, `readAnswer` in `web/lib/api/sse.ts`, `useCanonRoster` in `app/capabilities/knowledge/web/`.
- Every existing test passes unchanged, except the assertions that close #742 and #740 on purpose.
- Routes, endpoints, frames, audit rows, log messages, terminal codes, query keys, catalog keys and the DOM are what they are today.
- No new gate, hook, script, registry or mandatory document (`docs/_shared/CONSTRAINTS.md:76-81`).

## Non-goals

Everything the status table leaves alone, and every large file that has no seam: `writing/service.py`, `WorkspacePage.tsx`, `BookSettings.tsx`, `web/lib/query.ts`, `kernel/db/migrate.py`.

## Anti-goals

- A frame, a log message, an audit row, a terminal code, a query key or a catalog key that differs from today's.
- A helper whose shape guesses the free chat beyond the contract the three producers share.
- A behavior bug fixed under a `refactor` commit. A move that reveals one stops and reports.

## Constraints

- One capability is one folder; a capability never imports another; shared code lives in `app/kernel/` or `web/lib/` (`docs/_shared/CONSTRAINTS.md:9-10`, `:50-52`).
- The different audit lifetimes stay different: `audited_stream` commits its own row (`app/kernel/llm/audit.py:171-198`), `record_call` never commits.
- The two pre-stream contracts on the web stay different: the continuation names a refusal by its status, the live test reads coded JSON faces with `Retry-After`.
- Commits in hidden types only, review before commit (`AGENTS.md:162-175`).

## Approach

**Backend tail — chosen: one kernel generator that a route hands to `FinalizingStreamingResponse`.** The finalizer chain stays one generator deep, so a reader walking away still closes the audited generator deterministically. Rejected: a decorator around the routes, which hides that they differ before the stream; a router-side `async for` over a shared generator, which does not close the inner generator on a walkaway and would leave the audit row to the loop's finalizer; leaving the copies for the free chat to copy again.

**Web reading — chosen: one shell function for the frame loop, the abort check and the terminal frame.** Pre-stream handling and payload parsing stay in the capabilities. Rejected: a function that also owns `fetch` and the pre-stream faces, because those contracts differ by design; a hook that owns state, because the ghost pill and the editor faces are different state machines.

**Knowledge roster — chosen: one capability-local hook owning load, filter, selection and retry.** Both pages compose it; no `@shell` lift, the shell owes nothing knowledge-shaped (#922). Rejected: a shared page layout, since the render bodies share nothing; one filter predicate for both pages, since the graph searches names and the dossiers names or bodies — the predicate is the page's and the hook takes it as an argument.

## One deliberate exception to the pure move

The prelude of a stream — chat's sources frame, the live test's context frame — sits inside the kernel generator's `try`, so its `finally` covers it. For chat nothing observable changes: the audited generator has not started there, and closing an unstarted generator runs nothing. For the live test it closes a gap the move would otherwise copy: today the context frame is yielded outside the `try` (`prompts/router.py:256`, the `try` begins at `:258`), so a reader who walks away as soon as that frame arrives leaves the already-primed audited stream to the loop's finalizer. With the helper the row is written before the close returns. Frames and rows are the same; only the moment of the row becomes deterministic. The plan pins it with two tests.

## Verification

- Per task: the moved code's own tests, then `just check`. The existing route, consumer and page tests are the behavior proof; new tests pin only what no test pinned.
- Branch `refactor/streaming-seams`: `CI=true just verify all` once, before the whole-branch review. `app/kernel` is a shared surface and pulls all seven suites.
- Branch `refactor/knowledge-canon-roster`: `CI=true just verify knowledge` once, before the Lane B review.
- One E2E stack at a time on the machine; the two full gates run one after another.

## Done criteria

- No public API, route, schema, generated file, i18n key or DOM node changed.
- All existing tests pass; the counts known before the move have not dropped.
- Both full gates ran once and are green; the reviews are green.
- #742, #740 and #922 are closed by their commits.

## Routing — owner decisions of 2026-11-29

- Tasks 1 and 2 cross `app/kernel` with three capability folders, which the letter of `AGENTS.md:116-124` makes Lane A. They run as **Lane A without a new E2E leg**: one implementer and one reviewer per task, one whole-branch review, one full gate. The existing legs of chat, writing and prompts are the proof — a refactor adds no reachability for a new leg to prove. This is the form of the 2026-11-09 complexity-seam refactor.
- Task 3 is Lane B: one capability folder, no surface (`AGENTS.md:110-124`), the Lane B loop (`AGENTS.md:130-143`).
- Scope: all three tasks, with the step that closes #742 and #740.
