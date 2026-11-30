# Writing Continuation Demo Package Design

## Intent

Add a second reusable maintainer demo-video package that records the real writing continuation flow in Narrare. It complements the entity-interview package with a distinct writing capability and produces an English, guided documentation video.

## Goals

- Add `scripts/demo_video/packages/writing_continuation.py` and `docs/demos/writing-continuation.json`.
- Record chapter 1, “Ghost in the Machine”, from the canonical `dead-signal` demo in a fresh per-run database.
- Show the real sequence: open scene, request continuation, inspect the ghost proposal, accept it with Tab, wait for autosave.
- Keep the English UI and streamed proposal coherent through a deterministic provider-boundary stand-in.
- Return no promotion suggestions; continuation creates no entity or relation.

## Non-goals

- No product UI, API, schema, or prompt-template changes.
- No voice-over, localized rendered videos, or changes to the existing entity-interview package.
- No automatic acceptance or canonical-demo mutation.

## Constraints

- Real browser, API and Postgres; only the LLM provider boundary is deterministic.
- Every capture uses the CLI's isolated database and leaves `dead-signal` unchanged.
- The package follows the existing `CapturePackage -> Clip -> Chapter/Focus` contract.
- Use condition-based waits for streaming and autosave, never fixed sleeps for completion.

## Approaches considered

1. **Use the existing fake continuation unchanged.** It streams fixed German prose into the English demo. Rejected because the delivered video would mix languages.
2. **Add a narrow deterministic English continuation branch.** The package sends the natural instruction `Continue in English with a relay beneath the station.`; the fake recognizes that exact stand-in instruction and streams `Somewhere behind the console a relay clicked, once.` Existing German and generic continuation behavior stays unchanged. Chosen because it is deterministic, honest at the provider boundary and requires no product change.
3. **Introduce a vendor-backed demo provider.** Rejected as broader than needed and inconsistent with the CLI's fake-only capture contract.

## Package shape

- API preflight discovers the chapter by stable title and its single scene by position; it refuses a missing scene or a body already containing the demo continuation.
- The page selects the chapter explicitly, starts continuation, waits for the pending suggestion, accepts it with Tab while observing the scene PUT, then waits for “Automatically saved”.
- Chapters: `open`, `ask`, `review`, `accept`, `saved`, each with a deliberate focus and readable dwell time.
- `suggestions=()`; the existing entities-only report remains valid.

## Verification

- Unit tests for localized copy, recipe/package contracts, fake-provider branch and scripted chapter/accept/save ordering.
- Existing writing continuation E2E plus the knowledge E2E remain green.
- Capture and render the new recipe; inspect full-frame English footage, ghost proposal, acceptance and saved state.
- Independent review before commit.
