# The PR 3 connection step — the design round's record: boards, gaps, and the port's requirements

> **Status:** the design round for PR 3, Task 1 (the plan
> [`docs/superpowers/plans/2026-12-07-real-ai-without-fakes-pr3-plan.md`](../../../superpowers/plans/2026-12-07-real-ai-without-fakes-pr3-plan.md),
> "Task 1: The Stitch round"). Round complete and decided on 2026-12-07.
> Canvas: Design Chamber slug `narrare-connection-step` (Design Chamber
> folder `/home/kiesow/Documents/Designs/narrare-connection-step/`), 18
> boards — nine faces, each light and dark. Stitch is the sole design
> authority; the owner decides UI. This file is the single record of the
> round: the screen inventory, the gaps the drafts leave, the check of
> record, and the owner's dated decisions. The port (plan Tasks 8, 9 and
> 10) follows this file and the boards; no board is reinterpreted here.
>
> **Round record:** all boards generated 2026-12-07 (light 15:04–15:22
> UTC, dark 15:26–15:40 UTC as forced regenerations, AA correction round
> 15:44–16:07 UTC as ten forced regenerations), packaged, parity-checked
> (light/dark text extraction identical), and checked. The check of
> record is `r-20261207160953-ed909a` (2026-12-07, 12 boards): 4
> overflow-x findings in the accepted phone class, 12 page-height notes
> (information only — tall forms at laptop width), no contrast findings,
> and the two static inline-hex notes of D3. The owner decided the
> round's three questions on 2026-12-07, 17:20 MEZ (the decisions
> section below); the check findings became port requirements with that
> decision. The recipe that produced the boards is the round's prompt
> file in the plan workspace; it is not a repo artifact.

**Sources:** spec §5.6 (the wizard's connection step) with the build-fact
amendment of 2026-12-07; display language and card values from the
approved canvas `narrare-embedding-settings` (PR 2b, 2026-12-06); wizard
chrome from the ported PR 1 wizard (`app/capabilities/setup/web/`). Stitch
project `narrare`, design-system assets Literary Modernism (light) and
Midnight Ink (dark), model GEMINI_3_8_FLASH, device DESKTOP. Dark variants
are forced regenerations from their light sibling; corrections are new
generations — never edits.

## Screen inventory (canvas file ↔ Stitch screen id)

The boards' packaged HTML files in `screens/` are the port's authority.
Where a board was regenerated, its identity is the **last** generation's
id; the table names the ids the round record captured, and the first
generation's id where they differ.

| # | Canvas file (+`-dark`) | Face (plan Task 1) | Stitch screen id (light) | Stitch screen id (dark) |
|---|---|---|---|---|
| 1 | `p3-verbindung` | `/setup/connection`, empty: five-step header (step 4 active), language-model half (preset or own entry), embedding half with the two catalogue cards | `b8af4e5f16e049f18cd9bf0afa1b3520` | `c829361b986f440c95ed80fbedffc1c6` |
| 2 | `p3-lizenz` | Gemma acceptance checkbox before the download button enables | `c935efa3fb264c228f9d8f96bff72633` | `779a3b38e42a49fa8172df0b7795a052` |
| 3 | `p3-download` | Download running: progress, the listing state `partial` | `163ac68412e4441e85c88263e680e0b7` | `580e5c89bb9348ff9e92eecd3e4ba40f` |
| 4 | `p3-einbettung-gruen` | Download done + green embedding probe (dimension, latency) | `21e8b0c2ddd44fa5a4140ae9a366326c` | `694bae76060240ba90de6c27a3cc198a` |
| 5 | `p3-llm-gruen` | Green LLM probe; both green, „Weiter" enabled | `f88c9592dd8241248cc54ada1543dc41` | `e9d666b79db3408dad30a1907881f25f` |
| 6 | `p3-pruefung-rot` | Probe red: inline error, „Erneut prüfen", „Ohne KI fortfahren" link | `d02794124b394e9c80c3253ec89c1552` | `d2197af082434a8aa7902b7711adb9a6` |
| 7 | `p3-endpunkt` | „Eigener Endpunkt" (embedding): base URL, optional key, model, optional dimensions, container hint | `945740571f5e4fda8a5cbe055e19fdc1` | `eb511711d00f4d8b88a50e9cc244cf4a` |
| 8 | `p3-ohne-ki` | „Ohne KI fortfahren" confirmation: warning sentence, way back, one checkbox, „Weiter" | `c9f0ab9652c74da39566886ec30fcf53` | `a4577d7563754e20bd919f29fd1677be` |
| 9 | `p3-ki-aus` | AI rules diagnose card „KI ist ausgeschaltet" + the switch | `6eab242857b84741b6783cbebdbf1623` (first generation; the AA round regenerated this board and the round record did not capture its new id — the packaged `screens/p3-ki-aus.html` is the authority) | `9e2eab0ea776444c97b469b161374f6b` |

The table's first-generation names for boards 1–8 (`924eb8a2…`,
`2ae6b546…`, `bb6ba665…`, `29dc220f…`, `68409bc7…`, `61299307…`,
`5b82217d…`, `2394847e…`) are superseded by the AA correction round and
kept here only so older references stay traceable.

## Feature gaps

Every feature gap the round recorded is resolved as a built door; the rows
stay here so the record is complete.

| Nr | Boards | Gap | Trigger | State |
|---|---|---|---|---|
| F1 | 5, 6 (green/red LLM probe) | The probe door `POST /api/settings/providers/probe` did not exist | Task 4 | **Built** — PR 3b (#1218) |
| F2 | 3–5 (download, green embedding probe) | The installation download routes and the catalogue `catalog_id` probe branch did not exist | Tasks 5 and 6 | **Built** — PR 3b (#1218) |
| F3 | 9 („KI ist ausgeschaltet") | `users.ai_disabled`, the `disabled` driver kind and the PATCH field | PR 3a | **Built** — PR 3a (#1217) |
| F4 | all boards | 360 px without horizontal overflow is a port requirement, not a draft: the boards are desktop designs (no phone drafts, owner decision 2026-12-06); at 390 px the header line overflows by 19–33 px (`dc check` error class, accepted) | the port folds the header responsively (the PR 1 wizard header already wraps); the E2E proves the floor (`assert_page_fits`) | **Port requirement** — proof on the branch: PR 3d's E2E legs assert the 360 px floor on the wizard step and on the changed AI-rules faces (`test_no_ai_e2e.py`, `test_no_ai_ai_rules_e2e.py`); standing until the merged proof (Status update 2026-12-10: resolved — the 360 px proof merged with PR 3d #1220, `b494e694b`, 2026-12-09; proof: `app/capabilities/setup/e2e/test_no_ai_e2e.py:184-185` and `test_no_ai_ai_rules_e2e.py:229-230`.) |

## Draft gaps (what a draft leaves open, shows contradictorily, or invents)

| Nr | Boards | Finding | Consequence if ported as drawn | Resolution |
|---|---|---|---|---|
| D1 | all LLM-half boards | The „Anbieter" select invents its own list: OpenAI, Anthropic, „Ollama (Lokal)", „Benutzerdefiniert". The real form fills from `GET /api/settings/presets`: nine presets (OpenAI, Claude, Grok, Gemini, OpenRouter, OpenCode, OpenCode Go, Z.ai, Z.ai Coding Plan) plus the own-entry choice; Ollama is not an LLM preset. | A provider list the API cannot answer; users pick a provider the backend never offers. | **Decided 2026-12-07:** no Stitch correction; the port fills the select from the presets read (the nine presets plus the own-entry choice). |
| D2 | board 1 (`p3-verbindung`) | The selected Gemma card shows the disabled download button and its hint but no acceptance checkbox — deliberate per the plan's face split (face 1 = the facts, face 2 = the gate). | Porting face 1 literally would hide the licence gate in the empty state. | None — the port always shows the checkbox on a gated, selected card; face 2 is the canonical gate drawing. Built reading (whole-branch review, 2026-12-08): gated, selected **and downloadable** — a tick that gates nothing on a hand-installed `ready` card would be the invented surface, so the checkbox rides the download's own gate (`&& downloadable`); pinned by the connection step's F6 unit test („a hand-installed ready card owes no licence gate — the probe stays open"). |
| D3 | board 6 pair (`p3-pruefung-rot(-dark)`) | Five inline hex colours (values equal the tokens, only the wiring is inline). | None functionally. | None — cosmetic; the port uses token classes everywhere and copies no inline values. |
| D4 | boards 1–7 | The LLM half's own entry is named „Benutzerdefiniert" while the embedding half's segment reads „Eigener Endpunkt" — two words for the same idea on one screen. | Inconsistent wording travels into de/en/fr copy. | **Decided 2026-12-07:** „Benutzerdefiniert" in both halves of the connection step (de; en/fr follow in the port) — a dated deviation from the approved embedding draft, whose „Eigener Endpunkt" stands outside this step. |
| D5 | board 9 (`p3-ki-aus`) | The pill row carries „3 konfiguriert", „2 registriert", „3 Zuweisungen" — draft data from the approved PR 2b authority. On an installation that just chose „Ohne KI" the real counts are lower (zero configured). | Fake-looking counts on the off state. | None — the port renders the real reads; the board shows the authority's state as drawn. |

## The owner's decisions (2026-12-07, 17:20 MEZ)

1. **The draft is adopted as the basis** (18 boards, light and dark). The
   check findings turn into requirements on the port: 360 px without
   horizontal overflow by folding (F4), and the app shows real providers
   and real numbers — the boards' counts and lists are draft data, never
   shipped values.
2. **D1 (the invented provider list): no Stitch correction.** The list in
   the image is draft data; the port fills the select from
   `GET /api/settings/presets` (the nine presets plus the own-entry
   choice).
3. **D4 (the word for the own provider): „Benutzerdefiniert" in both
   halves** — in the language-model half and in the embedding half of the
   connection step. This deliberately departs from the round's
   recommendation („Eigener Endpunkt") and is a dated deviation from the
   approved embedding draft (`narrare-embedding-settings`, whose segment
   reads „Eigener Endpunkt"): inside the connection step both halves use
   „Benutzerdefiniert" (de; en and fr follow in the port). Outside the
   connection step, the embedding section's approved wording stands.

The former acknowledgement items stand unchanged: the step label
„Verbindung" comes from the spec's route name; the diagnose board's count
chips are reference data (the product shows the real reads); the dark
boards without a light-side correction remain as generated (AA passes,
content identical); the 390 px overflow is the accepted phone class and is
satisfied by the port's folding plus the 360 px E2E proof (F4).

Standing UI rules the owner stated on 2026-12-07, authoritative for
future surfaces as well: the phone face is the existing layout folded —
no own phone drafts; dismissals and failures appear in the app's usual
notice form, without a board of their own; and there are no „Änderungen
speichern" buttons — every change applies immediately.

## Copy ground rules for the port's i18n

- Step 4 label „Verbindung" (from the spec's route name
  `/setup/connection`); provisioning becomes step 5 „Bereitstellung".
  Existing labels of steps 1–3 unchanged.
- Card values, licence lines, RAM/disk lines, probe wording, and the
  endpoint form's texts reuse the approved PR 2b boards' exact German
  (`narrare-embedding-settings`, e.g. „int8 · 330 MB · 768 Dimensionen",
  „Ich akzeptiere die Gemma-Bedingungen", „Verbindung steht · 768
  Dimensionen · …", „Erneut prüfen", the container hint sentence).
- The confirmation's warning sentence follows spec §5.6 literally (no
  language model ⇒ continuation, extraction, consistency check,
  interview; no embedding model ⇒ source search; Narrare then a writing,
  planning and knowledge tool only), plus the way back (AI rules).
- Where a board has no copy, the spec §5.6 sentence is the German copy,
  mirrored into en/fr (the plan's Global Constraints).
