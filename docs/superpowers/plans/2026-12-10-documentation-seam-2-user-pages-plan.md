# Seam 2: Two User Pages (Reverse Proxy/TLS, Import/Export) — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `docs/user/` gains a reverse-proxy/TLS operations page and an import/export page that matches the surface users can actually reach today.

**Architecture:** Two new hand-written Markdown pages following the existing `docs/user/` conventions (H1 first line, no frontmatter, file-relative cross-links). No generator change: `docs/user/INDEX.md` is capability-generated and never lists prose pages; the new pages are linked by hand from the hubs. Both pages are covered automatically by the `docs/user/*.md` glob in the link gate.

**Tech Stack:** Markdown only. Verification: `just test-docs`.

**Spec:** `docs/superpowers/specs/2026-12-10-documentation-design.md` (Seam 2). Depends on Seam 1 (stable pointers/hubs) but implements independently.

## Global Constraints

- Match the real product: export is reachable (shelf quick menu, ZIP); archive import is API/operator-only today — the page says so plainly and promises no import UI.
- Proxy advice must reuse the facts already documented in install.md/SECURITY.md, not invent new deployment guidance (origins derivation, firewall/VPN alternatives).
- User-facing documentation is the `docs` commit type (documentation a user reads), with a real `User-visible:` line.

## Review Focus

- The proxy page contradicts install.md on how `NARRE_ALLOWED_ORIGINS` is derived vs replaced (install.md:60-77) — a reader following both must not get a 403.
- The import/export page describes the server-path export mode as a browser feature, or the import as clickable — both misdescribe the surface.
- New pages exist but no hub links to them (README docs list, docs/README "Using the application", guide "Where to go next").
- Dates-limits stated wrong: import caps are 20 MB archive / 100 MB uncompressed (router.py:373, tree.py:27).

---

### Task 1: Reverse-proxy/TLS operations page

**Files:**
- Create: `docs/user/reverse-proxy.md`
- Modify: `docs/user/install.md:129-135,269-271` (replace the one-sentence proxy mentions with a link to the new page; keep the origin warning inline)
- Modify: `README.md:212-229` (documentation list gains the page)
- Modify: `docs/README.md:5-18` (Using the application gains the page)

**Interfaces:**
- Consumes: install.md:60-77 (compose origins: derived vs `NARRE_ALLOWED_ORIGINS` replace), install.md:129-135 and 269-271 (non-loopback/reverse-proxy origin rule), install.md:244-252 (http-only LAN tier, plaintext-key warning), SECURITY.md:29-39 and 73-77 (boundary = API port; firewall/VPN/proxy recommendation), troubleshooting.md:73-94 (403 section to cross-link).
- Produces: `docs/user/reverse-proxy.md` linked from install.md (both spots), README.md, docs/README.md.

- [ ] **Step 1: Write the page**

Structure: why a proxy (instance has no login; boundary is the API port), the worked setup (TLS-terminating, authenticating reverse proxy in front; the proxy's own `https://` origin added via `NARRE_ALLOWED_ORIGINS` because derived origins only cover loopback/LAN defaults), Unraid note (origin field must match exactly or 403), alternatives (host firewall, VPN-only access), and a pointer to troubleshooting's 403 section. Every claim traceable to the Consumes lines above.

- [ ] **Step 2: Link it from the hubs and install.md**

README.md documentation list, docs/README.md "Using the application", install.md:129-135 and 269-271 (link replaces or follows the sentence).

- [ ] **Step 3: Run the doc tests**

Run: `just test-docs`
Expected: PASS (new page is in the `docs/user/*.md` glob; all new links file-relative resolve).

- [ ] **Step 4: Commit**

```bash
git add docs/user/reverse-proxy.md docs/user/install.md README.md docs/README.md
git commit -m "docs(user): reverse-proxy and TLS operations page"
```

### Task 2: Import/export page scoped to the reachable surface

**Files:**
- Create: `docs/user/import-export.md`
- Modify: `README.md:202-203` (the "no page yet" sentence now points at the page)
- Modify: `docs/user/guide.md:52-53` (only if wording needs the new page as the reference for archive move; the manuscript-import-disabled note stays)
- Modify: `docs/README.md:5-18` (Using the application gains the page)

**Interfaces:**
- Consumes: export route `app/capabilities/writing/router.py:307-354` (mode `zip` → ZIP download with `Content-Disposition` 347-353; mode `path` → server-side receipt; errors 404/409 `target_not_empty`/422 at 310-324); export UI door `ShelfQuickMenu.tsx:53,178,292` via shelf hero/book card, client `web/lib/query.ts:568-597` (`useExportNovel`, ZIP mode); import route `router.py:357-414` (upload or server path, optional `novel_id` merge, 201/409 setup-required/413 over 20,000,000 bytes at 373/422); kernel limits `app/kernel/interchange/tree.py:27` (100,000,000 bytes uncompressed).
- Produces: `docs/user/import-export.md` describing (a) ZIP export from the shelf quick menu as the user path, (b) server-path export and archive import/merge as operator/API operations with limits and error meanings, (c) an explicit "there is no import button in this build" note.

- [ ] **Step 1: Write the page**

Sections: Export a manuscript (shelf quick menu → Exportieren/Export → ZIP download; what is inside the archive in one paragraph); Move a project between instances (operator path: export, then import via API upload or server path, optional merge into an existing novel; the 20 MB / 100 MB limits; what 409/413/422 mean); What this is not (manuscript import into a new book is a separate, not-yet-surfaced feature — link guide's note).

- [ ] **Step 2: Link it**

README.md:202-203 sentence updated to point at the page; docs/README.md gains the entry.

- [ ] **Step 3: Run the doc tests**

Run: `just test-docs`
Expected: PASS.

- [ ] **Step 4: Commit**

```bash
git add docs/user/import-export.md README.md docs/README.md docs/user/guide.md
git commit -m "docs(user): import and export page matching the reachable surface"
```
