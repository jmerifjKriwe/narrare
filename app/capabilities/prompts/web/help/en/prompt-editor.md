---
topic: prompt-editor
title: Editing Prompt Overrides
surfaces: [help-centre, prompts-editor]
order: 20
---

## Editing Prompt Overrides

The editor edits one directive in one scope. The **Standard template (global)** is shown read-only; your edits go into the **Override template (Jinja2)** — or, on a novel scope, into the "{novel} override (Jinja2)".

### Working in the editor

- **Diff view (standard vs. override)** puts the saved override beside the standard template ("Diff: standard vs. override") so you can see exactly what your deviation changes. With no override saved, the diff says: "No override saved — this scope answers with the unchanged standard."
- **Delete override** removes the deviation and returns the scope to the bundled canon. The button says so before you press it: "Deletes the global override and returns to the bundled canon."
- Saving answers plainly: **Saved.**, or a refusal that names its ground (see Prompt validation). A failed save leaves your text in place to correct.
- The draft header counts its **Lines: {count}**, so long directives stay navigable.

### Jinja2 in one paragraph

Overrides are Jinja2 templates: variables from the declared legend are substituted at render time, includes pull in other templates, and conditionals guard optional blocks. The validation tools beside the editor tell you which variables a render actually used, and refuse unknown ones. Keep required markers intact — some directives' contracts demand specific markers in the rendered text, and a save that drops one is refused (see Prompt validation).
