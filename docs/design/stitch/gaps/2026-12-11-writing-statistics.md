# The writing statistics round — what the drafts draw beyond the wave, and what replaces it

> **Status:** living document, opened with the statistics round
> (2026-12-11, the Stitch round's archive landing; Task 1 of the
> [wave design](../../../superpowers/specs/2026-12-11-writing-statistics-design.md)).
> Keep it current: when a row's trigger lands, update the row in the same
> commit that replaces the interim. This is the single English list of every
> element the neighbouring cockpit draft draws beyond what this wave builds —
> a deliberate omission, a fact that is not stored yet, or a draft finding.
>
> **Authority:** the eight archived drafts under `screens/writing/` — the IDs
> are authoritative:
>
> | Archive name | Theme | Stitch screen ID |
> |---|---|---|
> | `writing-statistics` | light | `fb7a477ee46343b0a41d61d558ef86db` |
> | `writing-statistics-empty` | light | `68f65f99fdbc44c6a583b6ad5761a01a` |
> | `writing-statistics-book` | light | `dfad6d73bea44b01906ce265eb26752f` |
> | `writing-statistics-phone` | light | `42ef2cca79564543a4cff20b25076da1` |
> | `writing-statistics-dark` | dark | `6c26c6f21c1942608d3ae6fb4521e94f` |
> | `writing-statistics-empty-dark` | dark | `2b7031a4f009469e9db078880ac4af91` |
> | `writing-statistics-book-dark` | dark | `13867f1274e646bba5beb8a2d8fd8481` |
> | `writing-statistics-phone-dark` | dark | `fd0c7ec83e53474faa140598c2c0b092` |
>
> Light drafts win; the dark faces ride the shell's token ladder. The drafts'
> environment (rail, top bar) is not the port's source — it comes from the app.
> The neighbouring cockpit draft
> `screens/analysis/writing-analytics.html` is a catalogue of later modules,
> not an authority: the Stitch README records the folder as a proposal, not a
> specification, and the shelf ledger's authority list does not name it. The
> checkpoint decisions (D1–D8) are pending at the owner's checkpoint and are
> recorded in the spec when they land.

## Why placeholders exist

Fidelity to the drafts without lies. A module whose facts are not stored
keeps its place in the catalogue below, never on the shipped page with an
invented number. The round's mock figures (word counts, dates, shares) are
draft data, never shipping data: the port renders the real value or the
documented neutral.

## The gap list

„Drafted" is what the cockpit draft draws. „Shipped in the wave" is the
interim the wave commits to. „Trigger" is the fact, surface or decision that
must exist before the interim can become the drafted value. „Wave/issue"
names the owner of the trigger.

| # | Drafted | Shipped in the wave | Trigger | Wave/issue |
|---|---|---|---|---|
| 1 | Time-of-day heatmap (weekdays × hours) with a focus-window insight | Nothing; the facts are not stored | Writing sessions with timestamps, stored per write | Later statistics wave |
| 2 | Writing velocity in words per hour, plus today's writing time and a week comparison | Nothing | Session start, end and duration facts | Later statistics wave |
| 3 | Chapter distribution and scene density across the acts | Nothing | A per-chapter/per-scene daily read model | Later statistics wave |
| 4 | Focus lab: Pomodoro sprint timer | Nothing | A timer surface of its own | Separate feature, owner decision |
| 5 | Completion prognosis (a forecast completion date) | Nothing | A deadline goal fact and a pace model | Later statistics wave |
| 6 | Cognitive writing patterns: mean sentence length, dialogue/narration share, repetition index, mood bar | Nothing | A prose-analysis pipeline with stored results | Later statistics wave |
| 7 | Month report button | Nothing | A report surface and its export decision | Later statistics wave |
| 8 | Deadline goal („65.000 Wörter bis 15. Dezember 2026") with a target trajectory chart | The atelier's daily goal only, as a line over real days | A stored deadline goal with a target date | Later statistics wave |
| 9 | Best streak and routine index beside the current streak | The current streak, labelled independent of the window | An all-history streak computation beyond the window | Later statistics wave |
| 10 | Rail entry „Analytik & Metriken" as the way in | The shelf banner's door; no rail entry | A shell navigation decision; the specs place STATS-001 on a canvas under writing | Later statistics wave |
| 11 | AI cost and usage (STATS-002, absent from the cockpit draft) | Nothing | Contract 2.8: a read endpoint over the model-call audit | Phase 2, STATS-002 |
| 12 | Inactive window buttons and the avatar letter at 3.9:1 to 4.4:1 contrast (Design Chamber check, 2026-12-11) | The port maps the draft to the app's tokens; the token gate and the E2E axe run decide | Nothing stored; a token pairing that passes AA in the port | This wave, Task 4 |
| 13 | The book screen's readout tooltip overflows a phone by 5 px, and the main screen's book select is clipped (round audit, 2026-12-11) | The port keeps the readout and the select inside their boxes in whichever form the checkpoint chooses | The checkpoint's D1/D2 forms | This wave, Task 4 |
