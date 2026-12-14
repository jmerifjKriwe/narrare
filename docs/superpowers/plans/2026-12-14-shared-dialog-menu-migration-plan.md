# Shared Dialog/Menu Migration (Issue #1397) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Extend the shared Dialog/Menu/Button primitives by the verified #1397 shape gaps and migrate every shape-compatible bespoke dialog/menu onto them, preserving each face (replacement class slots) and behaviour, with E2E legs green per touched capability.

**Architecture:** Primitives first (Tasks 1-2, beside tests pinning trap/Escape/focus/width/badge/suspended/portal/staged-confirm/busy), then one migration seam per surface (Tasks 3-11), DESIGN.md retention entries + final gates (Task 12). A task is a seam: surface + retired shell + its E2E leg in the same commit(s). Implementers never commit; each diff is independently reviewed (read-only plan session) and committed only after APPROVE, then pushed. Implementer and reviewer models are named at each dispatch from the dispatching developer's local assignment (developer-local configuration — concrete pins never live in this shared plan) and recorded in the ledger; reviews run in separate read-only plan sessions on the reviewer role's assigned model.

**Tech Stack:** React 19 + TypeScript (Vite, vitest beside tests), Tailwind tokens via `web/globals.css`, Playwright E2E legs per capability, `just check|test-frontend|test-docs|test-e2e|verify`.

**Spec:** `docs/superpowers/specs/2026-12-14-shared-dialog-menu-migration-design.md`

## Global Constraints

- No new visual design: migrated faces are class-identical via replacement slots except the spec §3/§4 sanctioned deltas (Button door face, cross `disabled:` variants, walk completion, shell scrim tab stop, BookSettings loading exception). A face that cannot be preserved is a STOP (`needs-decision`), never a silent restyle.
- No new route, endpoint, schema or capability; no backend change. No new user-visible strings: busy labels, confirm titles/bodies/labels reuse exact current strings from their surfaces/catalogs; `web/ui` gains no default label strings (Constraints rule 5).
- Lane A new-leg requirement: discharged by new/updated assertions on existing legs per the surface-to-E2E map in each task (spec §1); beside pins (face classes + focus) are written before each swap and are the seam's preservation gate.
- Gates serial with logs saved and read — never concurrent E2E legs on one machine; a gate counts only when its output was read.
- Commits land spec §3's sanctioned observable deltas as `fix` with a real single-line `User-visible:` (Tasks 3, 4 Button-footer face/spinner; 6, 7 Button doors; 8 overscroll; 9 walk completion; 10 shell tab stop + overscroll) and everything else hidden-type (`refactor`/`chore`/`test`, Tasks 1, 2, 5, 11, 12) with the standard `Assisted-by:` trailer naming the model that made the commit. Any observable delta beyond the sanctioned list STOPs the seam before committing. Every replacement Dialog panel/scrim string carries `[overscroll-behavior:contain]`, pinned in beside tests. No `--no-verify`, no force push. Push the branch after every approved task; open the PR against `main` right after Task 1 (plain-language title, body updated per seam) and keep it current; final body carries `Closes #1397`, gates read, review verdicts, owner STOP items. STOP before merge.
- Claim hygiene: `#1397` carries `status: in-progress` (applied before Task 1).

## Review Focus

- Focus trap or landing/return breaks silently at migration (Escape refusal, safe-answer-first, retired-opener survivor, pick-dependent return, suspended re-focus without firing return, shell `#main` fallback) — a user-visible keyboard trap-out is the shipped-mistake cost.
- Replacement-vs-append: any surface ending with two same-property utilities (two `max-w-*`, `p-6` + `p-4`) renders stylesheet-order-dependent; reviewers grep the diff for paired conflicts.
- Portal Menu: outside-press or Escape steals focus to the wrong target, or the panel flips/clamps off-viewport at small widths; ShelfQuickMenu must stay non-portal with its resize-only clamp behaviour.
- Staged confirm: landing on the wrong door, lost title/body copy, error-retry failing to reopen at the confirm stage, or Confirm firing without the busy hold (trigger hold + `closeDisabled`).
- Busy label: a swapped label (spinner text, `…`, saving/probing words, waiting meta) changes or vanishes.
- Filmed faces (EntityCreateDialog, planning remap/scene dialogs, AiOffDialog, TreeMenu trigger in writing-continuation) change pixels — the seam commit must then carry `Demo videos: regenerate`.

---

### Task 1: Extend shared Dialog + Button busyLabel (no capability migration)

**Files:**
- Modify: `web/ui/dialog.tsx`, `web/ui/button.tsx`
- Test: `web/ui/dialog.test.tsx`, `web/ui/button.test.tsx` (extend; AiOffDialog consumer tests pass unmodified except any header-wrapper structural pin, updated with reason recorded — DOM loses the wrapper div, face identical, spec §4)

**Interfaces:**
- Consumes: current `Dialog` props and `useModalKeys` (`enabled` suspends trap only).
- Produces (all optional, defaults = today's render; the cross default string additionally gains `disabled:cursor-not-allowed disabled:opacity-50`):
  - `Dialog(panelClassName?: string /* REPLACES the whole panel class string (widths ride here) */, scrimClassName?: string /* REPLACES scrim string */, headingClassName?: string /* REPLACES <h2> string */, crossClassName?: string /* REPLACES cross string */, closeContent?: ReactNode /* replaces the cross glyph node; default 14px cross icon */, headerClassName?: string /* REPLACES heading-row string */, footerClassName?: string /* REPLACES footer wrapper string */, childrenClassName?: string /* pinned only; REPLACES children region string */, closeDisabled?: boolean, badge?: ReactNode /* caller's node rendered bare, no wrapper classes */, badgePlacement?: "above" | "beside" | "leading" /* default "above" */, headingId?: string, descriptionId?: string, headingGroupClassName?: string /* REPLACES beside-group string */, leadingColumnClassName?: string /* REPLACES leading column string */, heading branch: heading: ReactElement + REQUIRED headingId (caller's node carries that id); title branch: title: string, heading?: undefined, topSlot?: ReactNode, suspended?: boolean, returnFocusId?: () => string | null /* read through a ref: fresh identity per render never moves focus */, layout?: "scroll" | "pinned" /* default "scroll" */, closeButtonRef?: RefObject<HTMLButtonElement | null>, ...existingProps)`
  - `suspended`: trap `enabled && !suspended`; scrim `aria-hidden` + `pointer-events-none`; panel `inert`; on true→false landing re-runs (initialFocusRef → first non-close → panel) and suspending itself never fires the unmount return.
  - Unmount return precedence: `returnFocusId` (latest callback from a ref updated each render; identity changes never re-subscribe or move focus) → retired+`survivorFocusId` → `openerId` → mount capture.
  - Heading row renders only when `showCloseButton` or a beside/leading badge is present; with neither, the heading is a bare block (centred confirm faces keep alignment). Explicit `descriptionId` is always honoured on `aria-describedby` (caller-asserted body node, e.g. inside `children`); the generated describedby id is set only when the primitive renders the description. `layout="pinned"` default strings: panel `flex max-h-[calc(100dvh-2rem)] flex-col overflow-hidden w-full max-w-lg rounded-[var(--radius-surface)] border border-border bg-card shadow-overlay [overscroll-behavior:contain]`; header row `flex shrink-0 items-start justify-between gap-2 px-6 pt-6`; children `min-h-0 flex-1 overflow-y-auto px-6 py-4 [overscroll-behavior:contain]`; footer `flex shrink-0 items-center justify-end gap-2 border-t border-rule px-6 py-4`. Scroll layout unchanged.
  - `Button(busyLabel?: ReactNode)`: busy renders spinner + (`busyLabel ?? children`); non-busy unchanged.

- [ ] **Step 1: Write failing beside tests:** `panelClassName` wholesale replacement incl. width (default panel classes absent, caller's `max-w-sm` present); `scrimClassName`/`headingClassName`/`crossClassName` replacement wins; `closeContent` node renders instead of the glyph; `closeDisabled` (button `disabled`, click suppressed); badge above/beside/leading placement (bare nodes; beside grouped via `headingGroupClassName`, leading column via `leadingColumnClassName`), incl. leading without cross; `headingId`/`descriptionId` overrides drive `aria-labelledby`/`aria-describedby` (explicit descriptionId honoured even when no description node renders; generated describedby only with rendered description); `heading` branch (ReactElement + required headingId) replaces `<h2>`; no-cross bare heading (no flex header row in the panel); suspended (Escape stood down, panel `inert`, scrim `aria-hidden`/`pointer-events-none`, suspend fires no return focus, unsuspend re-lands on `initialFocusRef`); `returnFocusId` precedence + `null` fall-through + identity stability (rerender with a fresh callback identity never moves focus; unmount uses the latest callback); pinned structure classes; `closeButtonRef`; Button busyLabel swap + default-unmoved label.
- [ ] **Step 2: Run to verify failure:** `pnpm --dir web exec vitest run ui/dialog.test.tsx ui/button.test.tsx`.
- [ ] **Step 3: Implement** per Interfaces (verify React 19 `inert` typing; fallback: ref callback setting the property — record choice in report).
- [ ] **Step 4: Run green:** same command + `ui/aiOffDialog.test.tsx`; full `just test-frontend`; `just check`. Logs saved+read.
- [ ] **Step 5: Commit gate:** independent review → APPROVE → commit `refactor(web): extend shared Dialog variants and Button busy label` + trailer; push; open PR (plain title e.g. `Migrate bespoke dialogs and menus onto the shared primitives`).

### Task 2: Extend shared Menu (portal, busy, staged confirm, roles, controlled stage)

**Files:**
- Modify: `web/ui/menu.tsx`
- Test: `web/ui/menu.test.tsx` (extend; existing cases pass unmodified)

**Interfaces:**
- Consumes: current `Menu`/`MenuEntry`/`menuWalkIndex`; forcing surfaces read first: `ShelfQuickMenu.tsx` (confirm stage focus/copy at `:35,:255`, busy rows `:125-133`, trigger hold `:362`, closed-menu error notice + retry `:498`), `TreeMenu.tsx` (portal dock/flip `:87-93,:187`, `role="dialog"` `:191`, triggerId handoff `:173`), `IconRail.tsx` (portal clamp `:294-302`, panel body states), `language.tsx` (radio items `:634-635`).
- Produces:
  - Entry item gains `busy?: boolean`, `busyLabel?: ReactNode`, `checked?: boolean` (menu role: `menuitemradio` + `aria-checked` + `checkedIndicator` node, default the existing `check` glyph `web/ui/icons.tsx:87` at 14px), `refCb?: (node: HTMLButtonElement | null) => void` (caller row handle, e.g. ShelfQuickMenu export focus-restore), `keepOpenOnSelect?: boolean` /* default false; selection semantics per spec §5 */, `confirm?: { title: ReactNode; body?: ReactNode; confirmLabel: ReactNode; cancelLabel: ReactNode /* required, no default */; onConfirm: () => void; closeOnConfirm?: boolean /* default true */; initialFocus?: "confirm" | "cancel" /* default "confirm" */; busy?: boolean; busyLabel?: ReactNode; icon?: ReactNode }`. New entry type `content` `{ type: "content"; key: string; content: ReactNode }` renders bare with no wrapper classes (IconRail panel body states).
  - `Menu(role?: "menu" | "dialog" /* default "menu"; trigger aria-haspopup mirrors it; menuitem roles only under "menu" */, portal?: boolean /* default false */, portalPlacement?: "below" | "right" /* default "below" */, closeDisabled?: boolean, triggerDisabled?: boolean /* aria-disabled + activation guard, trigger stays focusable */, triggerId?: string, triggerTitle?: string, showTriggerIndicator?: boolean /* default true */, checkedIndicator?: ReactNode, triggerClassName?: string | ((s: { open: boolean }) => string) /* REPLACES trigger string; function result is the whole string, plain string replaces the base and primitive state suffixes still append */, panelClassName?: string /* REPLACES panel string; switches with controlled stagedConfirmKey; when given, legacy className append + align's class positioning are ignored (portal mode: align still selects the below anchor) */, itemClassName?: string | ((s: { key: string; index: number; active?: boolean; checked?: boolean; busy?: boolean; disabled?: boolean }) => string) /* REPLACES item row string, same fn/string semantics; key/index carry per-item identity (ShelfQuickMenu tones) */, wrapperClassName?: string /* REPLACES wrapper string */, separatorClassName?: string /* REPLACES separator string */, headerEntryClassName?: string /* REPLACES header-entry wrapper string */, metaClassName?: string /* REPLACES meta span string */, stageClassName?: string, stageDoorsClassName?: string, confirmClassName?: string | ((s: { busy: boolean }) => string), cancelClassName?: string | ((s: { busy: boolean }) => string) /* four stage-chrome REPLACEMENT strings; door slots take busy state (ShelfQuickMenu confirm-door opacity-60 tail) */, portalGap?: number /* default 4; portal offset from the trigger edge */, panelStyle?: CSSProperties /* applied to the panel (non-portal: e.g. ShelfQuickMenu's measured resize-clamp offset, computed by the caller as today; portal mode: computed left/top win, other caller properties such as TreeMenu's fixed 192px width apply) */, open?: boolean, onOpenChange?: (open: boolean) => void, stagedConfirmKey?: string | null, onStagedConfirmKeyChange?: (key: string | null) => void, ...existingProps)` — defaults reproduce today's render/walk.
  - Portal: `createPortal` to body, `position: fixed` from trigger rect on open + scroll/resize re-measure — `below`: anchored per `align` (start: panel left = trigger left; end: panel right = trigger right, TreeMenu's dock), top = `rect.bottom + portalGap`, flipped above (bottom = `rect.top - portalGap`, flipped panel top floored at 8px) when `rect.bottom + portalGap + panelHeight > innerHeight - 8`, left then clamped to `[8, innerWidth-8-panelWidth]`; `right`: left = `rect.right + portalGap` then clamped horizontally into `[8, innerWidth-8-panelWidth]`, top = trigger top clamped so the panel stays in the viewport vertically; outside press checks trigger + panel refs.
  - `closeDisabled` guards Escape-close, outside-close, trigger-toggle-close and Tab-from-row; item select still fires `onSelect` but does not close. Staged view: `confirm.icon` roundel + `confirm.title` node + `confirm.body` node inside `stageClassName`, doors row `stageDoorsClassName` with `cancelClassName`/`confirmClassName` doors; focus lands per `initialFocus` on stage open; Cancel/Escape-in-stage → list + focus originating item (ignored entirely while `confirm.busy`, outside press likewise); Confirm → `onConfirm()`, closes iff `closeOnConfirm` (busy is always false at click time, so the busy phase is caller-owned: ShelfQuickMenu passes `closeOnConfirm: false` and closes via controlled props when the write settles); while `confirm.busy` the stage stays with both doors disabled and spinner + `busyLabel ?? confirmLabel` on the confirm door. Stage structure: `confirm.icon` beside one block wrapper holding title over body (pinned in tests). No ArrowLeft/Right stage keys.
  - Controlled `open`/`stagedConfirmKey`: caller state wins when the prop is defined; transitions always reported via the callbacks (error-retry reopens directly at the confirm stage).

- [ ] **Step 1: Write failing tests:** busy entry (disabled/`aria-busy`/spinner/`busyLabel`, skipped by walk); checked radio semantics + `checkedIndicator` override; `refCb` receives the row node; bare `content` entry renders node without wrapper classes; `closeDisabled` blocks Escape/outside/trigger-toggle/Tab-from-row; `triggerDisabled` guards activation, trigger focusable with `aria-disabled`; staged flow (icon/title/body rendered with title+body in one block wrapper beside the icon, door slots receive busy state, focus on confirm by default and on cancel when asked, Cancel returns + refocuses item, Escape-in-stage returns without closing, Confirm closes by default, `confirm.busy` keeps stage with both doors disabled + spinner on confirm door); controlled stage (parent sets `stagedConfirmKey` → panel opens at stage); controlled `open` + `onOpenChange` sequence; portal below (flip above bottom-edge trigger, stubbed rects) and portal right (docked beside trigger, vertically clamped, and horizontally clamped with a trigger stubbed at the right viewport edge); keepOpenOnSelect select stays open, default select under `closeDisabled` fires onSelect but stays open, focused row becoming disabled moves focus to trigger, busy-stage Escape/outside ignored; press inside portal panel does not close; `role="dialog"` (trigger `aria-haspopup="dialog"`, panel `role="dialog"`, rows carry no `menuitem`); `panelStyle` applied to the non-portal panel; state-function slots (item fn receives key/index/active/checked/busy/disabled; string form appends the disabled suffix); separator/header/meta replacement strings; `panelClassName` switching with `stagedConfirmKey`; replacement slots win wholesale; `showTriggerIndicator={false}` drops the chevron.
- [ ] **Step 2: Run to verify failure:** `pnpm --dir web exec vitest run ui/menu.test.tsx`.
- [ ] **Step 3: Implement** per Interfaces; record in the report any ShelfQuickMenu/TreeMenu/IconRail face detail the API cannot host (STOP, do not restyle).
- [ ] **Step 4: Run green:** menu + modalKeys tests; full `just test-frontend`; `just check`.
- [ ] **Step 5: Commit gate:** review → APPROVE → commit `refactor(web): extend shared Menu with portal, busy, staged confirm and roles`; push; update PR body.

### Task 3: Knowledge — migrate Modal families onto Dialog

**Files:**
- Modify: `app/capabilities/knowledge/web/dialogPrimitives.tsx` (retire Modal shell; keep FormHeader (minus its cross), ConfirmBadge, FormFooter/ConfirmFooter faces as slot content), `entityDialogs.tsx`, `relationDialogs.tsx`, `documentDialogs.tsx`, `entityCreate/EntityCreateDialog.tsx` as needed
- Test: `crudDialogs.test.tsx`, `EntityCreateDialog.test.tsx` (beside pins)

**Interfaces:**
- Consumes: Task 1 Dialog — bespoke panel string via `panelClassName` (exact current classes incl. `max-w-sm`/`max-w-xs`/`max-w-xl`, plus explicit `[overscroll-behavior:contain]` — the exported consts do not carry it, the bespoke Modal appended it at render; pin asserts it), `closeDisabled={held}` on the Dialog-rendered cross (FormHeader's own cross is deleted, no second cross), badge placements (ConfirmBadge above; source badge beside), `headingClassName` serif FormHeader face replaced-string, `headingId` + `descriptionId` overrides (bespoke `bodyId` prop maps to `descriptionId`), `initialFocusRef`, `openerId`/`retiredRef`+`survivorFocusId`, `refusal`, `scrimTestId="modal-scrim"` (knowledge Modal's fixed testid); Button `busyLabel` footers with exact current labels, footer pairs migrating together at the nearest rung (`fix` delta, spec §3(a)).
- Produces: no bespoke scrim/panel shell remains in knowledge dialogs; graph edge popover untouched (spec §6).

- [ ] **Step 1: Face/focus pins first:** extend beside suites asserting current panel class strings, heading classes/ids, cross disabled+classes, badge placement, busy-label text, landing/return targets — green today, must stay green after the swap.
- [ ] **Step 2: Migrate** each family; delete the bespoke Modal; preserve testids, scrim-dismiss guard, dirty/busy holds, retired-opener rule.
- [ ] **Step 3: Run green:** beside suites; `just check`.
- [ ] **Step 4: E2E map:** `just test-e2e knowledge` serial, log read (at minimum graph, dossiers, entity_create, entity_interview files). New assertions: edit-dialog cross disabled while dirty and busy footer label swap (graph leg). Confirm EntityCreateDialog face class-identical (filmed) — else footer on this commit.
- [ ] **Step 5: Commit gate:** review → APPROVE → commit `fix(knowledge-web): migrate dialogs onto shared Dialog` with `User-visible: Knowledge dialog buttons now use the shared button face, with its spinner while saving.`; push.

### Task 4: Planning — migrate timeline + storyboard Modals onto Dialog

**Files:**
- Modify: `timelinePrimitives.tsx`, `storyboardPrimitives.tsx`, family files (`eventDialogs.tsx`, `sceneEditDialog.tsx`, `linkDialog.tsx`, `remapDialog.tsx`, `confirmDialogs.tsx`) as needed
- Test: `timelineDialogs.test.tsx`, `storyboardDialogs.test.tsx`

**Interfaces:**
- Consumes: Task 1 Dialog — `panelClassName` exact strings (`max-w-sm`/`max-w-xs`/`max-w-md`, plus explicit `[overscroll-behavior:contain]` — consts do not carry it, the bespoke Modals appended it at render; pin asserts), `closeDisabled={held}` on the Dialog cross (bespoke FormHeader crosses deleted), `suspended` for the timeline stacked confirm, `returnFocusId` callback for storyboard link pick, `headingId`/`descriptionId` overrides, ConfirmBadge slot, `scrimTestId` mapping; Button `busyLabel` footers, exact labels, pairs at nearest rung (`fix` delta).
- Produces: both bespoke Modals retired; suspended inert/refocus and pick-dependent return identical and pinned.

- [ ] **Step 1: Pins first:** suspended contract (inert/hidden/pointer-events, trap stood down, re-focus on unsuspend, no return-focus on suspend), link-dialog return-to-pick, widths, held cross, busy labels, face class strings.
- [ ] **Step 2: Migrate** timeline then storyboard; delete both Modal shells (keep face helpers as slot content).
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** `just test-e2e planning` serial, log read (timeline, storyboard, drill_in at minimum). New assertions: stacked confirm suspends the editor dialog (timeline leg) and link-dialog closing returns focus to the picked scene (storyboard leg). Remap/scene faces filmed — class-identical or footer on this commit.
- [ ] **Step 5:** Review → APPROVE → commit `fix(planning-web): migrate timeline and storyboard dialogs onto shared Dialog` with `User-visible: Planning dialog buttons now use the shared button face, with its spinner while saving.`; push.

### Task 5: Settings — DeleteConfirmDialog onto Dialog

**Files:**
- Modify: `app/capabilities/settings/web/ai-rules/DeleteConfirmDialog.tsx`
- Test: new beside pin `DeleteConfirmDialog.test.tsx` (or the owning ai-rules suite) + `SettingsPage.test.tsx`, ai-rules suites re-run

**Interfaces:**
- Consumes: Task 1 Dialog — `role="alertdialog"`, exact bespoke panel string via `panelClassName` (`max-w-sm` face), `showCloseButton={false}`, `scrimDismiss={false}`, badge = danger roundel with `badgePlacement="leading"` (icon left of the grouped title+description column; caller-owned body route — heading+body as one fragment node in the column with explicit `descriptionId`, since the description string has no class slot), `headingId`/`descriptionId` overrides from current `useId`s, `initialFocusRef` = safe-answer cancel, `openerId` return, footer doors keep current faces (shared Button only where class-identical; no busy state exists today — none added).
- Produces: DeleteConfirmDialog shell retired; AiOffDialog untouched.

- [ ] **Step 1: Pins first:** alertdialog labelling, safe focus, no scrim dismiss, no cross, face classes, opener return.
- [ ] **Step 2: Migrate** the shell only.
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** delete drivers `test_ai_rules_e2e.py` + `test_embedding_profiles_e2e.py` (provider/model/profile deletes ride these; `test_provider_models_e2e.py` has no delete flow) + `test_no_ai_ai_rules_e2e.py` (AiOffDialog regression, both paths); logs read. New assertions: delete confirm lands focus on cancel and ignores scrim clicks (ai_rules leg).
- [ ] **Step 5:** Review → APPROVE → commit `refactor(settings-web): migrate DeleteConfirmDialog onto shared Dialog`; push.

### Task 6: Settings — busy-label save/probe doors onto shared Button

**Files:**
- Modify: profile form, `UpdatesSection`, `AtelierDefaultsForm`, providers/models sections, endpoint form card (exact paths from wave Task 9 report)
- Test: owning beside suites (`SettingsPage.test.tsx`, `AtelierDefaultsForm.test.tsx`, `UpdatesSection.test.tsx`, ai-rules suites)

**Interfaces:**
- Consumes: Task 1 Button `busy` + `busyLabel` with each door's exact current busy word; sanctioned Button-face delta (spec §3) applies; size = nearest rung per spec §3(a) (paired cancel stays variant="secondary"); variant/className otherwise preserved.
- Produces: no hand-rolled busy label swap remains on those doors; labels byte-identical.

- [ ] **Step 1: Pins first:** per-door measured height, label pair (idle/busy), disabled gating, spinner presence after migration; inventory doors in report.
- [ ] **Step 2: Convert** each inventoried door at its nearest rung (measured heights pinned in Step 1; 1-2px change is sanctioned delta (a), footer pairs together at one rung); a door needing >2px, or changing label/gating, is reported STOP, not restyled.
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** `just test-e2e settings` serial, log read. New assertions: save doors show spinner + busy word while saving (settings/ai_rules legs).
- [ ] **Step 5:** Review → APPROVE → commit `fix(settings-web): busy doors use shared Button busy label` with `User-visible: Save and probe buttons now show the shared spinner with their working label while running.`; push.

### Task 7: Setup — busy probe/download/retry doors onto shared Button

**Files:**
- Modify: `LlmFace.tsx`, `EmbeddingFace.tsx` busy doors only (continue doors retained per spec §6)
- Test: `steps/{Basis,AiRules,Structure,Connection,Provisioning}Step.test.tsx` re-run

**Interfaces:**
- Consumes: Task 1 Button `busyLabel`, exact current labels/faces (variant/size/className incl. named transitions/radius tokens), §3 sanctioned delta.
- Produces: every setup door carrying a busy label swap uses `busy`+`busyLabel`; continue doors untouched.

- [ ] **Step 1: Pins first:** per-door label pairs + inventory in report.
- [ ] **Step 2: Convert** inventoried doors only.
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** `just test-e2e setup` serial, log read (setup, connection, no_ai files). New assertions: probe/download doors show spinner + busy word while running (connection leg).
- [ ] **Step 5:** Review → APPROVE → commit `fix(setup-web): busy doors use shared Button busy label` with `User-visible: Setup probe and download buttons now show the shared spinner while running.`; push.

### Task 8: Writing dialogs — NewBook, BookSettings, LeaveGuard, Tree/passage/Goal dialogs

**Files:**
- Modify: `NewBookDialog.tsx`, `BookSettings.tsx`, `WorkspaceStates.tsx` (LeaveGuardDialog), `TreeDialogs.tsx`, `passageDialogs.tsx`, `GoalSetter.tsx`
- Test: `ShelfPage.test.tsx`, `BookSettings.test.tsx`, `TreeDialogs.test.tsx`, `GoalSetter.test.tsx`, `WorkspaceStates.test.tsx`, **new** `passageDialogs.test.tsx`

**Interfaces:**
- Consumes: Task 1 Dialog — `layout="pinned"`, exact panel strings via `panelClassName` (`max-w-[860px]`, `max-w-5xl`, each carrying `[overscroll-behavior:contain]` — the §3(e) gain, pinned), `scrimClassName` (NewBook 4px blur), `crossClassName` (NewBook `h-8 w-8` bordered cross; held faces via `closeDisabled`), `closeContent` (NewBook 16px glyph node; BookSettings "Fertig" text-plus-icon door node), `headingClassName` serif replacements, `topSlot` accent strip, `refusal` busy/dirty speeches, `headingId`/`descriptionId`, `scrimDismiss` guards, safe-answer `initialFocusRef`; Button `busyLabel` CTAs/footers exact labels, footer pairs at nearest rung. BookSettings loading state renders the bespoke LoadingPanel (binds no keys today) without mounting Dialog (spec §4).
- Produces: all writing scrim dialogs on shared Dialog; bespoke writing Modals retired. SceneSplit/ShelfSearch/ZenMode untouched (spec §6).

- [ ] **Step 1: Pins first:** per-dialog geometry/heading classes, holds, refusal text, landing/return, footer labels; new `passageDialogs.test.tsx` pins landing/return/refusal/scrimDismiss (zero beside pins today) written against current behaviour.
- [ ] **Step 2: Migrate** smallest first (GoalSetter, LeaveGuard, TreeDialogs, passageDialogs, then pinned NewBook/BookSettings); beside suites after each.
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** `just test-e2e writing` serial, log read (shelf, editor, workspace files at minimum). New assertions: migrated dialogs' panel+scrim computed `overscroll-behavior: contain` (shelf leg) and passage picker landing/return (workspace leg, backing the new beside pins).
- [ ] **Step 5:** Review → APPROVE → commit `fix(writing-web): migrate dialogs onto shared Dialog` with `User-visible: Writing dialogs now run on the shared dialog, stop the page behind them from scrolling, and their buttons use the shared spinner while working.`; push.

### Task 9: Writing menus — TreeMenu + ShelfQuickMenu onto Menu

**Files:**
- Modify: `TreeMenu.tsx`, `ShelfQuickMenu.tsx`
- Test: `TreeMenu.test.tsx`, `ShelfPage.test.tsx`, new `ShelfQuickMenu.test.tsx` if the shelf suite lacks the pins

**Interfaces:**
- Consumes: Task 2 Menu — TreeMenu: `portal` (below/flip), `role="dialog"`, `triggerId` handoff, `showTriggerIndicator`/state-function trigger+panel+item replacement strings from current faces, walk completion (Tab closes and focus advances past the trigger — pinned as the sanctioned delta). ShelfQuickMenu: **non-portal**, `role="dialog"`, staged `confirm` (icon/title/body nodes exact, `initialFocus="confirm"`, `closeOnConfirm: false` with caller-controlled close on settle, `confirm.busy` stage phase, stage chrome replacement strings, `panelClassName` switching by stage, fixed panel width via `panelStyle`), item `busy` rows (caller `…` label + waiting meta), `closeDisabled` + `triggerDisabled` while busy, controlled `open`/`stagedConfirmKey` for the closed-menu error retry (error popover itself stays caller-rendered), Export, Duplicate and Restore entries `keepOpenOnSelect` (menu stays open through each busy phase until the write settles, then the caller closes via controlled `open`) and Export's row handle via entry `refCb` for focus-restore-on-idle; measured resize-clamp offset passed via `panelStyle` (caller measurement code as today).
- Produces: both menus render through shared Menu; bespoke panel/walk code deleted; ShelfQuickMenu's caller-side resize measurement stays caller-side and feeds `panelStyle`.

- [ ] **Step 1: Pins first:** current behaviour pinned in beside tests (portal clamp/flip numbers, first-row focus, Escape/outside incl. busy holds, confirm title/body/focus, busy row copy/meta, error retry reopening at confirm, field-by-field trigger classes incl. 24px).
- [ ] **Step 2: Migrate** TreeMenu, then ShelfQuickMenu.
- [ ] **Step 3:** Beside suites green; `just check`.
- [ ] **Step 4: E2E map:** writing shelf + editor + mobile + crud files (`test_shelf_e2e.py`, `test_editor_e2e.py`, `test_mobile_e2e.py`, `test_crud_e2e.py` — heaviest TreeMenu driver; rename/delete handoff is the `triggerId` contract) serial, log read; role selectors unchanged (`role="dialog"`). New assertions: Tab from a menu row closes the menu and focus advances past the trigger to the next tabbable element — the trigger is focused first, then native Tab moves on; assert the browser's final target (shelf leg), confirm stage busy disables both doors (shelf leg), error retry reopens at the confirm stage (shelf leg). TreeMenu trigger is filmed (writing-continuation) — class-identical or footer on this commit.
- [ ] **Step 5:** Review → APPROVE → commit `fix(writing-web): migrate tree and shelf menus onto shared Menu` with `User-visible: Tree and shelf menus now use the shared menu keyboard behaviour.`; push.

### Task 10: Shell dialogs — HelpCentre + ReleaseNotes onto Dialog

**Files:**
- Modify: `web/components/HelpCentreDialog.tsx`, `ReleaseNotesDialog.tsx`
- Test: `web/components/HelpCentreDialog.test.tsx` (+ ReleaseNotes beside coverage if present; add pins where missing)

**Interfaces:**
- Consumes: Task 1 Dialog — `layout="pinned"` with `childrenClassName` replacement hosting caller-owned inner scrollers, exact panel strings via `panelClassName` (`max-w-4xl`/`max-h-[85vh]`, `max-w-xl`/`max-h-[80vh]`, each carrying `[overscroll-behavior:contain]` — §3(e) gain, pinned), `closeContent` 16px glyph nodes, `headingId` overrides, `closeButtonRef` + `initialFocusRef` landing on the cross (recorded exception), `returnFocusId` callback implementing opener-connected-else-`#main`, `scrimDismiss` via scrim click (focusable-scrim tab stop removal = spec §4 recorded delta, pinned).
- Produces: both shell dialogs on shared Dialog; caller scroll regions unchanged inside `childrenClassName` region.

- [ ] **Step 1: Pins first:** landing on cross, `#main` fallback return, scrim-click close, inner scroller presence/classes, heading ids.
- [ ] **Step 2: Migrate** both dialogs.
- [ ] **Step 3:** Beside suites green; full `just test-frontend`; `just check`.
- [ ] **Step 4: E2E map:** `e2e/shell/test_help_centre_e2e.py`, `test_release_notes_e2e.py`, `app/capabilities/settings/e2e/test_updates_e2e.py` (opens ReleaseNotesDialog) via `just test-e2e-file`; logs read. New assertions: focus returns to `#main` when the opener is gone and the scrim carries no tab stop (shell leg).
- [ ] **Step 5:** Review → APPROVE → commit `fix(web-shell): migrate HelpCentre and ReleaseNotes dialogs onto shared Dialog` with `User-visible: Help and release notes now close with Escape or a click outside the dialog, without a separate tab stop for the backdrop.`; push.

### Task 11: Shell menus — TopBar, IconRail switcher, language menu onto Menu

**Files:**
- Modify: `web/components/TopBar.tsx`, `web/components/IconRail.tsx` (menu portions; drawer composition stays caller-side), `web/lib/language.tsx` (menu portion)
- Test: `web/components/{TopBar,IconRail}.test.tsx` beside suites

**Interfaces:**
- Consumes: Task 2 Menu — TopBar/language non-portal `role="menu"` (language `checked` radio items with `checkedIndicator` 15px node, state-function trigger/panel/item replacement strings, separator/header/meta replacement strings, `triggerTitle`); IconRail `portal` with `portalPlacement="right"` + `onOpenChange` standing the drawer trap down (drawer `useModalKeys enabled` + `ChromeFrame` composition unchanged outside Menu; drawer itself retained per spec §6), bare `content` entries for the error/pending/empty body state between title row and new-book item, replacement trigger string with `showTriggerIndicator={false}` (bespoke glyph in `triggerContent`).
- Produces: shell menus on shared Menu; innermost-first Escape ordering preserved by mount order (menu Escape listener closes the menu; outer traps never see it first — pinned).

- [ ] **Step 1: Pins first:** per-menu trigger/panel/row classes, checked semantics, innermost Escape, drawer trap stand-down/restore, IconRail panel states.
- [ ] **Step 2: Migrate** TopBar, language, then IconRail.
- [ ] **Step 3:** Beside suites green; full `just test-frontend`; `just check`.
- [ ] **Step 4: E2E map:** `e2e/shell/test_shell_faces_e2e.py`, settings user-menu anchors (`test_settings_e2e.py`), writing shell-menu anchors (`test_shelf_e2e.py:1249,1280` area, `test_continuation_e2e.py`, `test_mobile_e2e.py`); serial, logs read. New assertions: language menu current language carries `aria-checked` (shell_faces leg) and IconRail menu docks beside the rail at a small viewport (mobile leg).
- [ ] **Step 5:** Review → APPROVE → commit `refactor(web-shell): migrate TopBar, IconRail and language menus onto shared Menu`; push.

### Task 12: DESIGN.md retention entries + whole-branch gates + PR close-out

**Files:**
- Modify: `docs/design/system/DESIGN.md` (primitive variants + retained bespoke list, spec §6 verbatim set with reasons/triggers)
- Test: `just test-docs`

**Interfaces:**
- Consumes: Tasks 1-11 landed state; spec §6 retained list (knowledge edge popover, SceneSplit, ShelfSearch, ZenMode, prompts inline reset, rail drawer, workspace mobile drawer, setup continue doors, BookSettings LoadingPanel node).
- Produces: DESIGN.md names every retained shell (closes #1397's "no silent middle state" for the retained set); final PR body.

- [ ] **Step 1:** Write DESIGN.md entries; `just test-docs` green.
- [ ] **Step 2:** Whole-tree gates serial, logs saved+read: `just check`, `just test-frontend`, `just test-e2e knowledge|planning|settings|setup|writing` + shell files + prompts leg if touched, final `just verify all`. Record counts/exits per gate.
- [ ] **Step 3:** Whole-branch independent review (separate plan session) over `narrare/main..HEAD`; fix loop (implementer model, scoped re-review) until APPROVE.
- [ ] **Step 4:** Push; update PR body via REST (changes, gates with counts, review verdicts per seam + whole-branch, `Closes #1397`, owner STOP items). Verify no seam commit owes a `Demo videos: regenerate` footer (each reviewer checked at its commit gate) and audit commit types against Global Constraints (observable seams `fix` + `User-visible:`, all others hidden).
- [ ] **Step 5:** STOP before merge — owner merges. Report to lead: diff stat, per-item summary, gates, reviewer session/model/rounds/verdicts, commit hashes, PR URL.


