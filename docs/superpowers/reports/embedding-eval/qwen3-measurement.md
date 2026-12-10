# Qwen3-Embedding-0.6B local O4 measurement

Date: 2026-12-10. Task 3 of the Qwen3 in-process serving plan (issue
#1208), consuming the probe record `qwen3-probe.md` and Task 2's
generic KV/`position_ids` adapter. Measurement is local only, on the
owner's 9-GB machine, against the local Ollama reference. Rule O4
(owner decision): a file is accepted when both `min_cosine_passages`
and `min_cosine_queries` against the reference are ≥ 0.98; among
accepted files the smallest wins; `batch_size` is the fastest of the
4/8/16 runs by `timings.embed_ms`, ties to the smaller batch.

## Reference and setup

- Ollama reference: tag `qwen3-embedding:0.6b`, manifest digest
  `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`
  (from `qwen3-probe.md` section (e); re-verified this run by
  `curl -s http://127.0.0.1:11434/v1/models` listing the tag and by
  `ollama show` reporting embedding length 1024).
- Candidates: six rows appended to
  `scripts/embedding_eval/catalog-candidates.json`
  (`qwen3-embedding-0.6b-fp32-b{4,8,16}` and
  `qwen3-embedding-0.6b-int8-b{4,8,16}`; catalog still `catalog_version`
  2, now 15 entries). All fields per the brief: `dimensions: 1024`,
  `pooling: "last"`, `normalize: true`, recovered query prefix,
  `max_tokens: 8192`, `license_id: "Apache-2.0"`,
  `license_requires_acceptance: false`, `languages: []` (mirroring the
  embeddinggemma candidate rows).
- Install route: `download_entry` directly (the brief's permitted
  fallback), with the probe scratch files at
  `~/.cache/narrare/probe-qwen3/` hard-linked into
  `~/.cache/narrare/models-qwen3-bench/<entry_id>/` first. The adoption
  pass re-hashed every landed file against the candidate pins and
  wrote each manifest; all six entries reported `entry_state == "ready"`
  with zero network fetches (`source=None`), and the provider's
  `configuration_problems()` returned `[]` for the first candidate
  (batch 4) before the sweep. No model file entered the repo.
- Bench command per run (the `just embed-eval` recipe —
  `uv run python -m scripts.embedding_eval` — invoked through the
  venv interpreter under `/usr/bin/time -v` so the peak RSS is the
  bench process's own):

  ```
  NARRE_MODEL_DIR=~/.cache/narrare/models-qwen3-bench \
  NARRE_EMBEDDING_CATALOG=$PWD/scripts/embedding_eval/catalog-candidates.json \
  NARRE_EMBEDDING_PROVIDER=onnx NARRE_EMBEDDING_MODEL=<candidate id> \
  /usr/bin/time -v .venv/bin/python -m scripts.embedding_eval run \
    --corpus scripts/embedding_eval/corpus/cases-v2.json \
    --cross-check-base-url http://127.0.0.1:11434/v1 \
    --cross-check-model qwen3-embedding:0.6b \
    --note "qwen3 O4 @ 0cb6fac7a"
  ```

  Peak RSS per run is the `.peak.txt` beside each record
  (`peak_rss_mb = ceil(ru_maxrss_KiB / 1024)`), following the pattern in
  `runs/` documented by `minimums.md`. Runs were sequential, one
  candidate at a time. The fp32-b16 run's first two attempts were cut
  by host server restarts (no record written either time — the bench
  writes nothing on failure); the committed fp32-b16 record is the
  third, completed attempt with the identical command.
- **Prefix parity held.** `run_bench` embeds the corpus through the
  provider and hands the *same* templated texts to the reference:
  `texts_for(chunk_texts, "passage")` / `texts_for(query_texts, "query")`
  (`scripts/embedding_eval/__main__.py:340-348`) feed `_cross_check`,
  so the adapter and Ollama embed identically prefixed query texts
  (the recovered prefix, unchanged) and identically raw passage texts.
  The comparison is therefore prefixed-vs-prefixed, never
  prefixed-vs-unprefixed.

## Per-variant results

### int8 — `onnx/model_int8.onnx` (613,527,539 B)

| candidate | record | min cos passages | min cos queries | `timings.embed_ms` | peak RSS (MB) | R@5 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `qwen3-embedding-0.6b-int8-b4` | `runs/2026-12-10-1117-qwen3-embedding-0.6b-int8-b4.json` | 0.6031786867766405 | 0.5592105489140712 | 41371 | 1679 | 0.778 |
| `qwen3-embedding-0.6b-int8-b8` | `runs/2026-12-10-1119-qwen3-embedding-0.6b-int8-b8.json` | 0.6128637972257885 | 0.6094984966486245 | 42867 | 2299 | 0.759 |
| `qwen3-embedding-0.6b-int8-b16` | `runs/2026-12-10-1121-qwen3-embedding-0.6b-int8-b16.json` | 0.6016939612481604 | 0.5828948097946758 | 46553 | 3899 | 0.741 |

Every int8 run's minima (~0.56–0.61) fall far below 0.98, so **int8 is
rejected at every batch size**. (Mean cosines: passages 0.72–0.74,
queries 0.74–0.75 — the int8 graph's vectors diverge from the Q8_0
Ollama reference well past O4's bar.)

### fp32 — `onnx/model.onnx` + `onnx/model.onnx_data` (2,412,022,048 B total)

| candidate | record | min cos passages | min cos queries | `timings.embed_ms` | peak RSS (MB) | R@5 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `qwen3-embedding-0.6b-fp32-b4` | `runs/2026-12-10-1123-qwen3-embedding-0.6b-fp32-b4.json` | 0.9986372646625659 | 0.9988383276230982 | 62394 | 2713 | 0.926 |
| `qwen3-embedding-0.6b-fp32-b8` | `runs/2026-12-10-1126-qwen3-embedding-0.6b-fp32-b8.json` | 0.9986372646625659 | 0.9988383276230982 | 65737 | 3310 | 0.926 |
| `qwen3-embedding-0.6b-fp32-b16` | `runs/2026-12-10-1138-qwen3-embedding-0.6b-fp32-b16.json` | 0.9986372646625659 | 0.9988383276230982 | 98220 | 4828 | 0.926 |

All three fp32 runs clear O4 on both minima (0.9986 / 0.9988 ≥ 0.98).
The minima are identical across batch sizes; `embed_ms` grows with
batch size on this host.

## Verdict (O4 applied literally)

- **Accepted variant: fp32** (`onnx/model.onnx` +
  `onnx/model.onnx_data`) — the only accepted file, hence the smallest
  accepted file. Int8 is rejected at every batch.
- **Fastest batch: 4** — by `timings.embed_ms` among the accepted
  fp32 runs: b4 62394 < b8 65737 < b16 98220 (no tie).
- **Winning file pins** (sha256 / bytes, from the probe downloads,
  re-verified by the adoption hashes at install):

  | file | sha256 | bytes |
  | --- | --- | ---: |
  | `onnx/model.onnx` | `bf27b2f3f9ef9c32ca337d75b361fa99439deaeaefe82e4701b2dbd8439197cc` | 307161415 |
  | `onnx/model.onnx_data` | `f0a61604465929a27e68aa6217c8c89ec6186572f0209fdb7711adda48a9b9a9` | 2093436928 |
  | `tokenizer.json` | `def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a` | 11423705 |

- **Minimums** (formula from `minimums.md`: RAM = next 256-MiB boundary
  at or above `peak_rss_mb + 512`; disk = entry bytes + 256 MiB,
  rounded up to the next whole MiB), from the winning batch's peak
  (`runs/2026-12-10-1123-qwen3-embedding-0.6b-fp32-b4.peak.txt`,
  `peak_rss_mb=2713` — also the leading batch):
  - `min_ram_mb`: 2713 + 512 = 3225 → next 256-MiB boundary **3328**.
  - `min_disk_mb`: 2,412,022,048 + 268,435,456 = 2,680,457,504 B
    = 2556.3 MiB → **2557 MB**.
- **Reference used:** Ollama tag `qwen3-embedding:0.6b`, manifest
  digest `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`.

O4 therefore **passes** for Qwen3 via the fp32 file at batch size 4,
and Task 4's pass branch applies. `RESULTS.md` was regenerated with
`just embed-eval report` (+6 rows, corpus fingerprint `c23bf121`
unchanged).
