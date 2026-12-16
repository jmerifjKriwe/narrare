---
name: Literary Modernism
colors:
  surface: '#fff8f2'
  surface-dim: '#e0d9d1'
  surface-bright: '#fff8f2'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#faf2ea'
  surface-container: '#f4ede4'
  surface-container-high: '#eee7df'
  surface-container-highest: '#e9e1d9'
  on-surface: '#1e1b16'
  on-surface-variant: '#53433d'
  inverse-surface: '#33302b'
  inverse-on-surface: '#f7f0e7'
  outline: '#86736c'
  outline-variant: '#d8c2b9'
  surface-tint: '#8c4e30'
  primary: '#58250b'
  on-primary: '#ffffff'
  primary-container: '#743b1f'
  on-primary-container: '#f8a884'
  inverse-primary: '#ffb695'
  secondary: '#74584e'
  on-secondary: '#ffffff'
  secondary-container: '#fed8ca'
  on-secondary-container: '#795c52'
  tertiary: '#522900'
  on-tertiary: '#ffffff'
  tertiary-container: '#6e3f14'
  on-tertiary-container: '#eead78'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#ffdbcc'
  primary-fixed-dim: '#ffb695'
  on-primary-fixed: '#351000'
  on-primary-fixed-variant: '#6f371c'
  secondary-fixed: '#ffdbce'
  secondary-fixed-dim: '#e3bfb2'
  on-secondary-fixed: '#2a170f'
  on-secondary-fixed-variant: '#5a4137'
  tertiary-fixed: '#ffdcc3'
  tertiary-fixed-dim: '#fcb882'
  on-tertiary-fixed: '#2f1500'
  on-tertiary-fixed-variant: '#693c10'
  background: '#fff8f2'
  on-background: '#1e1b16'
  surface-variant: '#e9e1d9'
  bg-canvas-light: '#F6F3ED'
  bg-panel-light: '#FDFCF9'
  bg-card-light: '#FFF8F2'
  bg-soft-light: '#EFEBE2'
  border-light: '#E0DEDA'
  rule-light: '#EEEBE5'
  bg-canvas-dark: '#16140F'
  bg-panel-dark: '#1C1914'
  bg-card-dark: '#211F1A'
  bg-soft-dark: '#2C2922'
  border-dark: '#35332D'
  rule-dark: '#302D28'
  text-muted-light: '#6E6B65'
  text-muted-dark: '#89867F'
  text-foreground-dark: '#DFDEDA'
  amber-focus: '#8F4622'
  amber-focus-dark: '#F2AD73'
  area-writing: '#914F2F'
  area-knowledge: '#606127'
  area-chat: '#3A637B'
  area-planning: '#834D7E'
  area-settings: '#5A5549'
  state-success: '#21763C'
  state-warning: '#9A6100'
  state-danger: '#AC3031'
  cover-pale: '#EEEBE5'
  cover-sepia: '#743B1F'
  cover-ink: '#24211C'
typography:
  prose-editorial:
    fontFamily: EB Garamond
    fontSize: 18px
    fontWeight: '400'
    lineHeight: 31.5px
    letterSpacing: 0.01em
  prose-heading-1:
    fontFamily: EB Garamond
    fontSize: 26px
    fontWeight: '600'
    lineHeight: 34px
    letterSpacing: -0.01em
  prose-heading-2:
    fontFamily: EB Garamond
    fontSize: 21px
    fontWeight: '600'
    lineHeight: 28px
  headline-hero:
    fontFamily: Plus Jakarta Sans
    fontSize: 30px
    fontWeight: '700'
    lineHeight: 36px
    letterSpacing: -0.025em
  headline-title:
    fontFamily: Plus Jakarta Sans
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 26px
    letterSpacing: -0.015em
  headline-emph:
    fontFamily: Plus Jakarta Sans
    fontSize: 15px
    fontWeight: '600'
    lineHeight: 22px
  body-default:
    fontFamily: Plus Jakarta Sans
    fontSize: 14px
    fontWeight: '400'
    lineHeight: 22px
  label-default:
    fontFamily: Plus Jakarta Sans
    fontSize: 13px
    fontWeight: '500'
    lineHeight: 18px
  meta-default:
    fontFamily: Plus Jakarta Sans
    fontSize: 12px
    fontWeight: '400'
    lineHeight: 17px
  eyebrow-tracked:
    fontFamily: Plus Jakarta Sans
    fontSize: 11px
    fontWeight: '600'
    lineHeight: 16px
    letterSpacing: 0.08em
rounded:
  sm: 0.25rem
  DEFAULT: 0.25rem
  md: 0.375rem
  lg: 0.5rem
  xl: 0.75rem
  full: 9999px
spacing:
  gutter: 1rem
  margin: 1.5rem
  space-xs: 0.25rem
  space-sm: 0.5rem
  space-md: 1rem
  space-lg: 1.5rem
  space-xl: 2rem
  rail-collapsed: 4rem
  rail-expanded: 10.5rem
  dock-width: 21rem
  prose-max-width: 34rem
  container-max: 75rem
---

> **Docs-drift corrections (D15, applied 2026-12-14; decision recorded
> 2026-12-13).** Where this reference drifted from `web/globals.css`, the
> prose moved to the code — never the reverse: radii are the code's
> 4/8/12 px ladder (small controls / controls / surfaces), the collapsed
> rail is 64 px, `--card` is `#FFF8F2` in the light half, the hero step is
> 30 px, and the button ladder is 28/32/36/40 px. Each correction below is
> part of that dated record, gated by `web/lib/tokens.test.ts` where a
> token value answers for it. **Radii reconciliation (2026-12-14):** D7's
> decision parenthetical carried the pre-D15 prose (control 4 / surface 8);
> D15 rules this drift item prose-to-code with no code-to-prose reversal,
> so the ladder is the gated code's sm/control/surface 4/8/12 and `xl`
> aliases the surface tier. This reading was flagged in the Task 3 report
> for the lead and is settled (2026-12-14, owner-approved) in the Radius
> rule below; no token values were changed in Task 3.

> **Canonical design reference.** This file is the tool-neutral source of design
> intent for Narrare. The implementation truth for tokens is `web/globals.css`
> (gated by `web/lib/tokens.test.ts`); the portable token view is
> `docs/design/system/tokens.css`, generated from it. Stitch material (screens,
> gaps, exports, the measured dark tokens) stays under `docs/design/stitch/`.

## Brand & Style

This design system establishes an intimate, scholarly sanctuary for novelists and story architects, fusing the tactile gravitas of physical bookmaking with the surgical speed and structural discipline of elite modern software (Linear, Notion, Ulysses).

The visual aesthetic moves decisively away from sterile, bleached enterprise tools and raw, rudimentary HTML forms. Instead, it embodies **Literary Modernism**: warm ivory parchment and velvet ink surfaces, architectural hairline rules, deliberate baseline rhythm, and tactile book-object metaphors.

### Target Audience & Emotional Intent
- **Authors & Worldbuilders:** Evokes deep focus, intellectual calm, reverence for the written word, and relief from visual noise.
- **Tone:** Contemplative, authoritative, warm, and surgically precise.
- **Design Philosophy:** Chrome retreats into the background to elevate the manuscript; color is semantic and directional, never decorative noise.

## Colors

The palette is rooted in natural book pigments: bleached linen, warm parchment, sunlit library oak, dried sepia ink, and obsidian midnight bindings.

### Surface Architecture
- **Light Mode:** Canvas begins on warm parchment (`#F6F3ED`), quiet chrome panels sit on `#FDFCF9`, and active working surfaces elevate to crisp linen card `#FFF8F2` (`--card`).
- **Dark Mode ("Midnight Ink"):** Root ground rests on `#16140F`, chrome panels on warm charcoal `#1C1914`, and elevated interactive cards on `#211F1A`.
- **Borders & Rules:** Hairline 1px borders (`#E0DEDA` / `#35332D`) establish crisp structural containment without visual weight. Internal item separators use the softer `#EEEBE5` / `#302D28`.

### Functional Hues
- **Primary:** Deep Terracotta Sepia (`#743B1F` in light, luminous Amber `#D39562` in dark). Dedicated strictly to the focal CTA per view.
- **Area Navigation Tokens:** Area-specific hues (`area-writing`, `area-knowledge`, `area-chat`, `area-planning`) belong exclusively to left-rail icons and section badges to establish instant cognitive wayfinding. They never bleed into full button fills or body copy. The one exception is a data mark: the writing sparkline and the statistics chart's columns carry `area-writing`.
- **States:** Diagnostic state colors (`success`, `warning`, `danger`) are strictly reserved for consistency checks, diff comparisons, and validation alerts.

## Typography

The typography operates on a deliberate dual-engine architecture:

1. **The Prose Engine (`EB Garamond`):** Handcrafted for long-form immersion. Body manuscript lines run at 18px with a 1.75 relative line height (31.5px baseline rhythm) bounded by a strict reading measure of 34rem (544px, yielding 65–75 characters per line). Headings use authentic static 600 weight cuts. Blockquotes inherit a 2px left sepia border with warm italic phrasing.
2. **The Shell & Chrome Engine (`Plus Jakarta Sans`):** High-precision, modern humanist sans delivering razor-sharp clarity across dense data cards, chapter trees, docks, and command interfaces.

### Hierarchy Rules
- **Type floor (D7):** the smallest step is `eyebrow-tracked` at 11px — nothing renders below it in the UI. Arbitrary px text sizes (`text-[10px]` and kin) are banned by the corpus ratchet (asserted at zero corpus-wide since 2026-12-14); the steps are eyebrow 11 / meta 12 / label 13 / body 14 / emph 15 / title 20 / hero 30. The one below-floor surface is the printed cover object, whose micro-type rides the `--cover-font-*` tokens (D11), never an arbitrary size.
- **Word spacing (D7's ladder):** the small ladder (eyebrow 11px through emph 15px) carries a minimum `word-spacing` of `0.06em` via `--word-space-min` in `web/globals.css`, because Plus Jakarta Sans's space glyph measures ≈0.19em and reads glued at 1x DPI; title and hero are unchanged; `pre`/`code` keep normal word spacing, because alignment spaces in code are content (e.g. fenced blocks via `markdownComponents`). Tailwind has no word-spacing sub-token, so one unlayered rule binds the five small steps, gated by `web/lib/tokens.test.ts`.
- Every typographic step binds its leading directly to eliminate unwanted vertical shifts.
- Micro-labels, book spine genres, and panel section indicators use `eyebrow-tracked` with forced uppercase styling and expanded tracking.
- Numerals in metadata tables, token counts, and chapter words must utilize tabular figures (`font-variant-numeric: tabular-nums`) to prevent jitter across editing sessions.

## Layout & Spacing

The spatial architecture balances high-density operational sidebars with generous, distraction-free creative sanctuaries.

**Spacing tokens (D7):** the frontmatter spacing above is implemented in `web/globals.css` — `--space-gutter`, `--space-margin`, `--space-xs` through `--space-xl`, `--space-rail-collapsed` (64px) and `--space-rail-expanded` (168px) beside `--rail-width`, `--space-dock`, `--space-prose-max` and `--space-container-max`. Layouts consume the tokens; new spacing values enter as tokens with a gate case, not as arbitrary utilities.

### Three-Column Workbench Layout
- **Left Icon Rail (`rail-collapsed: 64px`):** Anchors navigation with vertical tool icons. On pointer hover or focus-within, it glides outward to `rail-expanded: 168px` as an elevated overlay without pushing the central document column.
- **Chapter / Explorer Tree (240px–280px):** Sub-level hierarchy showing scenes, word-count progress, and drag-and-drop structural controls.
- **Center Canvas (Fluid with 34rem floor):** Centered manuscript canvas guaranteeing optimal reading comfort.
- **Right Inspector Dock (`dock-width: 336px`):** Houses the Consistency Inspector, AI dialogue, Lore entity graph, and scene timeline.

### Viewport Adaptation & Breakpoints
- **Desktop (>= 1280px):** Full three-column view visible simultaneously.
- **Laptop (1024px – 1279px):** Central editor retains primary measure; chapter tree and inspector collapse into quick-toggle panels.
- **Tablet & Mobile (< 1024px):** Docks and navigation transform into sliding sheet drawers. The editor column maintains a 320px minimum width floor with padding scaling down from `space-xl` to `space-md`.

## Elevation & Depth

Visual hierarchy is constructed through subtle tonal transitions, refined borders, and warm ambient shadows rather than harsh drop-shadows.

### Layer Tiers
- **Tier 0 (Root Page Ground):** Deep parchment (`#F6F3ED` / `#16140F`).
- **Tier 1 (Panels & Chrome Rails):** Flat `#FDFCF9` / `#1C1914` bound by hairline 1px `border-light` or `border-dark`. No shadow.
- **Tier 2 (Interactive Cards & Editor Sheet):** `#FFF8F2` / `#211F1A` surface (`--card`) with 1px border and the card shadow token (`--shadow-card`):
  `box-shadow: 0 1px 3px 0 rgba(44, 24, 16, 0.05), 0 1px 2px -1px rgba(44, 24, 16, 0.03)` (Light Mode) or
  `box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.35)` (Dark Mode).
- **Tier 3 (Floating Menus & Command Palette):** High-level overlay surfaces with 40% ink scrim backdrop blur (8px), bound by a 1px border and a deep, soft elevation:
  `box-shadow: 0 20px 25px -5px rgba(36, 33, 28, 0.12), 0 8px 10px -6px rgba(36, 33, 28, 0.08)`.

### Border Discipline
The tiers spell their tokens: Tier 2 is `--shadow-card`, Tier 3 is `--shadow-overlay`, and `--shadow-floating` sits above the overlay for floating bars and the command palette. The rest of the shadow vocabulary (`shadow-sm`, `shadow-md`, `shadow-lg`, `shadow-2xl`, `shadow-inner`, `shadow-xs`, `shadow-none`, bare `shadow`, arbitrary shadows) is banned by the corpus ratchet (asserted at zero corpus-wide since 2026-12-14) — a new elevation enters as a tier token with a gate case, never as a utility at the call site. The explorer's drag-insertion edges are inset rules, not elevation: `--drop-edge-top` / `--drop-edge-bottom` paint 2 px of primary inside the target row's own box so drop math never shifts, gated beside the tiers in `tokens.test.ts`.

Decorative box-shadows are strictly forbidden on standard list items and form elements. Structural definition is always asserted via hairline 1px borders and selective background washes (`bg-soft`).

## Shapes

The design system employs a disciplined, slightly rounded shape geometry (Level 1: Soft) that preserves the crisp, rectangular feel of bound paper, printed journals, and architectural drafts.

- **Small controls:** 4px (`--radius-sm`, aliased `--radius`) — the ladder's bottom rung.
- **Controls (Buttons, Inputs, Selects):** 8px (`--radius-control`, aliased `--radius-lg`). Delivers clean, purposeful corners that harmonize with dense UI layouts.
- **Surfaces & Cards:** 12px (`--radius-surface`) for book cards, dialog frames, and dock panels — the `xl` rung; `--radius-xl` is the same 12px tier under its Tailwind scale name, so the scale utility and the surface token agree.
- **Radius rule (D7):** call sites spell the role token (`rounded-[var(--radius-...)]`) or `rounded-full` for pills; bare `rounded`, the Tailwind radius scale (`rounded-lg` and kin) and arbitrary px radii are banned by the corpus ratchet in `web/lib/tokens.test.ts` (asserted at zero corpus-wide since 2026-12-14, STOP item 5; no baseline retained, see Motion). **Radii reconciliation D7 vs D15 (settled 2026-12-14, owner-approved):** D7's decision parenthetical (control 4 / surface 8) carried the pre-D15 prose; D15 of 2026-12-13 rules the radii drift prose-to-code with no code-to-prose reversal, so the ladder stays the gated code's sm/control/surface 4/8/12 px with `xl` aliasing the surface tier, and no token definition moves. The micro-type, shadow and radii patterns reached corpus-wide zero with the follow-up (#1406, STOP item 5 on #1403) burned down on 2026-12-14 — every pattern is asserted at zero (BookCover at zero on every pattern). Cover edge radii ride `--cover-radius-*`.
- **Chips, Badges & Avatars:** Fully rounded pill shapes (`9999px`) to create clear differentiation between interactive containers and contextual metadata pills.
- **Book Cover Geometry:** Hard-edged physical proportion adhering to an authentic `3:4` vertical aspect ratio with an embossed 5px left spine treatment and 1px inset margin.

## Page Patterns, Chrome and Feedback

The decided patterns the capability seams build to (owner decisions
D1-D10, recorded 2026-12-13). Each pattern names its landing task where
the decision already assigned one; the norm here is the authority, the
task is only the order of work.

### Page header, titles and landmarks (D1, D2)

- **One visible h1 per view.** Hub and subbar pages carry their h1 visibly
  in the page header — the knowledge graph and dossiers pages carry it in
  the SubBar chip via the SubBar `heading` variant (Task 7; Task 8 planning pages reuse
  the mechanism); a screen-reader-only h1 is reserved for states with
  no visible header of their own (loading and error faces). The setup
  wizard's `WizardHeader` owns the setup h1 and step h1s are demoted to
  step titles (Task 10). **ZenMode is the documented exception:** it keeps
  its own h1 inside the writing surface.
- **Exactly one banner `<header>` per view, exactly one `<main id="main">`.**
  Raw header elements may nest per component, but the ARIA banner count is
  one; the boot branch and the settled chrome keep the single `id=main`
  contract as mutually exclusive source sites. The setup wizard's
  standalone headers instead carry an explicit `role="banner"` because
  the shell's single `<main>` wraps them and scopes a bare `<header>`
  to generic (Task 10; axe-clean, the hierarchy oddity accepted and
  recorded at branch close).
- **TopBar titles consolidate on the hook (D1a).** The TopBar's four faces
  (book, settings, statistics, shelf) read through `usePageTitleValue()`;
  the hook is consumed, never a dead claim beside computed faces (Task 5).
  There is no Breadcrumb component; the workspace ribbon survives as the
  designed second level inside the writing workspace (Task 6), not as a
  duplicate of the TopBar hierarchy.
- **German sentence case (W1, under D2).** User-visible German headings,
  labels and buttons use sentence case throughout — "Das Bücherregal",
  "Neues Buch anlegen" — with German noun capitalisation kept. Chicago
  Title Case and all-lowercase styling are not used. Eyebrow micro-labels
  are the one tracked-uppercase convention (see Typography).

### Skip link (D5)

The settled chrome renders a skip link as its first focusable element,
pointing at `#main`; on standalone setup routes it points at the
`#skip-destination` sentinel each banner header renders last, so the
next Tab reaches route content instead of banner controls — the
single `<main>` landmark is preserved either way. The transient boot
branch renders none. The element
lands with the shell pattern (Task 5) and is proven by the first-Tab
reachability assertion there. This entry is the norm; the settled-only
placement is the decision.

### Touch targets (D3)

- **24px minimum for every interactive target** (both dimensions), the
  WCAG 2.5.8 floor. The button ladder (28/32/36/40px) sits above it.
- **Dense-row exception:** in a dense row (tree rows, icon clusters) the
  glyph box may be smaller than 24px only where the hit area — padding or
  an invisible extension — still measures at least 24px in both
  dimensions. The exception shrinks the artwork, never the target.
- The minimum is a norm, not a token: the Task 4 primitives enforce it in
  their default heights and hit areas (with target-size tests), and the
  seam migrations inherit it. No touch-minimum token exists unless a
  primitive genuinely needs one.

### Motion (D4)

One global guard in `web/globals.css` collapses animation and transition
durations under `prefers-reduced-motion: reduce`. Motion CSS cannot reach
(JS-driven animation) respects the same preference inside the primitives
(Task 4) — per-component guards never replace the global one.

**Transitions name their properties (#1388).** A transition spells the
properties it animates — `transition-colors`, `transition-shadow`,
`transition-[width,translate,visibility]` — never `transition-all`,
which would also animate whatever a later edit adds to the same class
list, silently and usually at layout cost. The corpus ratchet in
`web/lib/tokens.test.ts` held the existing sites at their Task 4
baseline (upper-bound: cleaning a site never failed, adding one did),
and each seam burns its own sites down in Tasks 5-10 — 16 sites in
13 files remained after the Task 10 setup seam on 2026-12-14 (34 sites in
19 files after the Task 9 settings seam, 38 sites in
23 files after the Task 8 planning seam, 51 sites in
31 files after the Task 7 knowledge seam, 62
sites in 38 files after the Task 6 writing seam, 71 sites in 43 files
after the Task 5 shell seam); Task 11 (2026-12-14) burned the remaining 16 sites in 13 writing
files to zero, deleted the transition-all baseline entries and
asserts zero corpus-wide — any new transition-all fails the
ratchet. The other ratchet patterns (micro-type, shadows, radii, rgba-literals)
reached corpus-wide zero in the 2026-12-14 follow-up ordered at this
wave's merge STOP gate (item 5): the retained upper-bound baseline
was burned down and deleted, and every pattern is now asserted at
zero in `web/lib/tokens.test.ts` — any new occurrence fails. There is no standing exception. The two IconRail
layout-morph sites (the brand tile and the initials chip, whose width,
height and colour morph together on rail state) were baselined until
the Task 5 shell seam replaced `transition-all` with the enumerated
property lists — a named, dated deferral inside the baseline, not a
retained `transition-all` permission.

### Focus (retained, with the editor exception)

Every interactive element carries the shared `FOCUS` ring from
`web/ui/card.tsx` (`focus-visible` outline + ring in the focus token);
local copies of the ring string are deduped debt, not variants. The sole
exception is the manuscript editor: `.ProseMirror:focus` removes the
outline because the wrapper carries the ring, with its forced-colors
exception documented beside it in `globals.css`.

### Forms (D8)

The shared Input primitive enforces the form standard: the invalid state
(`aria-invalid`) and `aria-describedby` are always wired to both the hint
and the error element, with the error placed beside the field. The norm
is stated here; the primitive lands in Task 4 and the standard is applied
in Tasks 6-10. Hand-wired forms that drop the description on error (the
hint-only wiring) are defects against this norm. **Retained
deviation (W8, recorded at branch close, Task 11):** the setup
wizard's step-continue buttons stay disabled until their step validates
rather than submitting into a first-error focus moment. They are
navigation gates, not form submits; enabling them would need
per-step error surfaces. Recorded as retained — not closed as done —
and it returns only with its own scope and strings.

### Toast vs inline feedback (D9)

Toast is for transient confirmations and recoverable operation failures
(including the error tone, Task 4). Inline `role="alert"` feedback is
exclusively for form-field and page-state errors. Applied in Tasks 5-7,
the tasks that own the toast consumers and workspace inline states.

### Dialogs, menus and empty/loading/error states (D6 pattern owners)

Dialogs, menus, SubBar and the empty/loading/error family are shared primitives
in `web/ui/` (Task 4): one modal trap with Escape and focus return, the
copied keyboard walks, one SubBar replacing the hand-rolled subnav blocks,
one spinner and one empty/error family. Capability
surfaces consume them; a new hand-rolled scrim, menu walk or pulse-loader
spelling is drift against this norm, caught at seam review.

Migration record (#1397): the Dialog gained per-string replacement class
slots (panel, scrim, heading, cross, header, footer, children, beside-group
and leading column), width-by-panel-string, a disableable cross, badge
placements (`above`/`beside`/`leading`), a discriminated heading contract
(custom heading = `ReactElement` + required `headingId`; explicit
`descriptionId` honoured for caller-rendered bodies), pinned layout, a
`suspended`/inert contract, pick-dependent `returnFocusId`, and
`closeContent`; the Menu gained portal placement (`below`/`right` with
viewport clamps), busy and checked rows, staged confirm (door walk, busy
phase, controlled stage), selection semantics (`keepOpenOnSelect`,
focus-loss to trigger) and `role="menu" | "dialog"`; Button gained opt-in
`busyLabel`. Every bespoke scrim dialog and trigger-opened menu in
knowledge, planning, settings, writing and the shell now rides these
primitives, faces preserved class-for-class via the replacement slots
(sanctioned deltas are recorded in the migration spec, section 3).

Retained bespoke surfaces, by name — these are not drift, and each reopens
only on its trigger: the knowledge graph edge popover (anchored non-modal
dialog card, focus own to the edge; revisit if the graph gains a modal edge
editor); SceneSplit's in-editor panel and ShelfSearch's filter popover
(non-modal, no scrim exists to own; revisit if either becomes modal);
ZenMode (full-screen room swap, no scrim or panel; revisit if it gains a
scrim); the prompts inline reset span (not a dialog surface; revisit if
reset becomes modal); the rail drawer and the workspace mobile drawer
(edge-anchored side drawers with caller-owned trap composition; revisit if
either becomes a centered modal); the setup continue doors
(validation-gated faces, no busy swap; revisit if a continue door gains a
busy state); and BookSettings' LoadingPanel (loading face binds no keys
today, so no Dialog is mounted while loading).

### Contrast bound (D10)

Muted text on the soft wash (4.46:1 light, 3.99:1 dark) and the outline
hairline (4.05:1 / 2.25:1) sit below AA under a **bounded, documented
exclusion**: it covers only genuinely secondary muted text (hints, meta)
and the non-information hairline. Anything carrying meaning moves to a
passing pair — foreground ink on the soft wash and muted on background,
panel, card and the lowest surface all clear AA and are gated in
`web/lib/tokens.test.ts`. The exclusion is measured and named there,
never a silent moat.

## Components

### Buttons
- **Primary:** Terracotta fill (`#743B1F` / `#D39562`), text `#FAF8F5` / `#1D140D`, height on the ladder (28/32/36/40px for `h-7`/`h-8`/`h-9`/`h-10`), radius by role (see Shapes). Focus visible: 2px ring in amber (`#8F4622` / `#F2AD73`) with 1px offset.
- **Height ladder (D15):** interactive heights step 28/32/36/40px; no height below the 24px touch minimum (see Page Patterns).
- **Secondary:** Surface fill `#FFF8F2` / `#211F1A` (`--card`), 1px border `#E0DEDA` / `#35332D`, text `#24211C` / `#DFDEDA`. Hover: background shifts to `bg-soft`.
- **Ghost:** Borderless, text muted, hover: `bg-soft` fill and text switches to foreground.
- **Destructive:** Bordered in `#AC3031`, subtle tint on hover, clear warning feedback.

### Form Inputs & Select Controls
- Native unstyled HTML widgets are strictly banned.
- Custom input shells: fixed 28px height, 1px border `#E0DEDA` / `#35332D`, background `#FFFFFF` / `#211F1A`, horizontal padding 8px.
- Focus: replaces default browser ring with `outline: none`, border color `#8F4622` and a warm 2px amber glow ring.
- Select elements: custom chevron SVG aligned right, uniform 28px height, structured option menus matching palette surfaces.

### Book Covers & Shelf Cards
- **Fully tokenised (D11, no exception):** grounds and inks, the spine creases (`--cover-crease` / `--cover-crease-pale`), the dark rim (`--cover-rim`), the tactile shadow (`--cover-shadow`), the micro-type scale (`--cover-font-*`) and the right-edge radii (`--cover-radius-*`) all live in `web/globals.css`; `BookCover.tsx` carries no literal colour-mixing or arbitrary type or radius utility. The values are the cover-system spec's colours, tokenised — appearance is preserved. **Cover-shadow alignment (2026-12-14, owner-approved):** `--cover-shadow` follows the standard shadow mechanism `--shadow-card` uses — `light-dark()` carries each layer's colour only (CSS Color 5) — generalised with transparent halves: each theme's spec geometry (light `0 1px 2px` / `0 4px 12px`; dark `0 2px 4px` / `0 8px 24px`) rides its own layers, transparent in the other half, so the spec's per-theme geometry renders in both themes with valid CSS and no deviation remains. The colours are the spec's verbatim; the light appearance is unchanged and dark gains the spec's deeper contact shadow. Pinned in `web/lib/tokens.test.ts`.
- Procedural styling based on tone:
  - **Sepia:** Deep terracotta ground, 1px gold inset frame at 5px offset, 5px left embossed spine strip, bottom-aligned title in EB Garamond.
  - **Pale:** Stone linen ground, top-left uppercase tracked eyebrow, bottom-aligned title.
  - **Ink:** Midnight charcoal ground, subtle 60% opacity metadata, centered title.
- Card Footer: Sub-metadata row displaying chapter count, word count in tabular figures, and status pill.

### AI Consistency Inspector & Finding Cards
- Structured diagnostic card with a 1px border, top highlight rule indicating severity (`warning` amber or `danger` rust).
- Displays clear conflict title (e.g. *"Forschungsstation: 7 gegen 9"*), side-by-side quote excerpts from earlier chapters, and an action bar with two explicit choices: **Übernehmen** (Primary Terracotta) and **Verwerfen** (Secondary Ghost).

### Ghost Text Streaming (Inline AI Assistant)
- In-flight AI completions stream directly into the prose editor styled with 50% opacity and a warm sepia tint.
- Trailing keystroke badge: `[Tab]` to accept, `[Esc]` to dismiss.

### Command Palette (⌘K)
- Centered modal sheet with top offset (10vh), width 576px (max-w-xl).
- Zero-border search field with live focus, categorized search sections (*Kapitel*, *Wissens-Graph*, *Szenen*, *Befehle*), and keyboard navigation hints embedded in physical keycap badges.