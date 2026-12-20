<!--
  Keep this short and honest. Fill in what applies, delete what does not, and
  write "N/A" with a reason rather than leaving a claim unchecked.
-->

## What and why

<!-- The behaviour that changes, and for whom — the user, or the release, CI or docs
     where no user can see it. The issue it closes and the spec section may follow as
     references, not as the name of the work. -->

## Verification

<!-- The checks you actually ran (TESTING.md, "Local feedback"): command and result. Name the exact E2E nodes; mark partial or not-run results as such. A checkbox without a read result is not verification. -->

| Ran | Command | Result |
| --- | --- | --- |
| fast gate | `just check` | |
| tests | `just test-file <path>`, `just test-frontend-changed`, `just test-docs` or `just test` | |
| capability E2E proof (bounded) | `just test-e2e-local <node>…` | |
| E2E path after a timeout (standalone) | `just test-e2e-file <node>` | |
| full local gate (optional) | `just verify affected` | |

## Commit standard

- [ ] Conventional commit; `feat`, `fix`, `perf` and `docs` carry a real `User-visible:` line
- [ ] Development-only work uses a hidden type (`chore`, `refactor`, `test`, `ci`, `build`, `style`); `chore(docs)` for development documents, `docs` for user documentation
- [ ] No `--no-verify` and no force push

## Boundaries

- [ ] No capability imports another; shared domain lives in `app/kernel/`
- [ ] User-visible text exists in the catalogs (`i18n/*.json` and each capability's `web/i18n/*.json`)
- [ ] No new rule, registry, check script, hook, required field or mandatory document — or it was approved (`docs/_shared/CONSTRAINTS.md`)

## UX review

<!-- Only for UI or AI-touching changes; delete this whole section otherwise. -->

**Before / after:** <!-- screenshot, recording, or one line describing the change -->

- [ ] Text arrives incrementally; the frame renders each chunk as it lands
- [ ] The sources of an answer are visible with or before the answer
- [ ] A running generation can be cancelled
- [ ] Generated text is applied only on user confirmation
- [ ] Visible state change under 200 ms after the action starts
- [ ] Idle → working → streaming → done is distinguishable
- [ ] All user-visible strings go through the merged catalogs
- [ ] Errors say what happened and what to do next
- [ ] AI activity is announced to assistive tech (aria-live or equivalent)
- [ ] Focus lands sensibly after output arrives

Items marked N/A: <!-- … -->
