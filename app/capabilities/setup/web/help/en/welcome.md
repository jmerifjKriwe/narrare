---
topic: welcome
title: Welcome and Getting Started
surfaces: [help-centre, setup-welcome]
order: 10
---

## Welcome and Getting Started

**Welcome to the Atelier** (`/setup`) is the first page of an unconfigured instance. Two of its three cards lead into the same five-step wizard; the third is honestly disabled:

- **Open a new work** — "In five guided steps to your own narrative architecture" (**Set up the atelier**, about 3 min, "Automatic causality matrix included"). This is the recommended start.
- **Explore a curated world** — start from a finished template instead (**Choose a template**). Each demo row opens the wizard with its world preselected.
- **Bring an existing manuscript** — the card is present but **Import manuscript (.docx, .scriv)** is disabled and labelled "Not available yet." Manuscript import is not available yet, and the card says so instead of pretending: its planned formats are .docx, .scriv, .epub and .md, with semantic entity analysis to extract scene structure, time layers and characters once it lands.

### The wizard at a glance

The wizard header keeps **Setup progress** visible through the five addressable steps — Project basis & template, Structure, AI partner, Connection, Provisioning — and every step is its own address (`/setup/basis`, `/setup/structure`, …), carrying its non-secret answers in the address, so a refresh mid-wizard lands you back on the same step with those answers kept. Steps can be revisited backwards with their **Back** doors. One exception: connection keys never touch the address — they ride an in-memory store a reload empties, so after a reload the provisioning step sends you back to the connection step, which re-asks for the keys while keeping every non-secret answer.

### After setup

Setup is a one-time gate. Once provisioning completes, the wizard steps redirect to the bookshelf, and deep links back into `/setup` do the same — an installed instance has no wizard. If a step cannot be reached, the cause is named rather than guessed.
