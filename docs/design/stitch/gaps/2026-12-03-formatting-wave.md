# The formatting wave — what the drafts draw beyond the wave, and what replaces it

> **Status:** living document, opened with the formatting wave's first PR
> (2026-12-03, the Stitch round's archive landing; §14 commit 1 of the
> [wave design](../../../superpowers/specs/2026-11-30-formatting-wave-design.md)).
> Keep it current: when a row's trigger lands, update the row in the same
> commit that replaces the interim. This is the single English list of every
> element the round's drafts draw beyond what the wave builds — a placeholder,
> a deliberate omission or a draft drift.
>
> **Authority:** the eight archived drafts under `screens/writing/` — the IDs
> are authoritative (discarded attempts reuse the titles in Stitch):
>
> | Archive name | Theme | Stitch screen ID |
> |---|---|---|
> | `a-floating-light` | light | `263d91ec67004b069c7cfa94d7cdb7f4` |
> | `a-floating-dark` | dark | `e837a1caf5c44d9ab9fdc6501692a5bb` |
> | `states-light` | light | `6f2e8445ee614ae18ba0b5caae31ebfd` |
> | `states-dark` | dark | `21ed1fe08d9243eca9704695a702637b` |
> | `faces-light` | light | `36df5fd6ec4b470aaa26eaaf1407ce49` |
> | `faces-dark` | dark | `7f4074fda25d4dfe87460e60eb9e6946` |
> | `ghost-light` | light | `b087e812a60c45889f4ae526bf6c3c80` |
> | `ghost-dark` | dark | `7f0946e1c93447dfb7c9dc17b961fe7a` |
>
> Light drafts win; the dark faces ride the shell's token ladder. The drafts'
> environment (sidebar, ribbon, dock, prompt bar) is not the port's source —
> it comes from the app. The gap contract is the wave design §10; the
> checkpoint decisions (D1–D6, Q1/Q3/Q4) are settled in the spec (§10, §16)
> and repeated below. The wave's epic is #1194; every row with an issue
> hangs under it.

## Why placeholders exist

The owner's condition, carried from the earlier waves: fidelity to the drafts
without lies. A feature the product cannot serve yet keeps the draft's
geometry with an honest neutral — never an invented number, never a
fabricated state. The drafts' mock figures (the drafted demo selection, the
sheets' word counts and scene labels, the captions) are draft data, never
shipping data: the port renders the real value or the documented neutral.
Where the drafts draw more than the wave builds, the difference is recorded
in the list below instead of shipping silently — and nothing is invented in
its place. Stitch is the sole design authority; the round owns the control's
geometry, and the wave's gap contract (design §10) owns what the drafts draw
beyond it.

## Decided at the checkpoint (owner, 2026-12-03)

The round's six checkpoint points are settled; they are not gaps:

- **D1 — placement A:** the selection-floating bar above the selection.
- **D2 —** the shortcuts ride the toggles as keycaps.
- **D3 — pressed in the dark theme:** the massive amber button (token-safe:
  #D39562 on #1D140D, 7.12:1; the tinted alternative would fail AA with the
  token — moot after the decision).
- **D4 — the ghost preview's faces as drafted:** `em` upright in the italic
  ghost, `strong` a heavier italic; after Tab the normal faces; a literal
  asterisk while streaming.
- **D5 —** 600 stays the bold cut.
- **D6 — the read-only note verbatim:** „Nur lesen — diese Szene ist
  gesperrt".
- **Already decided before the round:** typing converts (Q1, spec §16); a
  checkpoint before the port (Q3); foreign star layouts are re-laid-out at
  the first saving edit (Q4); the ghost gets its own faces for emphasis; zen
  has no control — the archived zen drafts (`zen-focus-2` light/dark) draw
  none, and nothing was generated for zen.

## The gap list

„Drafted" is what the round authority draws. „Shipped in the wave" is the
interim the wave commits to (the port is §14 commit 3). „Trigger" is the
surface, decision or corrected draft that must exist before the interim can
become the drafted value. „Wave/issue" names the owner of the trigger and
the row's child issue under the wave's epic #1194 (#1195–#1202); rows
without one carry their trigger here.

| Nr | Element | Drafted | Shipped in the wave | Trigger | Wave/issue |
|---|---|---|---|---|---|
| 1 | The drafts' palette | the generator invents its own palette instead of the design tokens — light `pergament #fcfaf6`, faint ink `#8f857b`, terracotta names; dark amber `#ecc15a`, text `#ccc6ba` | **landed (commit 3):** every face reads the tokens — the bar is the Tier 3 floating surface (card ground, hairline border, the overlay shadow), the pressed face the primary pair (D3, 7.12:1 dark / 8.3:1 light, computed); no screen value shipped | — (answered by the port) | the port (commit 3) · #1195 |
| 2 | The focus ring (light workspace face) | `#743B1F` | **landed (commit 3):** the toggles wear the focus token (`#8F4622` / `#F2AD73`, 2px outline, 1px offset); the draft's `#743B1F` face is not ported | — (answered by the port) | the port · #1196 |
| 3 | The dark workspace face's chrome | no breadcrumbs; the „K1 · S2" chip partially covered by the chapter target; no „KI-Assistent" chip at the dock foot | **landed (commit 3):** the light face's convention rides unchanged — breadcrumbs, the unobstructed chip and the existing dock chip come from the app, never from these drafts; the drafts contribute the control only | — (answered by the port) | the port · #1197 |
| 4 | The selection highlighted as boxes | inline-block boxes over the selection (dark face, states sheets) | the editor's own inline flowing selection; the boxes are generator artifacts and ship nowhere | a corrected draft drawing the flowing selection (none needed for the port) | draft drift · no issue |
| 5 | Keycap characters and the break-marker caption (states, light) | keycap font 4.46:1, the marker's caption 3.84:1 — both below AA | **landed (commit 3):** the keycaps ride the full ink on the soft wash (`--foreground` on `--soft` — the muted pair measures the draft's own below-AA 4.46:1 and is rejected), the read-only note rides `muted` on the ground and the tooltip the inverse pair; leg 5's axe runs hold in both themes | — (answered by the port) | the port · #1198 |
| 6 | The break-marker's explanation | „Umschalt + Eingabe" drawn in the text flow beside the marker | the sheet's caption is sheet chrome; the editor draws the small sign alone | a corrected draft drawing the explanation at the editor's scale, or the owner | later round · no issue |
| 7 | The shortcut tooltip on keyboard focus | „Kursiv (Strg + I)" beside the focused toggle on the states sheet — drawn beyond what §10 names | **decided 2026-12-04 (owner), landed (commit 3):** the keyboard-focus face ships as drawn — the tooltip stands above the focused toggle on `focus-visible`, composed from the catalog label and the keycap; leg 5's axe runs cover keycap and tooltip. Deviation, dated: the keycap's modifier glyph rides the app's platform helper (`splitShortcutLabel()`: `Ctrl`/`Cmd`), not the draft's „Strg" — decided 2026-12-04 in the port build (ruling D-2); plan D2 delegates the glyph to the platform helper, and the German interface already pins „Ctrl+Enter" on the ghost pill — confirmed by the owner on 2026-12-04 | — (answered by the port) | the port · #1199 |
| 8 | The ghost sheet's captions (dark) | 4.36:1, below AA | **landed (commit 3):** the ghost's faces ride the token inks; the axe floor holds | — (answered by the port) | the port · #1200 |
| 9 | The environment's faint ink on cards (light workspace face) | „Stil:" and the prompt bar's pen icons in an invented faint ink (3.58:1 on a card) | not ported — the environment comes from the app's own tokens | a corrected draft with token-faithful values | draft drift · no issue |
| 10 | The 700 comparison row (faces sheets) | „700 · nur zum Vergleich, nicht im Bestand" | sheet-only reference — 600 stays the shipped cut (D5) | the owner hosting a heavier cut | owner decision · #1201 |
| 11 | The toolbar's accessible name | „Auswahl-Leiste" in the light workspace face, „Formatierung" on the states sheets | **landed (commit 3):** the catalogs decide (§17) — the floating bar answers to `writing.workspace.editor.formatting` (Textformatierung), the static list/divider row to its own key `writing.workspace.editor.blockFormatting` (Blockformatierung); the two bars never share a name | — (answered by the port) | the port · #1202 |

Three notes the table does not need as rows: the light workspace face draws
the existing ghost pill („Tab Vorschlag übernehmen") — an existing feature,
not the wave's; the separator button and the AI actions of
`screen-architecture.md` appear in no screen, so no rows are owed for them;
and a folio („S. 04") appears only in a discarded face — no pagination
exists, the W4 ledger's row 9 stands, never port a folio.

## Round audit (2026-12-03)

The round ran on 2026-12-03: 21 Stitch calls in total — 18 in phase 1 (12
accepted, 6 discarded there) and 3 in the correction round. The placement
variants B (a fixed row under the ribbon) and C (the toggles in the ribbon)
were generated in light and dark, audited and rejected — considered, not
chosen, deliberately not archived. The scatter was real: B and C each needed
four generations, and the generations carried artifacts — the B/C variants
drew a duplicated italic paragraph and a yellow selection box from an
undefined token class; the wrapped „Fokus (F9)" door label appears on the
light workspace face and on the light C face; the light workspace face also
drew an unidentifiable brown element at the bottom edge, outside the control;
the light faces sheet drew a title in a fallback serif, and the faces sheets
drew the nested-emphasis specimen line „zögertestille" — two words without a
space, no port case, the real neighbour case is spec §5.6.

The dark workspace screen's superseded faces: the folio face („S. 04", an
icon instead of breadcrumbs — never port a folio), the fabricated-status face
(a dock message „Keine Widersprüche in Szene 2 erkannt." nothing computes,
doors drawn enabled, a mutilated sidebar) and the off-screen face (the
toolbar outside the frame). The corrected dark workspace face is the
authority.

The repeated lesson: the prompt hint „use the design system's named colours"
produced screens with a broken Tailwind configuration (prose in a sans face,
chrome overlapping) — never repeat it; row 1 is the standing answer.

## How a row becomes real

1. Land the trigger the row names (a corrected draft, an owner decision, the
   port itself).
2. Replace the interim at the element.
3. Update the row here in the same commit.
4. Close the row's child from that commit: `Closes #<n>` once the issue is
   filed. The wave's port (§14 commit 3) answers rows 1–3, 5, 7, 8 and 11 in
   the commit that lands the control and closes their children; the epic
   closes with its last child.

No placeholder is removed by deleting its slot — the slot is the draft's, and
it stays. Only the interim content is replaced.
