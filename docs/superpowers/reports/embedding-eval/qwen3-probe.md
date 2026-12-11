# Qwen3-Embedding-0.6B export probe

Date: 2026-12-10. Task 1 of the Qwen3 in-process serving plan
(`docs/superpowers/plans/2026-12-10-qwen3-embedding-serving-plan.md`),
issue #1208. This record is the input for Tasks 2 (adapter feeds) and 3
(bench candidates + measurement). Model files were downloaded to the
scratch dir outside the repo, `~/.cache/narrare/probe-qwen3/`; no model
file is committed.

Upstream repo: `onnx-community/Qwen3-Embedding-0.6B-ONNX`, revision
`c25a394dd583836952667c12f008335071b3f43d` (HF API `sha`, 2026-12-10).

## (a) Upstream file list and cache inputs per variant

Source: `GET https://huggingface.co/api/models/onnx-community/Qwen3-Embedding-0.6B-ONNX/tree/main?recursive=true`
(sizes below are the API `size` / LFS `size` values; every downloaded
file's `sha256sum` matched the API LFS `oid`, which is the content
sha256). Non-candidate variants were downloaded, parsed, and deleted
from the scratch dir; candidate graphs were opened with ONNX Runtime
(section b). Graph-input parsing for the cache question used
`onnx.load_model(path, load_external_data=False)` and counted
`past_key_values.*` inputs.

Every `.onnx` variant in the repo (8 graph files, 2 with external data):

| path | bytes | sha256 (= API LFS oid; downloaded except as noted) | inputs | past_key_values inputs | `position_ids` | outputs |
| --- | ---: | --- | ---: | ---: | --- | ---: |
| `onnx/model.onnx` | 307161415 | `bf27b2f3f9ef9c32ca337d75b361fa99439deaeaefe82e4701b2dbd8439197cc` | 59 | 56 | yes | 57 |
| `onnx/model.onnx_data` | 2093436928 | `f0a61604465929a27e68aa6217c8c89ec6186572f0209fdb7711adda48a9b9a9` | — (external data) | — | — | — |
| `onnx/model_fp16.onnx` | 583522 | `f376cf065d912675dd559270e19361367ebc28c938b9811dd61d5834c78d0834` | 59 | 56 | yes | 57 |
| `onnx/model_fp16.onnx_data` | 1199927296 | `06fbfded30166e3a33fe5252d7002ed1c370a4ec1bf45aba778cdf6cf7d31439` (API oid; data file not downloaded — graph-only parse) | — (external data) | — | — | — |
| `onnx/model_int8.onnx` | 613527539 | `6d0ea863f78b4a84afa3c7fcba1ec341572b5e28121aef77b7092b1dfdf679c7` | 59 | 56 | yes | 57 |
| `onnx/model_quantized.onnx` | 613527631 | `87cd124e0ef1fd1f223ebc283efccbaeac386d0b08344701c46975d0657b591f` | 59 | 56 | yes | 57 |
| `onnx/model_uint8.onnx` | 613527631 | `87cd124e0ef1fd1f223ebc283efccbaeac386d0b08344701c46975d0657b591f` | 59 | 56 | yes | 57 |
| `onnx/model_q4.onnx` | 914121462 | `8be554b37368134c3f38613c6f6ad0b7bb5f3a6465ab87574dbc0dcf24daa428` | 59 | 56 | yes | 57 |
| `onnx/model_q4f16.onnx` | 567458583 | `7f9ebb9a77c428f2b4c2d8ed8a2ee64f292a0b1ce7a3f027ccaaef150ef7bdd1` | 59 | 56 | yes | 57 |
| `onnx/model_bnb4.onnx` | 886593402 | `043b1fad2d02dc5c59de13deb8b059aab093b1e3f85d5554edb73dc2e0abacd1` | 59 | 56 | yes | 57 |

Notes:

- `model_quantized.onnx` and `model_uint8.onnx` are byte-identical:
  same API LFS oid and size, and `cmp` on the two downloads reported
  no differences.
- Every variant's first three inputs are `input_ids`, `attention_mask`,
  `position_ids`; its last two are `past_key_values.27.key` /
  `past_key_values.27.value`; its first output is `last_hidden_state`
  and it declares 56 `present.*` outputs (28 layers × key/value).

**No-cache verdict: no variant lacks cache inputs.** All 8 `.onnx`
variants declare `position_ids` plus 56 `past_key_values.*` inputs
(28 layers, key and value each). There is no no-cache variant of these
weights upstream, so the probe STOP for that condition does not fire
and Task 2 proceeds on the generic-feed approach.

Other repo files (for completeness, API sizes): `.gitattributes` 1689,
`README.md` 2413, `added_tokens.json` 707, `chat_template.jinja` 4116,
`config.json` 1576, `generation_config.json` 122, `merges.txt` 1671853,
`special_tokens_map.json` 613, `tokenizer.json` 11423705,
`tokenizer_config.json` 9731, `vocab.json` 2776833.

## (b) Candidate files to pin — hashes and graph inventories

Candidates are `fp32` (`onnx/model.onnx` + external data — the file the
recovered catalog row named) and `int8` (`onnx/model_int8.onnx`), the
two variants the plan's Tasks 3–4 measure and pin ("smallest accepted
wins"). Pins, from the real downloads in the scratch dir
(`sha256sum`, `stat -c%s`):

| variant | file | sha256 | bytes |
| --- | --- | --- | ---: |
| fp32 | `onnx/model.onnx` | `bf27b2f3f9ef9c32ca337d75b361fa99439deaeaefe82e4701b2dbd8439197cc` | 307161415 |
| fp32 | `onnx/model.onnx_data` | `f0a61604465929a27e68aa6217c8c89ec6186572f0209fdb7711adda48a9b9a9` | 2093436928 |
| int8 | `onnx/model_int8.onnx` | `6d0ea863f78b4a84afa3c7fcba1ec341572b5e28121aef77b7092b1dfdf679c7` | 613527539 |
| both | `tokenizer.json` | `def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a` | 11423705 |

Method (per candidate):

```
uv run --with onnxruntime python -c "
import onnxruntime as ort, sys
s = ort.InferenceSession(sys.argv[1], providers=['CPUExecutionProvider'])
print('INPUTS', len(s.get_inputs()))
for i in s.get_inputs(): print(f'{i.name}={i.shape} {i.type}')
print('OUTPUTS', len(s.get_outputs()))
for o in s.get_outputs(): print(f'{o.name}={o.shape} {o.type}')
" onnx/model.onnx   # and likewise onnx/model_int8.onnx
```

The fp32 and int8 inventories are identical (`diff` clean); both are
recorded verbatim below.

### fp32 — `onnx/model.onnx` inputs and outputs

```
INPUTS 59
input_ids=['batch_size', 'sequence_length'] tensor(int64)
attention_mask=['batch_size', 'total_sequence_length'] tensor(int64)
position_ids=['batch_size', 'sequence_length'] tensor(int64)
past_key_values.0.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.0.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.1.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.1.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.2.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.2.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.3.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.3.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.4.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.4.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.5.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.5.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.6.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.6.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.7.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.7.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.8.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.8.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.9.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.9.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.10.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.10.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.11.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.11.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.12.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.12.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.13.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.13.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.14.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.14.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.15.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.15.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.16.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.16.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.17.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.17.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.18.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.18.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.19.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.19.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.20.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.20.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.21.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.21.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.22.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.22.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.23.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.23.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.24.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.24.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.25.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.25.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.26.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.26.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.27.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.27.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
OUTPUTS 57
last_hidden_state=['batch_size', 'sequence_length', 1024] tensor(float)
present.0.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.0.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.1.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.1.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.2.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.2.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.3.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.3.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.4.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.4.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.5.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.5.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.6.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.6.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.7.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.7.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.8.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.8.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.9.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.9.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.10.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.10.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.11.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.11.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.12.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.12.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.13.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.13.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.14.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.14.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.15.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.15.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.16.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.16.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.17.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.17.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.18.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.18.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.19.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.19.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.20.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.20.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.21.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.21.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.22.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.22.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.23.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.23.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.24.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.24.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.25.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.25.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.26.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.26.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.27.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.27.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
```

### int8 — `onnx/model_int8.onnx` inputs and outputs

```
INPUTS 59
input_ids=['batch_size', 'sequence_length'] tensor(int64)
attention_mask=['batch_size', 'total_sequence_length'] tensor(int64)
position_ids=['batch_size', 'sequence_length'] tensor(int64)
past_key_values.0.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.0.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.1.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.1.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.2.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.2.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.3.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.3.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.4.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.4.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.5.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.5.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.6.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.6.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.7.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.7.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.8.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.8.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.9.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.9.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.10.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.10.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.11.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.11.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.12.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.12.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.13.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.13.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.14.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.14.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.15.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.15.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.16.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.16.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.17.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.17.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.18.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.18.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.19.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.19.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.20.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.20.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.21.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.21.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.22.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.22.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.23.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.23.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.24.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.24.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.25.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.25.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.26.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.26.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.27.key=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
past_key_values.27.value=['batch_size', 8, 'past_sequence_length', 128] tensor(float)
OUTPUTS 57
last_hidden_state=['batch_size', 'sequence_length', 1024] tensor(float)
present.0.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.0.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.1.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.1.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.2.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.2.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.3.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.3.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.4.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.4.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.5.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.5.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.6.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.6.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.7.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.7.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.8.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.8.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.9.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.9.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.10.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.10.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.11.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.11.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.12.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.12.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.13.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.13.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.14.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.14.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.15.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.15.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.16.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.16.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.17.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.17.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.18.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.18.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.19.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.19.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.20.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.20.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.21.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.21.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.22.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.22.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.23.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.23.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.24.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.24.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.25.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.25.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.26.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.26.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.27.key=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
present.27.value=['batch_size', 8, 'total_sequence_length', 128] tensor(float)
```

Leading-dim kinds (per input, both candidates):

- Dimension 0 (`batch_size`) is **symbolic** (a string) on all 59
  inputs and all 57 outputs. No input declares a static batch size.
- `input_ids` / `position_ids`: `['batch_size', 'sequence_length']`
  (dim 1 symbolic `sequence_length`), `tensor(int64)`.
- `attention_mask`: `['batch_size', 'total_sequence_length']`
  (dim 1 symbolic, named `total_sequence_length`), `tensor(int64)`.
- All 56 `past_key_values.<layer>.key|value` (layers 0–27):
  `['batch_size', 8, 'past_sequence_length', 128]`, `tensor(float)` —
  dim 0 symbolic, dim 1 static `8`, dim 2 symbolic
  `past_sequence_length`, dim 3 static `128`.
- Embedding output: `last_hidden_state=['batch_size', 'sequence_length', 1024]`
  `tensor(float)` (rank 3). All 56 `present.<layer>.key|value` outputs:
  `['batch_size', 8, 'total_sequence_length', 128]`, `tensor(float)`.

## (c) Tokenizer facts

From the downloaded `tokenizer_config.json` (lines 234–236):

- `padding_side`: `"left"`
- `model_max_length`: `131072`
- `pad_token`: `"<|endoftext|>"`

`tokenizer.json` itself declares no padding/truncation:
`padding: None`, `truncation: None` (JSON fields and
`tokenizers.Tokenizer.from_file('tokenizer.json').padding/.truncation`
both `None`; the `tokenizers` binding exposes no `model_max_length`).
So the `left` padding side and the 131072 length are upstream
`tokenizer_config.json` facts, not settings of the bare
`tokenizer.json` the adapter loads. Task 2 should note the adapter
right-pads today (spec `2026-12-10-qwen3-embedding-serving-design.md`
lines 164–169 anticipated this check).

Model `config.json` (for the distinct "max" numbers): `hidden_size`
1024, `num_hidden_layers` 28, `max_position_embeddings` 32768,
`use_cache` true. Three different maxima therefore exist — tokenizer
`model_max_length` 131072, context 32768, recovered catalog
`max_tokens` 8192 (section d).

## (d) Recovered catalog row — confirmation and correction

Recovered with `git show 0e7ae7c00^:app/kernel/embeddings/catalog.json`.
The `qwen3-embedding-0.6b` entry there reads (values verbatim):
`repo` `onnx-community/Qwen3-Embedding-0.6B-ONNX`, `model_file`
`onnx/model.onnx`, `tokenizer_file` `tokenizer.json`, `files` with
blank `sha256` and `bytes` 0 for both files (never pinned),
`dimensions` 1024, `pooling` `last`, `normalize` true, `role_rules`
`{"query": "Instruct: Retrieve passages that answer the query\nQuery: "}`
(with a real newline and a trailing space after `Query:`),
`max_tokens` 8192, `batch_size` 8, `license_id` `Apache-2.0`,
`license_requires_acceptance` false, `languages` [].

- Dimensions 1024 — **confirmed**: `config.json` `hidden_size` 1024,
  `last_hidden_state` last dim 1024 (section b), and the Ollama
  reference reports embedding length 1024 (section e).
- Pooling `last` — **confirmed**: the official Qwen card pools with
  `last_token_pool(outputs.last_hidden_state, batch_dict['attention_mask'])`,
  and the ONNX repo README calls the extractor with
  `pooling: "last_token"`, `normalize: true`. The graph has no
  pre-pooled embedding output (section b), so the adapter's `last`
  pooling over `last_hidden_state` is the matching rule.
- `max_tokens` 8192 — **confirmed as the recovered cap**; it is not the
  tokenizer max (131072, section c) and is re-decided by measurement
  only in the sense that Task 3/4 carry it forward unchanged.
- Query prefix — **discrepancy flagged**. The recovered prefix is
  `"Instruct: Retrieve passages that answer the query\nQuery: "`.
  The official Qwen3-Embedding-0.6B card (and the ONNX repo README)
  instead builds queries as
  `f'Instruct: {task}\nQuery:{query}'` with
  `task = 'Given a web search query, retrieve relevant passages that answer the query'`
  — a longer task sentence, lower-case `retrieve`, and **no** space
  after `Query:`. The probe records both verbatim and does not alter
  the recovered prefix: the design lists "no change to … prefixes
  beyond the recovered Qwen3 row" as a non-goal, and the plan's Tasks
  3–4 pin the recovered string. Whether the coordinator/owner wants
  the official wording substituted before Task 3 measures is their
  call; it is not silently switched here.
- `batch_size` 8 in the recovered row was provisional; Task 3's
  measured fastest batch (b4/b8/b16) decides the shipped value.

## (e) Local Ollama reference

State found on this host: no `ollama` on `PATH` and no server listening
(`curl http://127.0.0.1:11434/v1/models` → connection refused). The
binary exists off-PATH at `~/.local/opt/ollama/bin/ollama` (client
version 0.40.19); its models dir `~/.ollama/models` was empty. Started
`ollama serve` (log `/tmp/opencode/ollama-serve.log`, still running at
probe end) and pulled the registry tag that serves
Qwen3-Embedding-0.6B:

```
$ ollama pull qwen3-embedding:0.6b        # success, 639 MB
$ ollama list
NAME                    ID              SIZE      MODIFIED
qwen3-embedding:0.6b    ac6da0dfba84    639 MB
```

`ollama show qwen3-embedding:0.6b` (0.40.19, non-verbose) reports
`architecture qwen3`, `parameters 595.78M`, `context length 32768`,
`embedding length 1024`, `quantization Q8_0`, capabilities
`tools` / `thinking` / `embedding`. It prints **no digest line** in
this version. The local manifest
`~/.ollama/models/manifests/registry.ollama.ai/library/qwen3-embedding/0.6b`
gives the full digest `sha256:ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d`
(the `ac6da0dfba84` ID above; manifest blob size 530), with model
layer `sha256:06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439`
(size 639150592).

Proof line, verbatim:

```
$ curl -s http://127.0.0.1:11434/v1/models
{"object":"list","data":[{"id":"qwen3-embedding:0.6b","object":"model","created":1796899467,"owned_by":"library"}]}
```

**The local Qwen3 reference is obtainable** (`qwen3-embedding:0.6b`,
digest above), so that STOP does not fire either.

## Verdict

- (a) 8 `.onnx` variants upstream; **none lacks cache inputs** — all
  declare `position_ids` + 56 `past_key_values.*` inputs and 56
  `present.*` outputs. No STOP.
- (b) Candidates to pin: fp32 (`onnx/model.onnx` +
  `onnx/model.onnx_data`) and int8 (`onnx/model_int8.onnx`), plus
  `tokenizer.json`; pins in the table above. Both graphs: 59 inputs,
  57 outputs, symbolic `batch_size` leading dim everywhere,
  `last_hidden_state` rank 3 ending in static 1024.
- (c) Upstream `padding_side` is `left`; `model_max_length` 131072;
  bare `tokenizer.json` has no padding set.
- (d) Recovered row confirmed on dimensions/pooling/`max_tokens`;
  query-prefix wording differs from the official card's example —
  flagged, not changed (see section d).
- (e) Local Ollama reference `qwen3-embedding:0.6b` pulled and serving
  on `127.0.0.1:11434`; no STOP.
