# Knowledge evaluation fixtures

`knowledge-v1` contains 30 independent cases. Each file pairs German and English
versions of the same situation with references in that language. A translation
is a second evaluation unit, not an independent story. The ten cases for each
task use the same split in both languages: 01–06 for development, 07–10 held out.

Use `--split dev` for development comparisons and prompt work. Reserve `heldout`
for evaluation. It is a public test set: these texts may appear in training or
prompt tuning. Results describe these cases and cannot establish blind
generalisation. An empty fake run checks accounting only.

## Reading the references

- Extraction targets named, identifiable story elements and explicit links.
  Shared job titles marked `ambiguous` cannot establish identity on their own.
  The two anonymous fragments have no identifiable named subject.
- Consistency cases pair chapters in reading order. Each finding cites one
  exact passage from each side. Attribute words help locate a claim; a lexical
  match alone cannot verify a contradiction. Controls allow for movement,
  elapsed time and similar names.
- Interview inputs are the author's opening message. Each inner list in
  `content_terms` gives alternatives for one fact. Tags follow explicit
  requests; aliases and relationships come from the message.

## Origin, rights and review

OpenCode (openai/gpt-6.3-astra) generated the synthetic scenes, messages and
references in both languages specifically for Narrare. They are original work
redistributed under the repository's MIT license. No user manuscripts, personal
data or third-party passages were used. The manifest records the generation
date and rights statement for the author named in every case.

`review: single` records the author's check of the references. On 2026-12-28,
a separate AI session (openai/gpt-6.3-astra) independently checked the initial
references and identified corrections. The manifest records that check under
`independent_ai_review`. There was no human domain review or second rating.

## Language declarations

Each manifest declares its ordered `languages`. When the repository locale
registry (`i18n/registry/locales.json`) is present, the declaration must be a
registry-ordered subset of its locales. A standalone copy of `scripts/` without
the registry uses the manifest's declared order as its language source.

## Versioning

The fingerprint covers the paths and exact bytes of the manifest and case JSON
files. Once released, changing even one byte requires a new dataset version
in a new directory with its own fingerprint. Keep earlier versions intact so
historical records can still be checked.
