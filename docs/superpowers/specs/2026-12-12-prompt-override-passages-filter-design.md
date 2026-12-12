# Prompt override: filtered passages_section placement — design

Date: 2026-12-12. Issue: #1326. Lane: A (rerouted from Lane B; see plan ledger ruling).

## Intent and why

The continuation prompt-refusal check required the rendered `passages_section` value to appear verbatim in the prompt. `passages_section` always ends with a blank-line separator (`app/capabilities/writing/prompts.py`, `_packed_variables`), so an override placing it through `trim` renders the attached passages yet is falsely refused as `prompt-refused`. Curated research must never be dropped silently, but a whitespace-trimmed placement is not a drop.

## Goals

- A verbatim or whitespace-trimmed placement of any `*_section` counts as placed, charged at its rendered length in prompt fitting.
- A true omission of attached passages still refuses with the unchanged error.
- Transforms that do not preserve the stripped section text still refuse (safe failure, never silent drop).

## Non-goals and anti-goals

- No AST/template-reference acceptance of arbitrary filters (would also accept truncating or conditional placements and silently drop research — the failure the check exists to prevent).
- No save-time contract for the writing prompt; no changes to chat/knowledge sample contracts.
- Anti-goal: loosening the check so content casing or word order changes pass.

## Constraints

- One capability folder (writing); no new route, endpoint, schema or surface.
- Lane A because no existing E2E leg covers override rendering with attached passages (AGENTS.md two-lanes rule); this change owes a new E2E leg on the real stack.
- Nothing commits before the whole-branch review is green.

## Approaches considered

1. Content-substring placed-length helper (chosen): verbatim -> len(value); else non-empty stripped value in text -> len(stripped); else 0. Shared by the refusal check and `_rendered_sections`.
2. Keep verbatim refusal, document and pin it (rejected by owner pick): save gate accepts `trim` while runtime refuses; `_rendered_sections` still miscounts filtered sections.
3. Template AST placement check (rejected): accepts truncating/emptying filters, most complex.

## Decided parts

Helper semantics above; unchanged `PromptRenderError("runtime", "attached passages are not placed by the active prompt template")`; verbatim precedence and count-once preserved; integration tests pin trim acceptance, omission refusal, frame measurement, and a rejecting-transform boundary; E2E leg pins trimmed placement and true-omission refusal on the real stack.

## Left to the builder

E2E harness mechanics: reuse existing continuation/prompts E2E helpers to save the override, attach a passage, and observe placement or refusal on the real stack with the smallest leg that proves both outcomes.
