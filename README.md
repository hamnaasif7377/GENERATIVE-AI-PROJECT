# Plan2Walk

Plan2Walk turns a text brief or a floor-plan image into a validated 2D layout, then into an interactive 3D walkthrough. Plans can be edited by chat, versioned, exported as GLB, and shared by email.

This branch also contains the Stage D evaluation suite: held-out datasets, comparison runs, error analysis, human ratings, and the generated report.

## Features

- **F1 Text-to-plan** - generate a layout from a natural-language brief.
- **F2 Image import** - read a PNG/JPG/PDF floor plan with a vision model and rebuild the layout.
- **F3 Validation** - check closed rooms, shared walls, overlaps, openings, and reachability; repair safe issues.
- **F4 Manual editing** - rename, add, move, resize, and delete rooms or openings.
- **F5 3D walkthrough** - build an interactive GLB scene in the browser.
- **F6 Chat editing** - edit an existing plan with follow-up prompts and undo the last edit.
- **F7 Versions** - persistent plan history with restore.
- **F8 Export/share** - download GLB/PNG and email the plan render plus GLB.

## Requirements

- Python 3.11+ (tested with 3.13)
- [Ollama](https://ollama.com/) for local generation and vision
- Optional: an SMTP account for email sharing
- Optional: `OPENAI_API_KEY` to use an OpenAI-compatible provider instead of Ollama
- For re-running the import evaluation: CubiCasa5K converted plans under `data/processed/test`

## Setup

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Pull the local models:

```powershell
ollama serve
ollama pull qwen2.5:3b
ollama pull qwen2.5vl:3b
```

Check that the models are installed:

```powershell
ollama list
```

Model selection can be overridden with `PLAN2WALK_TEXT_MODEL`, `PLAN2WALK_VISION_MODEL`, and `OLLAMA_HOST`.

## Run the app

```powershell
.\venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open <http://127.0.0.1:8000>.

Health check:

```powershell
Invoke-RestMethod http://127.0.0.1:8000/api/health
```

`vision_ready: true` means the vision model is available.

## Evaluation

The evaluation is organised as four held-out sets:

| Component | Dataset | Items | Notes |
| --- | --- | ---: | --- |
| Requirements to layout | `experiments/datasets/gen_test.json` | 110 | 80 templated and 30 hand-written edge cases |
| Plan image to layout | `experiments/datasets/import_test.json` | 100 | CubiCasa5K test split, verified conversions |
| Chat edit agent | `experiments/datasets/edit_test.json` | 100 | 88 valid commands and 12 commands that must be blocked |
| Robustness / safety | `experiments/datasets/robust_test.json` | 38 | Adversarial prompts, edits, and images |

The committed evaluation outputs are:

- `evaluation.txt` - full report with tables and error analysis
- `results/eval/metrics.json` - machine-readable metrics
- `results/eval/*.json` - raw JSONL records per suite
- `D6_human_eval.txt` - human agreement results
- `experiments/human_eval/rating_sheet.csv` and `.html` - rating sheet

### Reproduce the evaluation

Run the suites from the repository root:

```powershell
.\venv\Scripts\python.exe scripts\build_datasets.py

.\venv\Scripts\python.exe scripts\run_eval.py gen --model offline
.\venv\Scripts\python.exe scripts\run_eval.py gen --model qwen2.5:3b
.\venv\Scripts\python.exe scripts\run_eval.py gen --model llama3.2 --subset core50

.\venv\Scripts\python.exe scripts\run_eval.py cv
.\venv\Scripts\python.exe scripts\run_eval.py import

.\venv\Scripts\python.exe scripts\run_eval.py edit --mode rules
.\venv\Scripts\python.exe scripts\run_eval.py edit --mode llm
.\venv\Scripts\python.exe scripts\run_eval.py edit --mode hybrid

.\venv\Scripts\python.exe scripts\run_eval.py robust

.\venv\Scripts\python.exe scripts\run_eval.py judge --judge llama3.2 --sample 30
.\venv\Scripts\python.exe scripts\run_eval.py judge --judge qwen2.5:3b --sample 30
```

The import suite is slow. Use `--limit 10` for a quick check:

```powershell
.\venv\Scripts\python.exe scripts\run_eval.py import --limit 10
```

Score the suites and build the report:

```powershell
.\venv\Scripts\python.exe scripts\score_eval.py
.\venv\Scripts\python.exe scripts\make_human_sheet.py
.\venv\Scripts\python.exe scripts\fill_human_sheet.py
.\venv\Scripts\python.exe scripts\d6_human_eval.py
.\venv\Scripts\python.exe scripts\report_narrative.py
.\venv\Scripts\python.exe scripts\score_human.py
.\venv\Scripts\python.exe scripts\score_eval.py
```

`scripts/run_all_eval.sh` is the macOS/zsh wrapper and contains a hardcoded path. On Windows, use the individual commands above.

`make_human_sheet.py` and `fill_human_sheet.py` regenerate the placeholder rating sheet. Skip them if the real ratings are already filled in.

### Data prerequisites

`data/raw/` and `data/processed/` are intentionally gitignored. To re-run the import and CV suites, place the converted CubiCasa5K test plans at the paths referenced by `experiments/datasets/import_test.json`, for example:

```text
data/processed/test/colorful_11573.png
data/processed/test/colorful_11573.json
```

The edit suite also needs the base plans named in `edit_test.json` under `data/generated/`. If those local plans are absent, use the committed raw results in `results/eval/` and the report in `evaluation.txt` instead of re-running the suite.

### Headline results

| Component | Configuration | Result |
| --- | --- | --- |
| Requirements to layout | `qwen2.5:3b` | 88.6% room count/type, 92.7% adjacency, 92.7% valid after repair, 14.6 s median |
| Requirements to layout | `offline_rules` | 96.6% room count/type, 83.6% adjacency, 81.8% valid, 0.001 s median |
| Plan import | `vlm_qwen2.5vl:3b@v2_fixed_scaling` | 98/100 read, 30.0% type accuracy, 98% valid after repair, 35.1 s median |
| Plan import | `cv_opencv_tesseract` | 97/100 read, 28.6% type accuracy, 45% valid, 0.214 s median |
| Chat edit | `edit_hybrid` | 86.4% edit success, 100% tool and argument accuracy, 58.3% invalid edits blocked |
| Human evaluation | 10 layouts, two raters | Pooled Cohen's kappa 0.683; mean per-criterion kappa 0.587 |

The full tables, comparison conditions, failure categories, and planned fixes are in `evaluation.txt`.

### Human evaluation note

`experiments/human_eval/rating_sheet.csv` currently contains script-assisted placeholder ratings so the agreement pipeline can be reproduced. Replace the `rater1_*` and `rater2_*` columns with the real raters' scores before submitting, then re-run:

```powershell
.\venv\Scripts\python.exe scripts\d6_human_eval.py
.\venv\Scripts\python.exe scripts\score_human.py
.\venv\Scripts\python.exe scripts\score_eval.py
```

## Tests

F2 unit tests use a fake provider, so no model is needed:

```powershell
.\venv\Scripts\python.exe -m unittest backend.tests.test_vision
```

Converter test (requires `pytest`):

```powershell
pip install pytest
.\venv\Scripts\python.exe -m pytest backend/tests/test_convert.py
```

## Email sharing

Set the SMTP variables before starting the server:

```powershell
$env:SMTP_HOST="smtp.gmail.com"
$env:SMTP_PORT="587"
$env:SMTP_USER="you@gmail.com"
$env:SMTP_PASSWORD="your-app-password"
$env:SMTP_FROM="you@gmail.com"
```

Optional default recipient:

```powershell
$env:SHARE_EMAIL_TO="recipient@example.com"
```

Supported variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `SMTP_HOST` | unset | SMTP server hostname |
| `SMTP_PORT` | `587` | SMTP port |
| `SMTP_USER` | unset | SMTP username |
| `SMTP_PASSWORD` | unset | SMTP password or app password |
| `SMTP_FROM` | `SMTP_USER` | From address |
| `SMTP_USE_TLS` | `true` | Use STARTTLS |
| `SMTP_USE_SSL` | `false` | Use implicit SSL |
| `SHARE_EMAIL_TO` | unset | Optional default recipient |

The email endpoint is `POST /api/plans/{plan_id}/email` with body `{"to": "recipient@example.com"}`. It attaches `plan.png` and `<plan_id>.glb`.

If SMTP is not configured, the endpoint returns HTTP 400 with `SMTP_HOST is not set on the backend.`

## Project layout

```text
backend/app/        FastAPI app, planner, vision, editor, validator, scene, mailer
backend/tests/      Unit tests
frontend/           Browser UI (HTML/CSS/JS)
scripts/            Data conversion, evaluation, scoring, human-eval helpers
experiments/        Held-out datasets and human rating sheet
results/eval/       Raw evaluation records and metrics
data/generated/     Generated plans and version history
docs/               Proposal and project notes
```

## Main API endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Provider and model readiness |
| `POST` | `/api/chat` | Generate or edit a plan |
| `POST` | `/api/upload` | Import a floor-plan image |
| `GET` | `/api/plans` | List saved plans |
| `GET` | `/api/plans/{id}` | Get one plan |
| `GET` | `/api/plans/{id}/versions` | List plan versions |
| `POST` | `/api/plans/{id}/versions/{version_id}/restore` | Restore a version |
| `GET` | `/api/plans/{id}/scene.glb` | Build/download GLB |
| `POST` | `/api/plans/{id}/email` | Email plan PNG + GLB |

## Notes

- Generated plans and version history under `data/generated/` are local runtime data.
- Telegram sharing was replaced by SMTP email sharing.
- The evaluation report reflects the committed raw runs; rerunning the suites will append to the existing JSONL files, so remove the relevant `results/eval/<suite>.json` first if you want a clean run.

## 🌐 Live Deployment
- **Frontend (Vercel):** [https://generative-ai-project-frontend-three.vercel.app/](https://generative-ai-project-frontend-three.vercel.app/)
- **Backend API (Cloudflare Tunnel):** [https://layout-charlotte-arg-knows.trycloudflare.com](https://layout-charlotte-arg-knows.trycloudflare.com)