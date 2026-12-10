---
topic: providers
title: Providers and Interfaces
surfaces: [help-centre, settings-providers]
order: 20
---

## Providers and Interfaces

Section **1. Providers & interfaces** of AI rules (`/settings/ai-regeln`) holds the endpoints your models talk to. The header badge counts them ("one configured interface" / "{n} configured interfaces"); the section's own note warns that a coding-plan endpoint's use is bound to the subscribed plan — check quota and terms before writing tasks run over it.

### Creating a provider

**Create a new provider** asks for a **Provider name**, an optional **Template** preset (or Custom), the **Base endpoint URL** and — for remote endpoints — an **API key**. "Enter any OpenAI-compatible or native API interface." Local endpoints (localhost) run without a key; a key only ever crosses the network encrypted.

### Keys stay masked

A stored key shows only as **API key (masked)** with **Secured in the key store**; with none stored it reads **No key stored**. Editing offers **Replace API key** — "a key is replaced, never deleted" — with the hint to leave the field empty to keep the stored key. A provider with no endpoint runs on the local fake (**No endpoint (local fake)**).

### Deleting a provider

**Delete provider?** warns that “{name}” is deleted and a stored API key goes with it. While models still point at the provider, the atelier refuses the deletion — remove or re-point those models first (see Registered Language Models).
