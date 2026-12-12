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
  bg-card-light: '#FFFFFF'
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
    fontSize: 28px
    fontWeight: '700'
    lineHeight: 32px
    letterSpacing: -0.02em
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
  sm: 0.125rem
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
  rail-collapsed: 3rem
  rail-expanded: 10.5rem
  dock-width: 21rem
  prose-max-width: 34rem
  container-max: 75rem
---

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
- **Light Mode:** Canvas begins on warm parchment (`#F6F3ED`), quiet chrome panels sit on `#FDFCF9`, and active working surfaces elevate to crisp linen card `#FFFFFF`.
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
- Every typographic step binds its leading directly to eliminate unwanted vertical shifts.
- Micro-labels, book spine genres, and panel section indicators use `eyebrow-tracked` with forced uppercase styling and expanded tracking.
- Numerals in metadata tables, token counts, and chapter words must utilize tabular figures (`font-variant-numeric: tabular-nums`) to prevent jitter across editing sessions.

## Layout & Spacing

The spatial architecture balances high-density operational sidebars with generous, distraction-free creative sanctuaries.

### Three-Column Workbench Layout
- **Left Icon Rail (`rail-collapsed: 48px`):** Anchors navigation with vertical tool icons. On pointer hover or focus-within, it glides outward to `rail-expanded: 168px` as an elevated overlay without pushing the central document column.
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
- **Tier 2 (Interactive Cards & Editor Sheet):** `#FFFFFF` / `#211F1A` surface with 1px border and warm ambient shadow:
  `box-shadow: 0 1px 3px 0 rgba(44, 24, 16, 0.05), 0 1px 2px -1px rgba(44, 24, 16, 0.03)` (Light Mode) or
  `box-shadow: 0 1px 3px 0 rgba(0, 0, 0, 0.35)` (Dark Mode).
- **Tier 3 (Floating Menus & Command Palette):** High-level overlay surfaces with 40% ink scrim backdrop blur (8px), bound by a 1px border and a deep, soft elevation:
  `box-shadow: 0 20px 25px -5px rgba(36, 33, 28, 0.12), 0 8px 10px -6px rgba(36, 33, 28, 0.08)`.

### Border Discipline
Decorative box-shadows are strictly forbidden on standard list items and form elements. Structural definition is always asserted via hairline 1px borders and selective background washes (`bg-soft`).

## Shapes

The design system employs a disciplined, slightly rounded shape geometry (Level 1: Soft) that preserves the crisp, rectangular feel of bound paper, printed journals, and architectural drafts.

- **Controls (Buttons, Inputs, Selects):** 4px (`0.25rem`) roundedness. Delivers clean, purposeful corners that harmonize with dense UI layouts.
- **Surfaces & Cards:** 8px (`0.5rem`) for book cards, dialog frames, and dock panels.
- **Chips, Badges & Avatars:** Fully rounded pill shapes (`9999px`) to create clear differentiation between interactive containers and contextual metadata pills.
- **Book Cover Geometry:** Hard-edged physical proportion adhering to an authentic `3:4` vertical aspect ratio with an embossed 5px left spine treatment and 1px inset margin.

## Components

### Buttons
- **Primary:** Terracotta fill (`#743B1F` / `#D39562`), text `#FAF8F5` / `#1D140D`, 28px height, 4px radius. Focus visible: 2px ring in amber (`#8F4622` / `#F2AD73`) with 1px offset.
- **Secondary:** Surface fill `#FFFFFF` / `#211F1A`, 1px border `#E0DEDA` / `#35332D`, text `#24211C` / `#DFDEDA`. Hover: background shifts to `bg-soft`.
- **Ghost:** Borderless, text muted, hover: `bg-soft` fill and text switches to foreground.
- **Destructive:** Bordered in `#AC3031`, subtle tint on hover, clear warning feedback.

### Form Inputs & Select Controls
- Native unstyled HTML widgets are strictly banned.
- Custom input shells: fixed 28px height, 1px border `#E0DEDA` / `#35332D`, background `#FFFFFF` / `#211F1A`, horizontal padding 8px.
- Focus: replaces default browser ring with `outline: none`, border color `#8F4622` and a warm 2px amber glow ring.
- Select elements: custom chevron SVG aligned right, uniform 28px height, structured option menus matching palette surfaces.

### Book Covers & Shelf Cards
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