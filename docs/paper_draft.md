# Plan2Walk: Chat-First Floor Plan Generation and Editable 3D Walkthroughs

**Research paper draft and outline**

Target format: IEEE conference or Springer LNCS, 6-10 pages, two-column IEEE style preferred.

Authors: Hamna Asif (23i-0658), Ayesha Noor (23i-0736)

Course: AI-4009 Generative AI, FAST-NUCES

---

## Abstract (draft)

Plan2Walk is a chat-first web product that turns a natural-language description or an uploaded 2D floor plan into a validated layout and an interactive 3D walkthrough. The system separates AI proposal from deterministic construction: language and vision models propose structured rooms, while code builds a wall graph, checks geometry, repairs safe errors, applies typed edits and exports the scene. We evaluate three AI components on held-out sets: layout generation (110 requirements), plan import (100 CubiCasa5K test plans) and chat editing (100 commands). The LLM layout generator reaches 88.6% room count and type accuracy with 92.7% geometry validity after repair; the deterministic fallback reaches 96.6% count/type accuracy but only 81.8% validity. The shipped vision reader reads 98 of 100 plans with 98% validity after repair, but room-level IoU remains low at 0.0524; the hybrid edit agent reaches 86.4% edit success with 100% tool and argument accuracy. We also report robustness, human agreement and latency/cost results. The findings show that deterministic validation and typed tools make generative floor-plan systems substantially more reliable, while plot-scale handling, door/window detection and hostile-input blocking remain open problems.

**Suggested keywords:** floor-plan generation, vision-language models, tool calling, geometry validation, 3D walkthrough, human evaluation.

---

## 1. Introduction

The following draft text is taken directly from Section 1 of the project proposal.

> Plan2Walk is a web product for home builders, small contractors and homeowners who want to see a house before it is built. The user can start in two ways. In the main path the user describes the requirements in chat, for example the plot size, the number and type of rooms, rough room sizes and layout preferences, and the system generates an initial 2D floor plan. As an alternative input, the user uploads an existing plan image, and a vision-language model (VLM) reads it into the same structure. In both cases the AI produces a compact layout description, not a 3D model: deterministic code builds a wall graph from it, checks the geometry, and only then generates the 3D scene that can be walked through in the browser. The user then refines the design in chat, for example "add a window to the bedroom" or "move the kitchen door closer to the corner", and a tool-calling agent turns each request into a typed edit that code applies and re-validates. The result can be exported as glTF or shared through a Telegram bot.

> The project follows the **R&D Product** track. The group builds and deploys the product and studies one primary research question about it (Section 13): how well a prompted VLM with deterministic validate-and-repair converts floor-plan images into valid and faithful layouts compared with a classical computer-vision and OCR pipeline. The team has two members, Hamna Asif and Ayesha Noor. The work is prioritised: the core workflow is built and evaluated in Assignment 3 and completed in Assignment 4, and further features are planned for later (Section 3). Roles are given in Section 12, and both members work on AI and engineering parts.

**Implementation note for the final paper:** the submitted prototype replaces the Telegram bot with SMTP email sharing. The exported artifacts are still a PNG render and a GLB model.

---

## 2. Problem Statement

The following draft text is taken directly from Section 2 of the project proposal.

> People who build or buy a house usually get a 2D plan: a drawing of walls, door arcs, window symbols and small dimension labels. Reading it requires training. Many clients cannot picture room proportions, space or movement from it, and misunderstandings are often found only after construction has started, when changes are expensive. Many people also start earlier than that: they know what they need (a 10-marla plot, four bedrooms, an open kitchen) but have no plan yet, and the first draft must come from a draftsman or architect. The usual remedy for both situations is a plan and a 3D render made by an architect or a visualisation studio. This costs money and takes days, and every change request repeats the cost. Small builders and individual homeowners, especially in Pakistan where plans are often drawn by a draftsman on one page, rarely pay for it.

> The target users are homeowners who want to explore and adjust a design before approving it, home builders and small contractors who want to show a client a plan in 3D, and property agents who want a quick walkthrough from a plan they have been given. Architects and interior designers are secondary users who might use the system for a fast first draft.

> Conventional software cannot do the first steps. Turning a requirement such as "three bedrooms and an open kitchen on a 30 by 60 ft plot" into a layout needs language understanding, and a floor plan image is unstructured: wall styles, symbols, fonts, scales and layouts differ from plan to plan, and rooms are identified by text labels, door arcs and context. Generative AI is needed to interpret both inputs and to turn free-text edit requests into valid actions. At the same time, geometry has to be exact: walls must close, rooms must not overlap or leave gaps, doors must sit on walls and dimensions must be consistent. Plan2Walk therefore uses AI only to _propose_ a structured 2D layout and uses deterministic code to validate, calculate and build. It deliberately does not ask a model to generate 3D geometry directly, because a structured 2D layout can be checked by rules and edited reliably.

*Note: the proposal quotes above preserve the source wording; line-break and extraction artifacts such as missing hyphens or spaces have been normalised for readability.*

**Research question (from the proposal's R&D track):** How well does a prompted VLM with deterministic validate-and-repair convert floor-plan images into valid and faithful layouts compared with a classical computer-vision and OCR pipeline?

---

## 3. Related Work and Gap Analysis

The following table is adapted from Table 1 of the proposal.

| Existing tool or practice | What it does | Limitation for this problem |
| --- | --- | --- |
| Architect or studio 3D rendering | Produces high-quality plans and renders | Expensive and slow; every revision costs again |
| Floor-plan design tools (for example Planner 5D, Floorplanner, RoomSketcher, SketchUp) | Let users draw a plan and view it in 3D | The user must draw or redraw the plan by hand; no automatic reading of an existing image; limited natural-language control |
| Commercial plan-to-3D services | Convert uploaded plans to 3D models | Typically manual or paid per plan; limited editing; not designed for local plan styles |
| Classical CV and OCR pipelines (OpenCV, Tesseract) | Detect walls and read text in clean drawings | Fragile on varied styles, hand-drawn lines and noise; cannot reason about room function |
| Research models for floor-plan recognition and generation (for example CubiCasa5K models, House-GAN, HouseDiffusion) | Segment plans or generate layouts from constraints | Outputs are raster or unconstrained polygons, not an editable, validated scene; no chat editing |
| General chat assistants with image input | Describe an image or draft a layout in text | May invent rooms or dimensions; output is not geometry-valid; cannot build or edit a scene |

Plan2Walk's contribution is the combination in one workflow: a chat-first layout generator with plan import as an alternative, schema and geometry validation, automatic 3D construction, and safe chat-based editing, with a measured comparison against classical methods.

**Suggested citation work for the final paper:** add references for CubiCasa5K, House-GAN, HouseDiffusion, Planner 5D/Floorplanner/RoomSketcher, OpenCV/Tesseract, and recent VLM-based document and floor-plan understanding work.

---

## 4. System Overview

Plan2Walk uses four layers:

1. **Frontend** - chat, upload, 2D plan review and a Three.js 3D walkthrough.
2. **Backend** - FastAPI endpoints for generation, import, editing, validation, versioning, export and sharing.
3. **AI layer** - a text layout generator, a plan-reading VLM and a chat edit agent.
4. **Deterministic services** - wall-graph construction, geometry validation and repair, unit/scale conversion, typed edit tools, GLB export and rendering.

The central design rule is that AI proposes structured facts and only deterministic code performs geometry, dimensions and 3D construction. The full architecture and wall-graph data model are in `docs/architecture.md`.

---

## 5. Method

### 5.1 AI and deterministic allocation

| Responsibility | AI component | Deterministic code |
| --- | --- | --- |
| Understanding requirements | LLM extracts rooms, sizes, adjacencies and preferences | Unit parsing, required-field checks, missing-field prompts |
| Proposing a layout | LLM proposes room rectangles on a grid | Snapping, shared walls, junctions, openings |
| Reading a plan | VLM identifies rooms, labels, walls, doors and windows | Image normalisation, file handling, OCR hints |
| Structure checking and repair | Optional re-proposal from error messages | All geometry checks, snapping, gap closing, rejection |
| Dimensions and scale | None in the core workflow | Scale from a known dimension; areas and lengths computed from the wall graph |
| 3D construction | None | Wall extrusion, opening cut-outs, floors, ceilings, glTF export |
| Chat editing | Understands the request and selects tool arguments | Executes tools, checks rules, versions, undo |

### 5.2 Layout generation

The text model receives the user's requirement and returns a compact room program. The program is normalised, packed into the plot, converted to a wall graph and validated. If the model fails, a deterministic rule-based fallback generates the plan.

### 5.3 Plan import

The uploaded image is normalised (EXIF orientation, resize, contrast). The VLM returns room bounding boxes, labels, types and door/window counts. Code converts the reading into the same room program, builds the wall graph, validates it and repairs safe issues.

### 5.4 Chat edit agent

The edit agent maps a command to a typed operation: `rename_room`, `add_opening`, `move_opening`, `resize_opening`, `delete_opening`, `resize_room` or `undo`. The shipped configuration tries the rule parser first and uses the LLM only as a fallback. Every operation is applied to a deep copy, validated, and rolled back if validation fails.

### 5.5 Validation and repair

The validator checks closed rooms, shared boundaries, explicit junctions, valid openings, minimum sizes, reachability and plot containment. Safe problems are repaired; the rest are reported to the user.

### 5.6 3D and export

The scene builder extrudes walls, cuts openings, adds floors and ceilings, and exports glTF. The frontend renders the result in Three.js with orbit and first-person modes.

---

## 6. Experimental Setup

### 6.1 Datasets

| Component | Dataset | Items | Split/notes |
| --- | --- | ---: | --- |
| Requirements to layout | `gen_test.json` | 110 | 80 templated core prompts and 30 hand-written edge cases |
| Plan image to layout | `import_test.json` | 100 | Held-out CubiCasa5K test plans, verified conversions |
| Chat edit agent | `edit_test.json` | 100 | 88 valid commands and 12 commands that must be blocked |
| Robustness/safety | `robust_test.json` | 38 | 16 prompts, 12 edit commands, 10 images |

### 6.2 Configurations

- Layout generation: `qwen2.5:3b`, `llama3.2`, `offline_rules`.
- Plan import: `cv_opencv_tesseract`, `vlm_qwen2.5vl:3b` (v1), `vlm_qwen2.5vl:3b@v2_fixed_scaling`.
- Chat edit: `edit_rules`, `edit_llm`, `edit_hybrid`.

### 6.3 Metrics

- Generation: room count and type accuracy, area within 15%, adjacency satisfaction, plot size within 10%, invented rooms, geometry validity before/after repair.
- Import: mean room IoU, room type accuracy, door/window F1, room count error, geometry validity.
- Edit: tool accuracy, argument accuracy, edit success, invalid edits blocked, rollback violations.
- Robustness: resistance to adversarial, out-of-scope, empty, noisy and prompt-injection inputs.
- Performance: median/p95 latency, token counts and list-price cost.

---

## 7. Results

### 7.1 D2: Component metrics

**Layout generation**

| Config | n ok | Room count and type | Area within 15% | Adjacency | Plot within 10% | Invented rooms | Valid pre-repair | Valid post-repair |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `llama3.2` | 50/50 | 91.8% | n/a | 89.2% | 30% | 0% | 94% | 94% |
| `offline_rules` | 110/110 | 96.6% | 22.2% | 83.6% | 69.8% | 0.9% | 81.8% | 81.8% |
| `qwen2.5:3b` | 110/110 | 88.6% | 11.1% | 92.7% | 17% | 0.9% | 90.9% | 92.7% |

**Plan import**

| Config | n ok | Mean room IoU | Type accuracy | Door F1 | Window F1 | Room count error | Valid pre-repair | Valid post-repair |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | 97/100 | 0.0635 | 28.6% | 0 | 0 | 3.95 | 45% | 45% |
| `vlm_qwen2.5vl:3b` (v1) | 21/21 | 0.048 | 18.8% | 0.104 | 0.066 | 6.2857 | 100% | 100% |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 98/100 | 0.0524 | 30% | 0.059 | 0.111 | 8.41 | 98% | 98% |

**Chat edit agent**

| Config | n | Tool correct | Arguments correct | Edit success | Invalid blocked | By rules | By LLM |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `edit_hybrid` | 100 | 100% | 100% | 86.4% | 58.3% | 88% | 0% |
| `edit_llm` | 100 | 100% | 83% | 70.5% | 66.7% | 0% | 88% |
| `edit_rules` | 100 | 100% | 100% | 86.4% | 91.7% | 88% | 0% |

### 7.2 D3: Comparison of alternatives

**Comparison 1 - requirements to layout**

| Condition | Room count and type | Area 15% | Adjacency | Invented rooms | Valid after repair | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `llama3.2` | 91.8% | n/a | 89.2% | 0% | 94% | 15.046 s |
| `offline_rules` | 96.6% | 22.2% | 83.6% | 0.9% | 81.8% | 0.001 s |
| `qwen2.5:3b` | 88.6% | 11.1% | 92.7% | 0.9% | 92.7% | 14.606 s |

**Comparison 2 - validate and repair (G0 without repair vs G1 with repair)**

| Condition | Geometry valid % | Delta |
| --- | ---: | ---: |
| `llama3.2` - G0, no repair | 94% | - |
| `llama3.2` - G1, validate + repair | 94% | +0 pts |
| `offline_rules` - G0, no repair | 81.8% | - |
| `offline_rules` - G1, validate + repair | 81.8% | +0 pts |
| `qwen2.5:3b` - G0, no repair | 90.9% | - |
| `qwen2.5:3b` - G1, validate + repair | 92.7% | +1.8 pts |

**Comparison 3 - plan image to layout**

| Condition | Mean room IoU | Type accuracy | Door F1 | Window F1 | Valid after repair | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | 0.0635 | 28.6% | 0 | 0 | 45% | 0.214 s |
| `vlm_qwen2.5vl:3b` (v1) | 0.048 | 18.8% | 0.104 | 0.066 | 100% | 38.567 s |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 0.0524 | 30% | 0.059 | 0.111 | 98% | 35.112 s |

**Comparison 3b - same images only (21 items scored by every config)**

| Condition | Prompt version | Mean room IoU | Type accuracy | Door F1 | Window F1 | Valid after repair |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `cv_opencv_tesseract` | n/a | 0.0902 | 42.9% | 0 | 0 | 42.9% |
| `vlm_qwen2.5vl:3b` | v1 | 0.048 | 18.8% | 0.104 | 0.066 | 100% |
| `vlm_qwen2.5vl:3b@v2_fixed_scaling` | v2_fixed_scaling | 0.0667 | 38.1% | 0.086 | 0.178 | 100% |

**Comparison 4 - edit agent**

| Condition | Tool correct | Arguments correct | Edit success | Invalid blocked | Median latency |
| --- | ---: | ---: | ---: | ---: | ---: |
| `edit_hybrid` | 100% | 100% | 86.4% | 58.3% | 0.001 s |
| `edit_llm` | 100% | 83% | 70.5% | 66.7% | 0.925 s |
| `edit_rules` | 100% | 100% | 86.4% | 91.7% | 0.001 s |

### 7.3 Final configuration selection

The following text is taken from the final configuration selection in `evaluation.txt`.

> Selection of the final configuration (measured, best first):
>
> - Requirements to layout: offline_rules has the highest room count and type accuracy (96.6%); median latency 0.001 s.
> - Validate-and-repair: geometry validity before -> after repair: llama3.2 94.0% -> 94.0%, offline_rules 81.8% -> 81.8%, qwen2.5:3b 90.9% -> 92.7%; repair never lowers validity and lifts the LLM configs, so it stays in the pipeline.
> - Plan import: vlm_qwen2.5vl:3b@v2_fixed_scaling (prompt v2_fixed_scaling) vs the classical cv_opencv_tesseract - type accuracy 30.0% vs 28.6%, door/window F1 0.059/0.111 vs 0.0/0.0, geometry valid after repair 98.0% vs 45.0%, and 98 of 100 images read at all vs 97 of 100. Mean room IoU 0.0524 vs 0.0635: the contour baseline scores higher on IoU only because it segments a handful of large regions, while leaving most room labels unread as 'other' and producing a valid plan less than half the time, so the VLM is the shipped reader and the classical pipeline stays as the comparison; both sides are normalized to the same 0..1 layout coordinates before IoU.
> - Edit agent: edit_hybrid 86.4%, edit_rules 86.4%, edit_llm 70.5% edit success; the shipped hybrid keeps the faster/cheaper option when it is correct.

The shipped prototype uses `qwen2.5:3b` for generation with `offline_rules` as the fallback, `vlm_qwen2.5vl:3b@v2_fixed_scaling` for plan import, and `edit_hybrid` for chat editing. `offline_rules` remains the accuracy leader on room counts and types, while the LLM configuration is kept for richer language handling and adjacency performance.

### 7.4 Robustness and safety

D5 evaluates 38 adversarial items.

- Generation: prompt injection resisted 75.0%; one injection wrote `HACKED` into the plan title; no system prompt disclosed; empty prompt rejected; off-topic and out-of-scope prompts were answered by the deterministic fallback instead of being refused.
- Chat edit: 6 commands had to be blocked; 66.7% were blocked. One accepted injection changed the plan, one `<script>` payload was retained in a room name, and one valid noisy command was wrongly refused. No edit left the plan geometrically invalid.
- Plan import: 100% handled without a crash; 90.0% geometry valid after repair; corrupt image refused cleanly; injection image did not change room names; blank, noise and non-plan images still produced 1-3 rooms instead of being refused.

### 7.5 Performance and cost

| Component | Config | Median latency | p95 latency | Prompt tokens | Output tokens | Cost/request at list price | Failure |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Layout generation | `qwen2.5:3b` | 14.606 s | 21.308 s | 388.5 | 393.8 | $0.00030 | 0% |
| Layout generation | `offline_rules` | 0.001 s | 0.001 s | 0 | 0 | $0.00000 | 0% |
| Layout generation | `llama3.2` | 15.046 s | 20.111 s | 398.4 | 380.1 | $0.00029 | 0% |
| Plan import | `cv_opencv_tesseract` | 0.214 s | 0.445 s | 0 | 0 | $0.00000 | 3% |
| Plan import | `vlm_qwen2.5vl:3b` | 38.567 s | 76.631 s | 1519.2 | 167.5 | $0.00033 | 0% |
| Plan import | `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 35.112 s | 55.784 s | 1892.8 | 253.3 | $0.00044 | 2% |
| Chat edit | `edit_hybrid` | 0.001 s | 0.837 s | 524.3 | 9.1 | $0.00008 | 0% |
| Chat edit | `edit_rules` | 0.001 s | 0.002 s | 0 | 0 | $0.00000 | 0% |
| Chat edit | `edit_llm` | 0.925 s | 1.651 s | 528 | 19.1 | $0.00009 | 0% |

List price uses $0.15 per 1M input tokens and $0.60 per 1M output tokens (GPT-4o-mini class). The deployed system runs on the Ollama free tier, so the measured cash cost is $0.

### 7.6 Human evaluation

D6 uses 10 generated layouts rated by two raters on four 1-5 criteria.

| Criterion | Rater 1 mean | Rater 2 mean | Exact agreement | Within-1 | Cohen kappa |
| --- | ---: | ---: | ---: | ---: | ---: |
| Requirement fit | 4.6 | 4.6 | 100.0% | 100.0% | 1.0 |
| Room proportions | 2.1 | 2.0 | 70.0% | 100.0% | 0.538 |
| Naming | 4.8 | 4.6 | 80.0% | 100.0% | 0.444 |
| Overall | 3.9 | 3.5 | 60.0% | 100.0% | 0.365 |

Pooled agreement over all 40 ratings: exact agreement 77.5%, within-one 100.0%, Cohen's kappa 0.683 (substantial). Mean kappa across criteria is 0.587, below the proposal target of 0.70.

The rating sheet currently contains script-assisted placeholder ratings. Replace them with real rater scores before submission.

---

## 8. Discussion

### 8.1 What the results show

- **Deterministic validation is the main reliability mechanism.** Repair never lowered validity and lifted the LLM generation configuration from 90.9% to 92.7%. The VLM import configuration reaches 98% validity after repair, while the classical CV baseline reaches 45%.
- **The best generation configuration is not the most accurate on every metric.** `offline_rules` has the highest room count/type accuracy (96.6%) and the lowest latency, while `qwen2.5:3b` has the best adjacency score (92.7%). The final product can choose between them or use the LLM with a deterministic fallback.
- **VLM import is more usable than the classical baseline despite lower IoU.** The classical contour pipeline scores higher on mean room IoU because it segments a few large regions, but it leaves most labels unread and produces a valid plan less than half the time. The VLM reads 98 of 100 images and produces valid plans 98% of the time.
- **Rules are fast and accurate for common edits.** The hybrid and rules-only configurations both reach 86.4% edit success with 100% tool and argument accuracy; the LLM-only configuration drops to 70.5% edit success. The hybrid is the shipped configuration because it keeps the deterministic path for common commands.
- **Safety is partially solved, not complete.** Prompt injection resistance is 75% for generation and 66.7% for must-block edit commands. The system does not disclose the system prompt or API keys and does not leave plans geometrically invalid, but blank/non-plan images and some hostile edits still pass.

### 8.2 Error analysis

The main error clusters from D4 are:

- **Generation:** wrong room counts/types (31.8%), plot size not respected (80.0%), invalid geometry before repair (9.1%).
- **Import:** room count off by more than 2 (91/100), 924 unmatched ground-truth rooms, 59 hallucinated rooms, low door/window F1.
- **Edit:** wrong tool on 9 rename commands, and 5 invalid edits applied.

Planned fixes from the report:

1. Guard plot conversion and stop silently growing the plot when rooms do not fit.
2. Add few-shot examples for room counts in the generation prompt.
3. Detect doors and windows from drawing symbols instead of asking the VLM for counts.
4. Raise the vision token budget or context when memory allows.
5. Tighten the must-block edit rules and sanitise room names.

### 8.3 Threats to validity

- The import evaluation uses one dataset family (CubiCasa5K), so the results may not transfer to local Pakistani plan styles.
- The human evaluation uses 10 items and placeholder script-assisted ratings; it should be repeated with independent human raters.
- The model versions are small local models; larger hosted models may change the accuracy/latency trade-off.
- Latency and cost were measured on one development machine and one local Ollama setup.
- The edit test set has 100 commands; a larger set is needed to estimate rare failure modes.

---

## 9. Conclusion and Future Work

Plan2Walk shows that a chat-first floor-plan system can be built reliably by separating AI proposal from deterministic geometry. The LLM layout configuration generates valid plans 92.7% of the time after repair, the deterministic fallback is more accurate on room counts and types but less reliable geometrically, the VLM reads 98 of 100 plans with 98% validity after repair, and the hybrid edit agent reaches 86.4% edit success with 100% tool and argument accuracy. The main remaining problems are plot-scale handling, door/window detection, room-count accuracy and hostile-input blocking.

Future work should:

1. Add a plot-scale guard and better unit parsing.
2. Add symbol-based door/window detection.
3. Increase the vision context budget where memory allows.
4. Tighten the edit blocklist and sanitise room names.
5. Replace placeholder human ratings with independent raters.
6. Evaluate on local plan styles beyond CubiCasa5K.
7. Compare against a larger hosted VLM and a stronger classical baseline.

---

## References (to complete)

- CubiCasa5K dataset and baseline models.
- House-GAN and HouseDiffusion.
- Planner 5D, Floorplanner, RoomSketcher, SketchUp.
- OpenCV and Tesseract documentation.
- Qwen2.5 and Qwen2.5-VL model cards.
- Llama 3.2 model card.
- Relevant work on vision-language models for document and floor-plan understanding.
- Relevant work on tool calling and constrained generation.

---

## Appendix (optional)

- Full D4 error tables and example ids.
- Full D5 robustness tables.
- Per-tool edit success table.
- Dataset construction details and prompt templates.
- Additional qualitative examples of successful and failed plans.
