# Demo film quality fixes — design

## Intent

Make three existing maintainer demo films honestly demonstrate their value without changing the product or the recording pipeline.

## Goals

- **A — Writing continuation:** replace the one-sentence deterministic continuation with a compact, first-person passage that uses the existing Lila/relay hook; keep the real ghost → Tab → autosave flow.
- **B — Entity creation:** keep the generated entity dossier open after save and make it the final proof, so the description and relation remain visible.
- **C — First setup:** keep the four-chapter order, shorten the middle dwell/navigation tails, and remove repeated title/outro wording.

## Non-goals

- No product UI, API, schema, setup-flow or renderer change.
- No canonical Dead Signal edit.
- No new demo surface, provider integration or pipeline architecture.
- No product E2E; demo tooling is covered by its unit/integration tests and real captures.

## Constraints

- Real browser/API/Postgres capture; deterministic stand-ins only at provider boundaries.
- English UI, 1080p, no voice-over, no invented UI.
- One shared stack at a time; cross-lead slot confirmation and scoped cleanup only.
- Branch from Stage 2 `08321261c`; local only, no push/PR/merge without owner approval.
- Every implementation/review dispatch explicitly uses `opencode-go/hungerg-free` per owner instruction.

## Approaches considered

1. **Copy-only:** rejected. A needs a richer provider fixture; B needs the dossier to stay open; C also needs capture timing changes.
2. **Product change:** rejected. The existing UI and flows already support the honest proof; changing setup or interview behavior would be disproportionate.
3. **Focused demo corrections:** chosen. One small branch, mirrored fixture/tests where needed, package/copy adjustments, three real re-captures, tool gates and one focused independent review.

## Calls made

- A uses a three-sentence continuation: the existing relay sentence plus two first-person Lila sentences. It remains a deterministic demo fixture, not canonical manuscript content.
- B changes only the capture package; the existing dossier is the payoff.
- C keeps the four chapters and hidden provisioning, moves the two Continue clicks outside rendered chapters, and uses concrete titles: “Start here”, “Plotter + three-act”, “Silent fact-checker”; outro “Begin with Dead Signal.”
- Existing accepted duration exceptions remain unless a new capture exceeds the agreed ceiling.

## Verification

- Update and run the owning demo/provider tests.
- Run `just check` and `just video-check`.
- Re-record all three films through `just demo-video`; read each timing table, open every sheet and watch each MP4 once.
- One focused independent review of the whole diff and all three films; fix all findings in the same round.
- Exact-path exercise cleanup, scoped container/process cleanup, immediate cross-lead slot release.
