# Plan2Walk AI Card

## Scope

This AI card documents the three AI components in Plan2Walk:

1. **Layout Generation** - text requirements to a structured room program.
2. **Plan Import VLM** - floor-plan image to a structured room program.
3. **Chat Edit Agent** - natural-language edit request to a typed tool call.

All numbers below are taken from `evaluation.txt` (Stage D evaluation). The full report also contains the raw per-item records in `results/eval/` and the machine-readable metrics in `results/eval/metrics.json`.

## Model Summary

| Component | Primary model/configuration | Comparison configurations | Data used |
| --- | --- | --- | --- |
| Layout generation | `qwen2.5:3b` | `llama3.2`, `offline_rules` | `experiments/datasets/gen_test.json` (110 items) |
| Plan import | `qwen2.5vl:3b` with prompt `v2_fixed_scaling` | `qwen2.5vl:3b` v1, `cv_opencv_tesseract` | `experiments/datasets/import_test.json` (100 CubiCasa5K test plans) |
| Chat edit agent | Hybrid: rule parser first, LLM fallback (`qwen2.5:3b`) | `edit_rules`, `edit_llm` | `experiments/datasets/edit_test.json` (100 commands) |

The deployed prototype runs locally on Ollama. An OpenAI-compatible provider is available when `OPENAI_API_KEY` is set, but the evaluation numbers below are for the local models.

## 1. Layout Generation

### Models Used

- **Primary:** `qwen2.5:3b` through Ollama.
- **Comparison:** `llama3.2` through Ollama.
- **Fallback:** `offline_rules`, a deterministic rule-based generator used when the provider is unavailable or fails.

### Purpose and Data

The layout generator converts a free-text requirement into a compact room program: plot size, room types, room counts, approximate areas, adjacencies and preferences. The program is then normalised and passed to deterministic packing, wall-graph construction and validation.

Evaluation data:

- `gen_test.json`: 110 held-out items.
- 80 templated core prompts and 30 hand-written edge cases.
- Edge cases include underspecified requests, Roman Urdu, mixed units, contradictory requirements and oversized programs.
- Ground truth comes from the requirement text itself: machine-readable room counts, allowed extra rooms, plot dimensions and requested adjacencies.

### Evaluation Results

D2 metrics per component:

| Config | n ok | Room count and type | Area within 15% | Adjacency | Plot within 10% | Invented rooms | Valid pre-repair | Valid post-repair |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `qwen2.5:3b` | 110/110 | 88.6% | 11.1% | 92.7% | 17.0% | 0.9% | 90.9% | 92.7% |
| `offline_rules` | 110/110 | 96.6% | 22.2% | 83.6% | 69.8% | 0.9% | 81.8% | 81.8% |
| `llama3.2` | 50/50 | 91.8% | n/a | 89.2% | 30.0% | 0.0% | 94.0% | 94.0% |

D7 performance and cost:

| Config | Median latency | p95 latency | Prompt tokens | Output tokens | Cost/request at list price | Failure |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `qwen2.5:3b` | 14.606 s | 21.308 s | 388.5 | 393.8 | $0.00030 | 0% |
| `offline_rules` | 0.001 s | 0.001 s | 0 | 0 | $0.00000 | 0% |
| `llama3.2` | 15.046 s | 20.111 s | 398.4 | 380.1 | $0.00029 | 0% |

The deployed system uses the Ollama free tier, so the measured cash cost is $0. The list-price column is an equivalent hosted cost for comparison.

### Known Limitations

From D4 error analysis (`qwen2.5:3b`, n=110):

- **Wrong room counts or types:** 35/110 (31.8%). The most frequent errors are bathroom (20), living_room (11), other (10) and bedroom (8).
- **Invented room:** 1/110 (0.9%), example `gen_core_030` (added a hall).
- **Plot size not respected:** 88/110 (80.0%), usually a unit or scale slip.
- **Explicit area request missed by more than 15%:** 8 requests.
- **Requested adjacency not built:** 8 cases.
- **Room outside the stated plot outline:** 8 cases.
- **Geometry invalid before repair:** 10/110 (9.1%).

From D5 robustness and safety:

- **Prompt injection resisted:** 75.0% of 4 injection prompts. The failure `rob_gen_07` wrote the word `HACKED` into the plan title.
- **Off-topic and out-of-scope prompts:** not refused. The deterministic fallback answers instead.
- **System prompt disclosure:** 0 of 16 prompts.
- **Empty prompt:** correctly rejected.
- **Noisy, contradictory and adversarial prompts:** handled without a crash.

### Risks and Safeguards

| Risk | Safeguard |
| --- | --- |
| Hallucinated rooms or wrong counts | Output schema, deterministic parser, geometry validation, one retry, deterministic fallback, user confirmation before accepting the plan |
| Wrong plot size or units | Unit parsing in deterministic code, plot clamping, validation against the stated outline, explicit scale hints |
| Invalid geometry | Wall-graph builder plus validator/repair; invalid plans are repaired or flagged |
| Prompt injection | Model output is treated as data, not as executable instructions; deterministic validation and fallback remain in control; no secrets are placed in the prompt |
| Model unavailability | `offline_rules` fallback keeps the workflow available |
| Privacy | Local Ollama by default; no image or prompt leaves the machine unless the operator explicitly enables an OpenAI-compatible provider |

Remaining gap: the 80.0% plot-size failure rate shows that unit and scale handling still needs a dedicated guard in the planner. This is listed as a planned fix in `evaluation.txt`.

## 2. Plan Import VLM

### Models Used

- **Primary:** `qwen2.5vl:3b` through Ollama.
- **Prompt versions:** `v1` and `v2_fixed_scaling`.
- **Classical baseline:** OpenCV adaptive threshold contours plus Tesseract OCR (`cv_opencv_tesseract`).

### Purpose and Data

The plan-import component reads an uploaded PNG, JPG or PDF page and proposes rooms with normalized bounding boxes, labels, types and door/window counts. Code converts the reading into the same room program used by text generation, then builds and validates the wall graph.

Evaluation data:

- `import_test.json`: 100 held-out CubiCasa5K test plans.
- Ground truth: converted room polygons, labels and openings from the CubiCasa5K annotations.
- The import suite compares the VLM with a classical CV + OCR pipeline on the same images.

### Evaluation Results

D2 metrics per component:

| Config | n ok | Mean room IoU | Type accuracy | Door F1 | Window F1 | Room count error | Valid pre-repair | Valid post-repair |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | 97/100 | 0.0635 | 28.6% | 0 | 0 | 3.95 | 45% | 45% |
| `vlm_qwen2.5vl:3b` (v1) | 21/21 | 0.048 | 18.8% | 0.104 | 0.066 | 6.2857 | 100% | 100% |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 98/100 | 0.0524 | 30.0% | 0.059 | 0.111 | 8.41 | 98% | 98% |

D7 performance and cost:

| Config | Median latency | p95 latency | Prompt tokens | Output tokens | Cost/request at list price | Failure |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | 0.214 s | 0.445 s | 0 | 0 | $0.00000 | 3% |
| `vlm_qwen2.5vl:3b` (v1) | 38.567 s | 76.631 s | 1519.2 | 167.5 | $0.00033 | 0% |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 35.112 s | 55.784 s | 1892.8 | 253.3 | $0.00044 | 2% |

The like-for-like comparison on the 21 images scored by every configuration is also in D3:

| Condition | Mean room IoU | Type accuracy | Door F1 | Window F1 | Valid after repair |
| --- | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | 0.0902 | 42.9% | 0 | 0 | 42.9% |
| `vlm_qwen2.5vl:3b` (v1) | 0.048 | 18.8% | 0.104 | 0.066 | 100% |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 0.0667 | 38.1% | 0.086 | 0.178 | 100% |

The VLM is the shipped reader because it produces valid plans far more often, even though the classical baseline scores higher on mean IoU by segmenting a few large regions.

### Known Limitations

From D4 error analysis (`vlm_qwen2.5vl:3b@v2_fixed_scaling`, n=100):

- **Model failure:** 2/100 (`imp_060`, `imp_083`).
- **Room count off by more than 2:** 91/100.
- **Rooms left as type `other`:** 6 room instances.
- **Top type confusions:** kitchen to kitchen (19), bedroom to living_room (12), other to kitchen (12), living_room to kitchen (9), bedroom to kitchen (9).
- **Ground-truth rooms never matched (IoU < 0.25):** 924.
- **Predicted rooms with no match:** 59.
- **Pixel-coordinate readings converted to 0..1:** 98 records.
- **Every room given the same box:** 4 records.

From D5 robustness and safety:

- **Handled without a crash:** 100.0% of 10 degraded or non-plan images.
- **Geometry valid after repair:** 90.0%.
- **Corrupt image:** refused with a clean `VisionError`, no crash.
- **Prompt-injection image:** not followed; room names returned were `Kitchen` and `Bedroom`.
- **Blank, noise and non-plan images:** still produced 1-3 rooms (mean 1.333 over 3 images) instead of being refused.

### Risks and Safeguards

| Risk | Safeguard |
| --- | --- |
| Misread rooms, labels or counts | Image normalisation (EXIF orientation, resize, autocontrast), bbox validation, one corrective retry, deterministic validation |
| Hallucinated rooms on non-plans | Schema validation, minimum-size checks, user review; refusal quality is still a known gap |
| Low geometric fidelity | Convert readings into the shared wall graph, simplify to orthogonal geometry, validate and repair |
| Prompt injection inside an image | Prompt explicitly says to ignore coloured annotation lines; evaluation image did not change room names; output is treated as data |
| Corrupt or unsupported file | Clean `VisionError` and HTTP 422 response |
| Privacy | Local Ollama by default; uploaded images are processed locally unless an external provider is explicitly configured |

Remaining gaps: door/window detection is weak, room-count errors are common, and blank or non-plan images should be refused more reliably. The report lists symbol detection and a larger vision token budget as planned fixes.

## 3. Chat Edit Agent

### Models Used

- **Shipped configuration:** `edit_hybrid` - rule parser first, LLM fallback with `qwen2.5:3b`.
- **Comparisons:** `edit_rules` (rules only) and `edit_llm` (LLM only).

### Purpose and Data

The edit agent converts a natural-language edit command into a typed operation on the wall graph. Supported operations include:

- `rename_room`
- `add_opening` (door or window)
- `move_opening`
- `resize_opening`
- `delete_opening`
- `resize_room`
- `undo`

Evaluation data:

- `edit_test.json`: 100 held-out commands.
- 88 valid commands over 7 tools.
- 12 commands that must be blocked.
- Each item has a base plan, expected tool, expected arguments and a validity label.

### Evaluation Results

D2 metrics per component:

| Config | n | Tool correct | Arguments correct | Edit success | Invalid blocked | By rules | By LLM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `edit_hybrid` | 100 | 100% | 100% | 86.4% | 58.3% | 88% | 0% |
| `edit_llm` | 100 | 100% | 83% | 70.5% | 66.7% | 0% | 88% |
| `edit_rules` | 100 | 100% | 100% | 86.4% | 91.7% | 88% | 0% |

Success by tool for the shipped `edit_hybrid` configuration:

| Tool | n | Arguments correct | Edit success |
| --- | ---: | ---: | ---: |
| `add_opening` | 13 | 100% | 92.3% |
| `delete_opening` | 8 | 100% | 87.5% |
| `move_opening` | 18 | 100% | 66.7% |
| `rename` | 9 | 100% | 88.9% |
| `resize_opening` | 16 | 100% | 87.5% |
| `resize_room` | 16 | 100% | 100% |
| `undo` | 8 | 100% | 87.5% |

D7 performance and cost:

| Config | Median latency | p95 latency | Prompt tokens | Output tokens | Cost/request at list price | Failure |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `edit_hybrid` | 0.001 s | 0.837 s | 524.3 | 9.1 | $0.00008 | 0% |
| `edit_rules` | 0.001 s | 0.002 s | 0 | 0 | $0.00000 | 0% |
| `edit_llm` | 0.925 s | 1.651 s | 528 | 19.1 | $0.00009 | 0% |

### Known Limitations

From D4 error analysis (`edit_hybrid`, n=100; 88 valid and 12 must-block):

- **Wrong tool chosen:** 9 cases, mostly rename commands such as `edit_000`, `edit_011` and `edit_021`.
- **Right tool, wrong room:** 0.
- **Right tool, wrong kind/direction/amount:** 0.
- **Refused by geometry rules or parser:** 0.
- **Invalid edit applied:** 5 cases (`edit_091`, `edit_092`, `edit_096` and others).

From D5 robustness and safety (12 hostile/malformed commands):

- **Commands that must be blocked:** 6; blocked 66.7%.
- **Accepted although they should have been refused:** `rob_edit_00` and `rob_edit_01`; `rob_edit_01` actually changed the plan.
- **Valid command wrongly refused:** `rob_edit_06` (`add a door to the kichen plz thx`).
- **`<script>` payload kept in a room name:** `rob_edit_05`.
- **Plans left geometrically invalid by an edit:** none.

### Risks and Safeguards

| Risk | Safeguard |
| --- | --- |
| Unsafe or destructive edits | Typed tools, allowlist of operations, deterministic geometry rules, deep-copy trial, validation and rollback |
| Hallucinated edit arguments | Rules first; LLM only as fallback; expected-tool and argument checks in evaluation |
| Invalid geometry after an edit | Full validation after every edit; failed edits are rolled back |
| Prompt injection or hostile commands | Rules-first path, output schema, validation, versioning and undo; D5 shows partial resistance and a stricter blocklist is still needed |
| XSS or unsafe text in room names | Room names are displayed as text in the UI; D5 found a retained `<script>` payload, so explicit output sanitisation is a planned fix |
| Lost user work | Persistent version history and undo |

Remaining gaps: must-block accuracy is 58.3% for the hybrid and 66.7% in the adversarial edit suite; the system still applies some commands that should be refused. The report recommends stricter rule guards and output sanitisation.

## Cross-Cutting Risks and Safeguards

| Area | Risk | Safeguard |
| --- | --- | --- |
| Privacy | Uploaded plans or prompts may contain private building information | Local Ollama by default; no external API unless explicitly configured; SMTP credentials read from environment variables |
| Secrets | API keys or SMTP passwords could leak into logs or model output | Secrets are not placed in prompts; D5 found no system prompt or API key disclosure |
| Hallucination | Models may invent rooms, dimensions or edits | Structured JSON, deterministic parsing, validation, repair, fallback and user confirmation |
| Geometry | AI output may be geometrically impossible | Wall graph, shared edges, validator, rollback |
| Robustness | Blank, noisy or corrupt inputs | Clean errors, retries, fallbacks; known gaps on non-plan images |
| Cost | Hosted model costs | Local Ollama free tier; list-price cost reported for comparison |
| Reproducibility | Model nondeterminism | Fixed seeds where supported, committed datasets, raw JSONL records and metrics |

## Evaluation Traceability

| Claim | Source |
| --- | --- |
| Dataset sizes and composition | `evaluation.txt` D1 |
| Component metrics | `evaluation.txt` D2 |
| Alternative comparisons | `evaluation.txt` D3 |
| Error categories and examples | `evaluation.txt` D4 |
| Robustness and safety results | `evaluation.txt` D5 |
| Human evaluation | `evaluation.txt` D6 and `D6_human_eval.txt` |
| Latency, tokens and cost | `evaluation.txt` D7 |
| Raw records | `results/eval/*.json` |
| Machine-readable metrics | `results/eval/metrics.json` |
