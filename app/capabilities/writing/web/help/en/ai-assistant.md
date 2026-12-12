---
topic: ai-assistant
title: Writing with the AI Assistant
surfaces: [help-centre, writing-ai-dock, writing-prompt-bar]
order: 40
---

## Writing with the AI Assistant

Two doors lead to the same AI partner: the **Writing prompt** bar under the editor, and the **AI Assistant** tab of the inspector dock on the right of the workspace. The dock's own tabs come from the capabilities that register one — for example the Knowledge tab — and the tab badge shows the number of open findings. The dock layout control is labelled "Not available yet" where the layout cannot be changed.

### Asking for a continuation

- Type an instruction into the prompt bar ("Instruction or continue the scene …") or pick a pill: **Deepen the dialogue**, **Build a tension peak**, **Flesh out the details**. **Continue writing** sends it; **Stop** cancels a running generation.
- While the model answers, the editor shows "Narratrix is writing …". When the suggestion is ready, the prompt bar says **Suggestion ready — Tab accepts**: press Tab to take the text into your scene, or **Discard** to leave your text untouched.
- The **Style:** control is marked "Not available yet"; the continuation follows your prompt instead.

### When the assistant cannot continue

A failed suggestion never touches your text. The message names the cause in plain words:

- **AI partner not configured** — add an API key or choose another model in the AI rules (Settings › AI rules).
- **AI is switched off** — the continuation task has no model assigned.
- **Context window too small** — the continuation does not fit the model's window; lower the output profile or shorten the instruction or prompt override.
- **AI partner unreachable**, **No continuation received**, **App error** — the connection broke or the request failed; use **Try again**, which keeps your instruction.

Your existing text remains fully intact in every case.
