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

### Run history

**Run history** lists the checks and extractions this book recorded, newest first; the chips filter by kind (**All**, **Check**, **Extraction**). A row shows its time, status, result count (findings for a check, suggestions for an extraction) and a usage line — calls, errors and cost where the provider reported one. Selecting a row opens the run: its outcome, the prompt and model it ran under, the sources it read (scene, hash and size), each model call with its tokens, latency and cost, the total usage, and the findings it produced. Figures a provider did not report read as **not recorded**, never as zero. At most 200 runs are listed; older ones do not appear. A finding card whose finding came from a run offers **View run**, opening the same detail. Suggestion cards offer no such door — suggestions carry no run link yet.

### Where things go next

Accepted entities open in their dossier and in the lore graph; the dock is a working surface, not a store. If a load or check fails, the dock keeps your place and offers **Retry**.
