---
topic: prompt-catalog
title: Prompt Catalog
surfaces: [help-centre, prompts-catalog, settings-prompts]
order: 10
---

## Prompt Catalog

The prompt catalog (the Prompts page at `/settings/prompts`, heading **Customize AI prompts**) lists every system directive the atelier's AI features run on: **Continue text** (ghost-writing & dynamic sentence continuation), **Chat** (dialog-based questioning of lore and manuscript connections), **Extract entities** (recognizing characters, places, artifacts and relations), **Check consistency** (causality audit against anchored biographies and chronology) and **Entity interview** (asks questions fitting the entity type and collects name, aliases, tags, description and relations for a new dossier). Pick a key to open its editor; "Choose the system directive for this atelier" is the catalog's own invitation.

### Scopes: standard and override

- Every directive has a **Standard template (global)** — read-only, bundled with Narrare — and an optional override per scope.
- **Scope:** offers **Global (atelier default)** and each novel. The catalog badges say where a directive stands: **Global: standard**, **Global: own override active**, **Global only (no novel scope)**, "{novel}: inherits global", "{novel}: inherits series", "{novel}: own override active". The scope badge counts active novel-specific overrides.
- A novel without its own override inherits its series' prompt when the volume inherits the series voice (the series page's **Series voice & prompts**), and the global one otherwise — the editor says which tier is in force: a series override reads "A series-level override is in force", and only with neither tier standing does it say "No local deviation is defined for this novel."

### Sovereignty guarantee

Overrides live only in your atelier's local database: "No automatic cloud synchronization, no data outflow." Changing a prompt changes how this installation's AI features behave; nothing you write here leaves the machine except through the provider calls those features already make.
