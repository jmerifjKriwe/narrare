---
topic: lore-graph
title: Lore Graph
surfaces: [help-centre, knowledge-graph]
order: 20
---

## Lore Graph

The lore graph (`/novels/$novelId/knowledge/graph`) draws the book's entities and their relations as one causal picture. The dock chip's deep link lands here carrying the entity id and opens that entity's dossier on arrival.

### Reading the graph

- **Search entities…** narrows the picture by name; the type filter (**All types**) narrows it by kind — Character, Location, Object, Event, Faction, System, Timeline, Generic.
- **Zoom in**, **Zoom out** and **Reset view** move around the canvas.
- **Clear filters** brings every entity back. If a filter matches nothing, the graph says so (**No entities match your filter**) rather than showing an empty canvas without explanation.
- Selecting an entity opens its dossier beside the graph. A relation shows its type and, where stored, its **Note**.

### Creating and connecting

- **New entity** starts the creation flow — by hand or through the entity interview. The button names any open interviews waiting for you.
- **Draw relation** connects two entities: choose where the relation starts (**From**) and ends (**To**), pick a relation type (suggestions such as **Ally of**, **Enemy of**, **Located in**, **Member of**, or your own), and add an optional note. A relation needs two entities and a type; duplicates are refused with an explanation.
- **Merge entities** folds one entity into another: the **Source (disappears)** is deleted, its relations re-point to the **Target (survives)**, and its fields fold into the survivor. The dialog says exactly this before you confirm.

### When the graph is empty

**No entities yet** means extraction has not run: the graph points you back to the knowledge dock's **Extract chapter** to gather the first proposals from your manuscript.
