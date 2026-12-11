---
topic: task-assignment
title: Cascaded Model Assignment by Task
surfaces: [help-centre, settings-tasks]
order: 50
---

## Cascaded Model Assignment by Task

Section **4. Cascaded model assignment by task** decides which model answers which job. Four assignable tasks, in order:

1. **Continue text** — ghost-writing, dynamic scene continuation and syntactic suggestions in the running text.
2. **Chat & research** — dialogic querying of manuscript notes, histories and worldbuilding in the inspector dock.
3. **Extract entities** — detecting emerging characters, places, artefacts and factions, filling the knowledge graph.
4. **Check consistency** — causality audit, timeline comparison and detection of contradictions.

### Assignment and the cascade

Each task takes an **Assigned model** and an **Output profile**. A task with no assignment of its own follows the cascade, and the section says so ("No assignment of its own — the cascade decides", "Effective: {tokens} tok."). **Answers: {name}** shows the model that would actually serve; **Not configured** means no model stands behind the task yet, and the **Offline driver** mark shows when the local fake driver answers. An output profile is capped at the model's ceiling ("* capped at the model's ceiling").

### Holding a change

The model choice is stored together with its output target: "The model choice is held, not saved yet — complete the output target or it will disappear on reload." Finish the profile to make the assignment stick. Without a model, a task "follows the cascade" and stores no profile of its own.

### The audit task

**Audit task: connection test** is not assignable and has no selection or output profile. "The model cards' connection test runs under this key. It is not assignable and exists only for the audit" (see Registered Language Models).

Novel tone & causality rules live with their book (see Book settings); this section governs the atelier-wide machinery.
