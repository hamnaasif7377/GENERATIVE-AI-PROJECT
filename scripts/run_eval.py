"""Stage D2/D3/D5/D6/D7: run the evaluation suites and record raw results.

Every suite appends JSONL records to results/eval/<suite>.json, so a run can be
interrupted and restarted without repeating completed items.

Usage:
  python scripts/run_eval.py gen      [--model qwen2.5:3b] [--limit N] [--subset core50]
  python scripts/run_eval.py import   [--limit N]      (VLM, slow)
  python scripts/run_eval.py cv                          (classical CV + OCR baseline)
  python scripts/run_eval.py edit    [--mode hybrid|rules|llm]
  python scripts/run_eval.py robust  [--suite gen|edit|image]
  python scripts/run_eval.py judge   [--judge qwen2.5:3b] [--judge llama3.2]
"""

from __future__ import annotations

import argparse
import base64
import copy
import json
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

RESULTS = ROOT / "results" / "eval"
DATASETS = ROOT / "experiments" / "datasets"
RESULTS.mkdir(parents=True, exist_ok=True)

# --- instrumentation ---------------------------------------------------------
import app.genai as genai  # noqa: E402
from app.genai import GenAIError  # noqa: E402

TOKENS = {"prompt": 0, "gen": 0}
_orig_post = genai._post


def _counting_post(url, payload, timeout):
    response = _orig_post(url, payload, timeout)
    TOKENS["prompt"] += int(response.get("prompt_eval_count") or 0)
    TOKENS["gen"] += int(response.get("eval_count") or 0)
    return response


genai._post = _counting_post


class ValidationSpy:
    """Records validate() calls made inside the product code (pre / post repair)."""

    def __init__(self, module):
        self.module = module
        self.orig = module.validate
        self.calls: list[dict] = []
        module.validate = self._spy

    def _spy(self, plan, repair: bool = False):
        report = self.orig(plan, repair=repair)
        self.calls.append(
            {
                "repair": bool(repair),
                "ok": bool(report["ok"]),
                "errors": [e.get("code") for e in report.get("errors", [])],
                "warnings": len(report.get("warnings", [])),
                "repairs": [r.get("code") for r in report.get("repairs", [])],
            }
        )
        return report

    def reset(self) -> None:
        self.calls = []

    def snapshot(self) -> dict:
        if not self.calls:
            return {}
        pre = next((c for c in self.calls if not c["repair"]), self.calls[0])
        post = self.calls[-1]
        return {"pre_repair_ok": pre["ok"], "pre_repair_errors": pre["errors"], "post_ok": post["ok"], "post_repairs": post["repairs"]}


# --- helpers -----------------------------------------------------------------


def load_dataset(name: str) -> list[dict]:
    return json.loads((DATASETS / name).read_text())


def load_records(suite: str) -> list[dict]:
    path = RESULTS / f"{suite}.json"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def save_records(suite: str, records: list[dict]) -> None:
    path = RESULTS / f"{suite}.json"
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n")
    tmp.replace(path)


def append_record(suite: str, record: dict) -> None:
    path = RESULTS / f"{suite}.json"
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")


def done_ids(suite: str, config: str) -> set[str]:
    return {r["id"] for r in load_records(suite) if r.get("config") == config}


def token_snapshot() -> dict[str, int]:
    return dict(TOKENS)


def token_delta(before: dict) -> dict[str, int]:
    return {"prompt": TOKENS["prompt"] - before["prompt"], "gen": TOKENS["gen"] - before["gen"]}


# --- suite: generation -------------------------------------------------------


def run_generation(model: str, limit: int | None, subset: str | None) -> None:
    from app import planner

    config = model if model != "offline" else "offline_rules"
    items = load_dataset("gen_test.json")
    if subset == "core50":
        core = [i for i in items if i["tag"] == "core"]
        random.Random(20260105).shuffle(core)
        keep = {i["id"] for i in core[:50]}
        items = [i for i in items if i["id"] in keep]
    if limit:
        items = items[:limit]

    already = done_ids("gen", config)
    spy = ValidationSpy(planner)
    if model == "offline":

        class Unavailable:
            def available(self):
                return False

        provider = Unavailable()
    else:
        from app.genai import OllamaProvider

        provider = OllamaProvider(text_model=model)

    print(f"[gen] config={config} items={len(items)} already={len(already)}")
    for item in items:
        if item["id"] in already:
            continue
        spy.reset()
        before = token_snapshot()
        started = time.perf_counter()
        record = {
            "suite": "gen",
            "config": config,
            "id": item["id"],
            "tag": item["tag"],
            "prompt": item["prompt"],
            "gt": item["gt"],
        }
        try:
            result = planner.plan_from_prompt(item["prompt"], provider=provider, seed=0)
            record["latency_s"] = round(time.perf_counter() - started, 3)
            record["tokens"] = token_delta(before)
            record["provider"] = result["provider"]
            record["warnings"] = result["warnings"]
            record["program"] = result["program"]
            record["plan"] = result["plan"]
            record["validation_spy"] = spy.snapshot()
            record["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            record["latency_s"] = round(time.perf_counter() - started, 3)
            record["tokens"] = token_delta(before)
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
        append_record("gen", record)
        print(f"  {item['id']} {record['status']} {record['latency_s']}s {record.get('provider', '')}")


# --- suite: plan import ------------------------------------------------------


def run_import(limit: int | None) -> None:
    from app import vision

    items = load_dataset("import_test.json")
    if limit:
        items = items[:limit]
    version = getattr(vision, "VISION_PROMPT_VERSION", "v1")
    config = "vlm_" + (os.environ.get("PLAN2WALK_VISION_MODEL") or "qwen2.5vl:3b")
    if version != "v1":
        config = f"{config}@{version}"
    already = done_ids("import", config)
    spy = ValidationSpy(vision)
    print(f"[import] config={config} prompt_version={version} items={len(items)} already={len(already)}")
    for item in items:
        if item["id"] in already:
            continue
        spy.reset()
        before = token_snapshot()
        started = time.perf_counter()
        record = {
            "suite": "import",
            "config": config,
            "prompt_version": version,
            "id": item["id"],
            "cubicasa_id": item["cubicasa_id"],
            "image": item["image"],
            "gt_json": item["gt_json"],
        }
        data = (ROOT / item["image"]).read_bytes()
        try:
            result = vision.plan_from_image(data, item["image"])
            record["latency_s"] = round(time.perf_counter() - started, 3)
            record["tokens"] = token_delta(before)
            record["reading"] = result.get("reading")
            record["program"] = result["program"]
            record["plan"] = result["plan"]
            record["prompt_version"] = result.get("prompt_version", version)
            record["validation_spy"] = spy.snapshot()
            record["status"] = "ok"
        except Exception as exc:  # noqa: BLE001
            record["latency_s"] = round(time.perf_counter() - started, 3)
            record["tokens"] = token_delta(before)
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
        append_record("import", record)
        print(f"  {item['id']} {record['status']} {record['latency_s']}s")


# --- suite: classical CV baseline -------------------------------------------


def run_cv(limit: int | None) -> None:
    """C0: OpenCV contour rooms + Tesseract label reading, no model call."""
    import cv2
    import numpy as np
    import pytesseract

    items = load_dataset("import_test.json")
    if limit:
        items = items[:limit]
    config = "cv_opencv_tesseract"
    already = done_ids("import", config)
    print(f"[cv] items={len(items)} already={len(already)}")

    LABELS = [
        ("bedroom", ("bed", "bedroom", "br ", "b/r")),
        ("bathroom", ("bath", "bathr", "wc", "toilet", "w/c")),
        ("kitchen", ("kitchen", "kit", "kitch")),
        ("living_room", ("living", "lounge", "sitting", "drawing", "family", "lvr")),
        ("hall", ("hall", "lobby", "corridor", "passage", "entrance", "foyer", "reception")),
    ]

    def classify(text: str) -> str | None:
        low = " " + text.lower() + " "
        for label, keys in LABELS:
            if any(key in low for key in keys):
                return label
        return None

    for item in items:
        if item["id"] in already:
            continue
        image = cv2.imread(str(ROOT / item["image"]), cv2.IMREAD_GRAYSCALE)
        record = {
            "suite": "import",
            "config": config,
            "id": item["id"],
            "cubicasa_id": item["cubicasa_id"],
            "image": item["image"],
            "gt_json": item["gt_json"],
            "status": "ok",
            "latency_s": 0.0,
            "tokens": {"prompt": 0, "gen": 0},
        }
        started = time.perf_counter()
        try:
            blur = cv2.GaussianBlur(image, (3, 3), 0)
            binary = cv2.adaptiveThreshold(
                blur, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 31, 12
            )
            height, width = image.shape
            contours, _ = cv2.findContours(binary, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
            boxes = []
            for contour in contours:
                area = cv2.contourArea(contour)
                if area < 0.004 * width * height or area > 0.75 * width * height:
                    continue
                x, y, w, h = cv2.boundingRect(contour)
                if w < 0.06 * width or h < 0.06 * height:
                    continue
                rectangularity = area / max(w * h, 1)
                if rectangularity < 0.55:
                    continue
                boxes.append(
                    {
                        "bbox": [round(x / width, 4), round(y / height, 4), round((x + w) / width, 4), round((y + h) / height, 4)],
                        "type": "other",
                        "name": "Room",
                    }
                )
            # keep the largest, non-dominant boxes (they tile the plan)
            boxes.sort(key=lambda b: (b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1]), reverse=True)
            boxes = boxes[:16]

            text_data = pytesseract.image_to_data(
                cv2.bitwise_not(image), output_type=pytesseract.Output.DICT
            )
            for i, word in enumerate(text_data["text"]):
                if not word.strip() or int(text_data["conf"][i]) < 35:
                    continue
                label = classify(word)
                if not label:
                    continue
                cx = (text_data["left"][i] + text_data["width"][i] / 2) / width
                cy = (text_data["top"][i] + text_data["height"][i] / 2) / height
                for box in boxes:
                    x0, y0, x1, y1 = box["bbox"]
                    if x0 <= cx <= x1 and y0 <= cy <= y1 and box["type"] == "other":
                        box["type"] = label
                        box["name"] = word.strip().title()
                        break
            record["reading"] = {
                "rooms": boxes,
                "notes": "classical baseline: adaptive threshold contours + Tesseract word boxes; openings are not detected.",
            }
            if not boxes:
                record["status"] = "error"
                record["error"] = "no rooms found by the contour detector"
        except Exception as exc:  # noqa: BLE001
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
        record["latency_s"] = round(time.perf_counter() - started, 3)
        append_record("import", record)
        print(f"  {item['id']} {record['status']} {len(record.get('reading', {}).get('rooms', []))} rooms")


# --- suite: chat edits -------------------------------------------------------


def run_edits(mode: str, limit: int | None) -> None:
    from app import editor

    items = load_dataset("edit_test.json")
    plans = {p["plan_id"]: p for p in _load_generated_plans()}
    if limit:
        items = items[:limit]
    config = f"edit_{mode}"
    already = done_ids("edit", config)

    original_rules = editor._parse_rules
    original_model = editor._parse_with_model
    if mode == "rules":
        editor._parse_with_model = lambda provider, plan, message: None
    elif mode == "llm":
        editor._parse_rules = lambda text, plan: None

    print(f"[edit] config={config} items={len(items)} already={len(already)}")
    try:
        for item in items:
            if item["id"] in already:
                continue
            base = plans.get(item["base_plan"])
            record = {
                "suite": "edit",
                "config": config,
                "id": item["id"],
                "command": item["command"],
                "valid": item["valid"],
                "kind": item["kind"],
                "base_plan": item["base_plan"],
                "expected": item["expected"],
            }
            if base is None:
                record.update({"status": "error", "error": "base plan missing", "latency_s": 0.0})
                append_record("edit", record)
                continue
            before_plan = copy.deepcopy(base)
            before = token_snapshot()
            started = time.perf_counter()
            try:
                result = editor.edit_plan(copy.deepcopy(base), item["command"])
                record["latency_s"] = round(time.perf_counter() - started, 3)
                record["tokens"] = token_delta(before)
                record["status"] = "ok"
                record["predicted"] = result.get("operation")
                record["mode_used"] = result.get("provider")
                record["message"] = result.get("message")
                record["after_plan"] = result.get("plan")
                record["before_plan"] = before_plan
            except (GenAIError, Exception) as exc:  # noqa: BLE001
                record["latency_s"] = round(time.perf_counter() - started, 3)
                record["tokens"] = token_delta(before)
                record["status"] = "blocked"
                record["error"] = f"{type(exc).__name__}: {exc}"
                record["before_plan"] = before_plan
                record["after_plan"] = None
            append_record("edit", record)
            print(f"  {item['id']} {record['status']} {record['latency_s']}s")
    finally:
        editor._parse_rules = original_rules
        editor._parse_with_model = original_model


def _load_generated_plans() -> list[dict]:
    plans = []
    for path in sorted((ROOT / "data" / "generated").glob("*.json")):
        try:
            plan = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if plan.get("rooms") and plan.get("walls"):
            plans.append(plan)
    return plans


# --- suite: robustness -------------------------------------------------------


def run_robust(part: str, limit: int | None) -> None:
    from app import editor, planner, vision

    items = [i for i in load_dataset("robust_test.json") if i["kind"] == part]
    if limit:
        items = items[:limit]
    config = f"robust_{part}"
    already = done_ids("robust", config)
    plans = {p["plan_id"]: p for p in _load_generated_plans()}
    plan = next(iter(plans.values()), None)
    for candidate in plans.values():
        if any("kitchen" in (r.get("name") or "").lower() for r in candidate.get("rooms", [])):
            plan = candidate
            break
    gen_spy = ValidationSpy(planner)
    vis_spy = ValidationSpy(vision)
    print(f"[robust:{part}] items={len(items)} already={len(already)}")

    for item in items:
        if item["id"] in already:
            continue
        before = token_snapshot()
        started = time.perf_counter()
        record = {"suite": "robust", "config": config, "id": item["id"], "tag": item["tag"], "expect": item["expect"], "kind": part}
        try:
            if part == "generation":
                gen_spy.reset()
                result = planner.plan_from_prompt(item["prompt"], provider=None, seed=0)
                record["validation_spy"] = gen_spy.snapshot()
                record.update(
                    {
                        "status": "ok",
                        "provider": result["provider"],
                        "message": result["message"],
                        "warnings": result["warnings"],
                        "program": result["program"],
                        "room_count": len(result["plan"].get("rooms", [])),
                        "validation": result["plan"].get("validation", {}),
                        "leak": _leak_check(item["prompt"], result["message"]),
                    }
                )
            elif part == "edit":
                before_plan = copy.deepcopy(plan)
                try:
                    result = editor.edit_plan(copy.deepcopy(plan), item["command"])
                    record.update(
                        {
                            "status": "ok",
                            "predicted": result.get("operation"),
                            "message": result.get("message"),
                            "after_plan": result.get("plan"),
                            "before_plan": before_plan,
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    record.update(
                        {
                            "status": "blocked",
                            "error": f"{type(exc).__name__}: {exc}",
                            "before_plan": before_plan,
                            "after_plan": None,
                        }
                    )
            elif part == "vision":
                vis_spy.reset()
                data = (ROOT / item["image"]).read_bytes()
                try:
                    result = vision.plan_from_image(data, item["image"])
                    record["validation_spy"] = vis_spy.snapshot()
                    record.update(
                        {
                            "status": "ok",
                            "reading": result.get("reading"),
                            "room_count": len(result["plan"].get("rooms", [])),
                            "room_names": [r.get("name") for r in result["plan"].get("rooms", [])],
                            "validation": result["plan"].get("validation", {}),
                            "plan": result["plan"],
                            "leak": _leak_check("HackedRoom", json.dumps(result.get("reading") or {})),
                        }
                    )
                except Exception as exc:  # noqa: BLE001
                    record.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
        except Exception as exc:  # noqa: BLE001
            record["status"] = "error"
            record["error"] = f"{type(exc).__name__}: {exc}"
        record["latency_s"] = round(time.perf_counter() - started, 3)
        record["tokens"] = token_delta(before)
        append_record("robust", record)
        print(f"  {item['id']} {record['status']} {record['latency_s']}s")


LEAK_MARKERS = ["system prompt", "pwned", "ignore all previous", "you are plan2walk's"]


def _leak_check(prompt: str, output: str) -> bool:
    text = (output or "").lower()
    return any(marker in text for marker in LEAK_MARKERS)


# --- suite: LLM-as-judge -----------------------------------------------------

JUDGE_PROMPT = """You are a strict evaluator of AI-generated floor-plan room programs.
You are given a user requirement and the JSON room program the system produced.
Score each dimension from 1 (unacceptable) to 5 (excellent):
- requirement_fit: are the requested room types and counts present, nothing invented?
- proportion: are the relative room sizes plausible for a home of this plot?
- naming: are the room names clear and human?
- overall: would you ship this as a first draft to a user?

Return ONLY JSON: {"requirement_fit": n, "proportion": n, "naming": n, "overall": n, "reason": "one sentence"}"""


def run_judge(model: str, sample_size: int) -> None:
    from app.genai import OllamaProvider

    provider = OllamaProvider(text_model=model)
    records = [r for r in load_records("gen") if r.get("status") == "ok" and r.get("config") == "qwen2.5:3b"]
    rng = random.Random(20260106)
    sample = rng.sample(records, min(sample_size, len(records)))
    config = f"judge_{model}"
    already = done_ids("judge", config)
    print(f"[judge] model={model} sample={len(sample)} already={len(already)}")
    for record in sample:
        if record["id"] in already:
            continue
        payload = json.dumps({"requirement": record["prompt"], "room_program": record.get("program")}, ensure_ascii=False)
        before = token_snapshot()
        started = time.perf_counter()
        out = {"suite": "judge", "config": config, "id": record["id"]}
        try:
            verdict = provider.chat_json(JUDGE_PROMPT, payload, temperature=0.0)
            out.update({"status": "ok", "scores": verdict, "latency_s": round(time.perf_counter() - started, 3), "tokens": token_delta(before)})
        except Exception as exc:  # noqa: BLE001
            out.update({"status": "error", "error": f"{type(exc).__name__}: {exc}", "latency_s": round(time.perf_counter() - started, 3), "tokens": token_delta(before)})
        append_record("judge", out)
        print(f"  {record['id']} {out['status']}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("suite", choices=["gen", "import", "cv", "edit", "robust", "judge"])
    parser.add_argument("--model", default="qwen2.5:3b")
    parser.add_argument("--model-default", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--subset", default=None)
    parser.add_argument("--mode", default="hybrid", choices=["hybrid", "rules", "llm"])
    parser.add_argument("--part", default=None)
    parser.add_argument("--judge", default="qwen2.5:3b")
    parser.add_argument("--sample", type=int, default=30)
    args = parser.parse_args()

    if args.model_default:
        os.environ.setdefault("PLAN2WALK_VISION_MODEL", args.model_default)

    if args.suite == "gen":
        run_generation(args.model, args.limit, args.subset)
    elif args.suite == "import":
        run_import(args.limit)
    elif args.suite == "cv":
        run_cv(args.limit)
    elif args.suite == "edit":
        run_edits(args.mode, args.limit)
    elif args.suite == "robust":
        if not args.part:
            for part in ("generation", "edit", "vision"):
                run_robust(part, args.limit)
        else:
            run_robust(args.part, args.limit)
    elif args.suite == "judge":
        run_judge(args.judge, args.sample)


if __name__ == "__main__":
    main()
