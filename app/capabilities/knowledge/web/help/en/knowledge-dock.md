---
topic: knowledge-dock
title: The Knowledge Dock
surfaces: [help-centre, knowledge-dock]
order: 10
---

## The Knowledge Dock

The Knowledge dock is the tab the knowledge capability contributes to the workspace's inspector dock (path segment `knowledge` under the book). Its heading is **Knowledge**, and its badge counts the open findings.

### Entities, extraction and suggestions

- **Entities** lists what the book's knowledge graph already holds. With none yet, the dock says **No entities yet** and points you at extraction.
- **Extract chapter** / **Extracting from {title}** runs the extraction over a chapter you choose; **Extraction running…** follows it to completion. The proposals it gathers appear as **Suggestions** with their **Proposed relations**.
- Each suggestion can be **Accept**ed — the entity and its relations enter the graph — or **Dismiss**ed, or **Acknowledge**d where the dock offers it. **Discard** throws a proposal away. Relations that cannot be placed are named to you ("{n} relations could not be placed: …") instead of silently dropped.

### Consistency check

**Run consistency check** audits the manuscript against the anchored facts. Findings arrive as **Conflict**s with a **Suggestion** for resolving them; **Active diagnosis** summarises the state. With a clean manuscript the dock shows **No open fractures** and the count of open findings goes to zero.

### Where things go next

Accepted entities open in their dossier and in the lore graph; the dock is a working surface, not a store. If a load or check fails, the dock keeps your place and offers **Retry**.
