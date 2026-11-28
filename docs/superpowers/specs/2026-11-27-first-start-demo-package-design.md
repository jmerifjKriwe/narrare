# First-start demo package design

## Intent

Add a reusable `first_start` capture package and bundled recipe that records Narrare's real first-run path from an unconfigured instance through the `dead-signal` setup to the library overview. It complements the existing feature demos: those start inside a seeded novel, while this one proves that the product can create and bind that novel itself.

## Goals

- Drive the real browser UI, API and Postgres from a fresh isolated database.
- Show the welcome screen, the bound `dead-signal` basis step, structure choices, AI-partner rules, provisioning and the resulting library.
- Add `docs/demos/first-start.json` producing `assets/video/first-start.mp4` in English.
- Add one recipe-level `setup` mode so the capture CLI does not pre-seed this recipe.
- Keep the canonical `dead-signal` archive read-only and unchanged.
- Return `suggestions=()`; setup creates no entity suggestions and must not invent any.
- Reuse the existing `Clip` / `Chapter` / `Focus` contract, camera movement, captions and H.264 renderer.

## Non-goals

- No provider, model, endpoint or API-key wizard: the real setup flow has no such step.
- No writing-workspace footage after the library is reached.
- No blank-novel path, alternate demo or additional setup variants.
- No voice-over or TTS pipeline. The existing videos use on-screen captions only.
- No product UI, API, schema, migration or prompt-template change.
- No canonical-demo mutation, suggestion promotion or real credential use.

## Constraints

- Keep `isolated_database()` and refuse attached stacks exactly as the existing CLI does.
- Pin fake LLM and embedding providers at the process boundary; they are never shown as UI configuration.
- For `setup: true`, skip both `_seed()` and its locale/theme patches. The wizard performs setup itself.
- Select English on the welcome screen. The provisioning step mirrors the locale through the real settings write after the user exists.
- Read the created novel id from `GET /api/writing/novels` after setup so later packages in a setup recipe can share it.
- Preserve default seeded behavior for every recipe without `setup: true`.
- Wait on URLs, headings, control state and API responses. Fixed waits are allowed only as deliberate camera dwell time, never as completion conditions.
- Use accessible roles, names and labels; the setup capability has no test ids.
- Chapters must remain contiguous and cover the clip duration. Focus rectangles stay in normalized CSS-viewport coordinates.
- Render through the existing 1920x1080, 30 fps pipeline and publish only after metadata validation.

## Approaches considered

1. **Per-package pre-seed hook.** Rejected: it duplicates the existing recipe seed lifecycle and makes package ordering responsible for instance state.
2. **Reuse `_seed()` and hide its effects.** Rejected: it would not prove a genuine first start and could misrepresent the product.
3. **Recipe-level `setup: true`.** Chosen: the recipe owns whether an instance starts configured, while packages keep their current interface.
4. **End on the provisioning screen.** Rejected: its workspace buttons are disabled, so it is an intermediate success state rather than a useful destination.
5. **Continue into the writing workspace.** Rejected for this package: it would repeat the separate writing-continuation demo. The library is the honest, reachable end state.

## Package shape

### Preflight

Before narrated footage, require `GET /api/setup/status` to report `complete: false`. Read `GET /api/writing/novels` and require no novel, catching an accidentally pre-seeded capture before it lies to the viewer.

### Recorded flow

1. **Welcome.** Land on `/setup`, show “Step in. Your unwritten work awaits.”, select `English` when needed and open the `»Dead Signal«` door.
2. **Bound basis.** On `/setup/basis?demo=dead-signal`, show the bound title `Dead Signal` and genre `Science Fiction`. These fields are disabled; do not invent typing or word-target interaction. Continue via the real step-2 button.
3. **Structure.** Select `The Architect (Plotter)` and `Classic three-act arc`, then continue. Both choices begin unselected and must be explicit.
4. **AI rules.** Select `Silent archivist & fact-checker`. Show the default canon strictness of 3, then continue without changing it.
5. **Provisioning.** Wait for the real `POST /api/setup` response, the `Dead Signal` bound heading and `Ready (100%)`. Do not click either disabled workspace button.
6. **Library.** Click `Back to the library overview`, wait for `/` and `The Bookshelf`, and show the imported `Dead Signal` book.

The package returns `Clip(id="first_start", src="captures/first_start.webm", suggestions=())`. Suggested chapters are Welcome, Bound template, Structure, AI partner, Ready, and Library. Chapter copy stays English and describes only what the frame proves.

### CLI seam

Add `setup: bool = False` to `Recipe` and accept only that exact JSON key. In `capture()`, a setup recipe starts without a novel id; seeded recipes keep the current single `_seed()` call. After a package creates the novel, refresh the id once from the novels read for any subsequent package. Rendering, atomic publishing and cleanup remain unchanged.

### Recipe

Use `id: first-start`, `demo: dead-signal`, `locale: en`, `packages: [first_start]`, `setup: true`, and `output: assets/video/first-start.mp4`. English intro/outro copy should frame the journey as “from first open to a ready library” and retain the existing deterministic-provider disclosure.

## Verification

- Manifest tests: default `setup: false`, explicit `true`, unknown-key rejection, and bundled-recipe loading.
- CLI tests: setup mode skips seeding/settings patches; seeded behavior is unchanged; a created novel id reaches later packages.
- Package tests: fresh-instance preflight, exact English locator/click contract, contiguous chapters, empty suggestions and postconditions.
- Run the existing setup E2E leg, `just check`, `just video-check` and the full backend/frontend suites touched by the change.
- Capture and render the real MP4; inspect welcome, each choice, provisioning, disabled CTAs and final library frames.
- Validate 1920x1080, 30 fps and coherent chapter coverage; confirm no capture staging directories remain.
- Independent review before any commit.

## Approval

Approved: scope, six-chapter flow, caption-only presentation and library ending.
