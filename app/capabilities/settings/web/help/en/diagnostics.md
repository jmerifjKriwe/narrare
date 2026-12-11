---
topic: diagnostics
title: System Diagnostics
surfaces: [help-centre, settings-diagnostics]
order: 60
---

## System Diagnostics

Section **5. System diagnostics & real fault tolerance** of AI rules is the atelier's health report. Its subline frames the section: real fault tolerance rather than decoration.

### Reading the state

The section reports one honest state per concern:

- **Configured** — the model stands behind its tasks ("via {provider}" names the route).
- **Not configured** — features are waiting for a model; the body tells you what is waiting and where to configure it.
- **Disabled** — the feature is switched off by assignment, and the section says so rather than calling it broken.
- **The local fake driver** — offline compensation is answering ("Local fake driver active. Your entries stay on this machine.").
- **Error** — the last test failed; the body carries the cause and, where there is one, **Retest** runs the check again. Where no action exists, the section says "No action" available from here instead of inventing a button.

### What diagnostics will not do

Diagnostics never silently repairs assignments or swaps models. It names the state through the provider line ("via {provider}") and leaves the change to the sections above: Providers & Interfaces, Registered Language Models, Embedding and Cascaded Model Assignment by Task. AI runs only on models you configured here — the page's guarantee, **AI only when you set it up**, is the section's premise as much as the setup wizard's.
