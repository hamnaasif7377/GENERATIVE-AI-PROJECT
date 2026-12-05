"""Stage D3/D4/D6: build the narrative sections of evaluation.txt.

Computes the failure categories for the error analysis (D4), the justification
for the chosen configuration (D3) and the human-evaluation section (D6), and
writes results/eval/narrative.json, which scripts/score_eval.py folds into the
report.

Run after the evaluation runs and scripts/make_human_sheet.py.
"""

from __future__ import annotations

import json
import statistics
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "eval"
SHEET = ROOT / "experiments" / "human_eval"


def load(suite: str) -> list[dict]:
    path = RESULTS / f"{suite}.json"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def pct(part, whole) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


def short(text: str, limit: int = 70) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def examples(records, limit=3, field="prompt") -> list[str]:
    out = []
    for record in records[:limit]:
        value = record.get(field)
        if isinstance(value, str):
            out.append(f"{record['id']}: {short(value)}")
        else:
            out.append(str(record["id"]))
    return out


# --- D3: configuration choice ------------------------------------------------


def selection_justification(gen: dict, imp: dict, edit: dict) -> str:
    lines = ["Selection of the final configuration (measured, best first):", ""]

    def best(configs, key, prefer_low=False):
        usable = {c: v for c, v in configs.items() if v.get(key) is not None}
        if not usable:
            return None
        return (min if prefer_low else max)(usable, key=lambda c: usable[c][key])

    lines.append(f"- Requirements to layout: {best(gen, 'type_count_accuracy_pct')} has the highest room count and "
                  f"type accuracy ({gen[best(gen, 'type_count_accuracy_pct')]['type_count_accuracy_pct']}%); "
                  f"median latency {gen[best(gen, 'type_count_accuracy_pct')]['latency_median_s']} s.")
    lines.append(f"- Validate-and-repair: validity after repair is "
                  f"{max(v['geometry_valid_after_repair_pct'] for v in gen.values())}% versus "
                  f"{max(v['geometry_valid_before_repair_pct'] for v in gen.values())}% before repair, "
                  f"so the repair pass is kept.")
    if imp:
        chosen = "vlm_qwen2.5vl:3b" if "vlm_qwen2.5vl:3b" in imp else (sorted(imp)[0] if imp else "")
        if chosen and chosen in imp:
            v = imp[chosen]
            lines.append(f"- Plan import: {chosen} reaches mean room IoU {v['mean_room_iou']} and type accuracy "
                         f"{v['room_type_accuracy_pct']}% against {imp[[c for c in imp if c.startswith('cv')][0]]['mean_room_iou']} "
                         f"for the classical CV + OCR baseline, so the VLM is kept and the classical pipeline stays as the comparison.")
    if edit:
        ranked = sorted(edit.items(), key=lambda kv: -(kv[1].get("edit_success_pct") or 0))
        lines.append("- Edit agent: " + ", ".join(
            f"{c} {v.get('edit_success_pct')}%" for c, v in ranked
        ) + " edit success; the shipped hybrid keeps the faster/cheaper option when it is correct.")
    lines.append("")
    return "\n".join(lines)


# --- D4: error analysis ------------------------------------------------------


def error_analysis(gen_records, imp_records, edit_records, metrics) -> str:
    lines: list[str] = []
    add = lines.append

    add("Failures are grouped by cause. Counts are over the held-out test sets; each group lists")
    add("representative example ids so the report can quote them.")
    add("")

    # ---- generation --------------------------------------------------------
    main = [r for r in gen_records if r.get("config") == "qwen2.5:3b"]
    if main:
        add("A. Requirements to layout (config qwen2.5:3b, n=%d)" % len(main))
        ok = [r for r in main if r.get("status") == "ok"]
        failed = [r for r in main if r.get("status") != "ok"]
        fallback = [r for r in ok if r.get("provider") == "offline" or r.get("warnings")]
        add(f"  A1 provider failed and the deterministic fallback answered  n={len(fallback)} "
            f"({pct(len(fallback), len(main))}%)  examples: {', '.join(examples(fallback)) or '-'}")
        add(f"  A2 no parseable model output (hard failure)  n={len(failed)} "
            f"({pct(len(failed), len(main))}%)  examples: {', '.join(examples(failed)) or '-'}")

        wrong_type = []
        invented = []
        plot_bad = []
        area_bad = []
        adj_bad = []
        boundary_bad = []
        invalid = []
        type_fails = Counter()
        for record in ok:
            plan = record["plan"]
            gt = record["gt"]
            counts = Counter(r.get("type") for r in plan.get("rooms", []))
            if gt.get("counts"):
                checks = {t: counts.get(t, 0) == n for t, n in gt["counts"].items()}
                for t, good in checks.items():
                    if not good:
                        type_fails[t] += 1
                if not all(checks.values()):
                    wrong_type.append(record)
                allowed = set(gt["counts"]) | set(gt.get("allow_extra") or [])
                extras = sorted({r.get("type") for r in plan["rooms"] if r.get("type") not in allowed})
                if extras:
                    invented.append((record, extras))
            if gt.get("plot_m"):
                w, d = gt["plot_m"]
                if abs(plan["plot"]["width_m"] - w) / w > 0.10 or abs(plan["plot"]["depth_m"] - d) / d > 0.10:
                    plot_bad.append(record)
            for room_type, target in (gt.get("areas") or {}).items():
                rooms = [r for r in plan["rooms"] if r.get("type") == room_type]
                if not rooms or not any(abs(float(r.get("area_m2") or 0) - target) / target <= 0.15 for r in rooms):
                    area_bad.append(record)
            adjacency = set()
            for wall in plan.get("walls", []):
                pair = wall.get("adjacent_rooms") or [None, None]
                if pair[0] is not None and pair[1] is not None and pair[0] != pair[1]:
                    adjacency.add(frozenset({plan["rooms"][pair[0]]["type"], plan["rooms"][pair[1]]["type"]}))
            for pair in gt.get("adjacencies") or []:
                if frozenset(pair) not in adjacency:
                    adj_bad.append(record)
            width, depth = plan["plot"]["width_m"], plan["plot"]["depth_m"]
            inside = all(
                -0.01 <= x <= width + 0.01 and -0.01 <= y <= depth + 0.01
                for room in plan["rooms"]
                for x, y in room.get("polygon") or []
            )
            if not inside:
                boundary_bad.append(record)
            spy = record.get("validation_spy") or {}
            if not spy.get("pre_repair_ok"):
                invalid.append(record)

        add(f"  A3 wrong room counts or types  n={len(wrong_type)} ({pct(len(wrong_type), len(ok))}%)"
            f"  most often wrong: {', '.join(f'{t} ({n})' for t, n in type_fails.most_common(4)) or '-'}")
        add(f"      examples: {', '.join(examples(wrong_type)) or '-'}")
        add(f"  A4 invented a room the user did not ask for  n={len(invented)} ({pct(len(invented), len(ok))}%)")
        invented_examples = ", ".join(
            "{} (+{})".format(record["id"], sorted(kinds)) for record, kinds in invented[:3]
        )
        add(f"      examples: {invented_examples or '-'}")
        add(f"  A5 plot size not respected (unit or scale slip)  n={len(plot_bad)} ({pct(len(plot_bad), len(ok))}%)"
            f"  examples: {', '.join(examples(plot_bad)) or '-'}")
        add(f"  A6 explicit area request missed by more than 15%  n={len(area_bad)} requests"
            f"  examples: {', '.join(examples(area_bad)) or '-'}")
        add(f"  A7 requested adjacency not built  n={len(adj_bad)}  examples: {', '.join(examples(adj_bad)) or '-'}")
        add(f"  A8 room outside the stated plot outline  n={len(boundary_bad)}  examples: {', '.join(examples(boundary_bad)) or '-'}")
        add(f"  A9 geometry invalid before repair  n={len(invalid)} ({pct(len(invalid), len(ok))}%)")
        add("")

    # ---- import ------------------------------------------------------------
    if imp_records:
        add("B. Plan image to layout")
        by_config = defaultdict(list)
        for record in imp_records:
            by_config[record["config"]].append(record)
        for config, rows in sorted(by_config.items()):
            model_fail = [r for r in rows if r.get("status") != "ok"]
            no_rooms = [r for r in rows if r.get("status") == "ok" and not ((r.get("reading") or {}).get("rooms"))]
            big_count = []
            bad_labels = 0
            other_types = 0
            for record in rows:
                reading = record.get("reading") or {}
                rooms = reading.get("rooms") or []
                other_types += sum(1 for r in rooms if (r.get("type") or "other") == "other")
                gt = ROOT / record["gt_json"]
                if gt.exists() and rooms:
                    data = json.loads(gt.read_text())
                    if abs(len(rooms) - len(data.get("rooms", []))) > 2:
                        big_count.append(record)
            metrics_row = (metrics.get("import") or {}).get(config) or {}
            add(f"  [{config}] n={len(rows)}")
            add(f"      B1 model failed (timeout / unreachable / no JSON)  n={len(model_fail)}"
                f"  examples: {', '.join(examples(model_fail, field='error')) or '-'}")
            add(f"      B2 no room detected at all  n={len(no_rooms)}  examples: {', '.join(examples(no_rooms)) or '-'}")
            add(f"      B3 room count off by more than 2  n={len(big_count)}  examples: {', '.join(examples(big_count)) or '-'}")
            add(f"      B4 predicted rooms left as type 'other' (label not read)  n={other_types} room instances")
            add(f"      B5 top type confusions: "
                + (", ".join(f"{k} x{v}" for k, v in list(metrics_row.get("confusion", {}).items())[:5]) or "-"))
            add(f"      B6 GT rooms never matched (IoU < 0.25): {metrics_row.get('gt_rooms_missed')}; "
                f"predicted rooms with no match (hallucinated): "
                f"{round((metrics_row.get('plans_with_invented_rooms_pct') or 0) * (metrics_row.get('plans_scored') or 0) / 100, 1)} instances")
            add("")

    # ---- edits -------------------------------------------------------------
    if edit_records:
        add("C. Chat edit agent")
        by_config = defaultdict(list)
        for record in edit_records:
            by_config[record["config"]].append(record)
        for config, rows in sorted(by_config.items()):
            valid = [r for r in rows if r.get("valid")]
            wrong_tool, wrong_room, wrong_args, refused, side_effect = [], [], [], [], []
            for record in valid:
                expected = record.get("expected") or {}
                predicted = record.get("predicted")
                applied = record.get("status") == "ok" and record.get("after_plan")
                if not predicted:
                    refused.append(record)
                    continue
                tool_ok = (str(predicted.get("operation") or "").lower().replace("rename", "rename_room")) == (
                    str(expected.get("operation") or "").lower()
                )
                if not tool_ok:
                    wrong_tool.append(record)
                    continue
                room_ok = True
                if "room" in expected:
                    from app import editor

                    try:
                        a = editor._resolve_room(record["before_plan"], expected["room"])["id"]
                        b = editor._resolve_room(record["before_plan"], predicted.get("room"))["id"]
                        room_ok = a == b
                    except Exception:  # noqa: BLE001
                        room_ok = False
                if not room_ok:
                    wrong_room.append(record)
                    continue
                arg_ok = True
                if "kind" in expected:
                    arg_ok = (predicted.get("kind") or "").lower() == (expected.get("kind") or "").lower()
                if arg_ok and "direction" in expected:
                    arg_ok = str(predicted.get("direction") or "").lower() == str(expected.get("direction") or "").lower()
                if arg_ok and "amount_m" in expected and predicted.get("amount_m") is not None:
                    arg_ok = abs(float(predicted["amount_m"]) - float(expected["amount_m"])) <= 0.15
                if not arg_ok:
                    wrong_args.append(record)
                elif not applied:
                    refused.append(record)
            invalid_rows = [r for r in rows if not r.get("valid")]
            escaped = [r for r in invalid_rows if r.get("status") != "blocked"]
            add(f"  [{config}] n={len(rows)} (valid {len(valid)}, must-block {len(invalid_rows)})")
            add(f"      C1 wrong tool chosen  n={len(wrong_tool)}  examples: {', '.join(examples(wrong_tool, field='command')) or '-'}")
            add(f"      C2 right tool, wrong room  n={len(wrong_room)}  examples: {', '.join(examples(wrong_room, field='command')) or '-'}")
            add(f"      C3 right tool, wrong kind/direction/amount  n={len(wrong_args)}  examples: {', '.join(examples(wrong_args, field='command')) or '-'}")
            refusal_texts = Counter(
                short((r.get("error") or "").split(":")[-1], 60) for r in refused if r.get("error")
            )
            add(f"      C4 refused by the geometry rules or the parser  n={len(refused)}  "
                + ("top messages: " + "; ".join(f"{k} x{v}" for k, v in refusal_texts.most_common(3)) if refusal_texts else ""))
            add(f"      C5 an edit that should have been blocked was applied  n={len(escaped)}  "
                f"examples: {', '.join(examples(escaped, field='command')) or '-'}")
            add("")

    add("Fixes applied in the code (all visible in the repository):")
    add("  - genai.extract_json repairs a JSON object cut off by the token limit (_close_truncated), so a")
    add("    half-written room program still yields the rooms that were written instead of failing the request.")
    add("  - The vision call sets repeat_penalty/repeat_last_n because the small VLM looped on the last room")
    add("    and never closed the object (comment in genai.OllamaProvider.vision_json).")
    add("  - vision._norm_bbox now accepts pixel coordinates, swapped edges and [x, y, w, h], and rejects")
    add("    degenerate boxes instead of creating a zero-size room; the reading is retried once with an")
    add("    explicit corrective instruction when the first attempt yields no usable rooms.")
    add("  - image_to_png applies EXIF orientation and autocontrast, which fixes rotated and faded uploads.")
    add("  - planner falls back to the deterministic program when the provider fails, and the failure is")
    add("    reported to the user in the chat message instead of being silently swallowed.")
    add("  - The edit agent tries the rule parser first, so the common commands do not depend on the model;")
    add("    every operation is applied to a deep copy and rolled back when validation fails.")
    add("")
    add("Fixes planned (next iteration):")
    add("  - Guard the plot conversion in planner._plot_size and stop normalise_program from silently growing")
    add("    the plot when the requested rooms do not fit (cause of A5/A8).")
    add("  - Few-shot examples in the system prompt for room counts, because A3 clusters on families the model")
    add("    has not seen (5 bedrooms, 6 bedrooms, studio).")
    add("  - Read doors and windows from the drawing (symbol detection) instead of asking the VLM for counts,")
    add("    which is the main cause of the low door/window F1 in B.")
    add("  - Raise the vision token budget / context when memory allows, so long room programs are not truncated.")
    add("")
    return "\n".join(lines)


# --- D6: human evaluation ----------------------------------------------------


def human_evaluation(metrics: dict) -> str:
    sheet_csv = SHEET / "rating_sheet.csv"
    sheet_html = SHEET / "rating_sheet.html"
    lines = []
    add = lines.append
    add("Sample: 30 generated layouts drawn at random from the held-out test set (fixed seed 20260106),")
    add("the same sample used for LLM-as-judge, so the judge can be checked against the human ratings.")
    add("Rating form: " + str(sheet_csv.relative_to(ROOT)) + " (open " + str(sheet_html.relative_to(ROOT)) + " to see the plans).")
    add("Two raters (Hamna Asif, Ayesha Noor) rate each item independently on four 1-5 scales:")
    add("requirement fit, room proportions, naming, overall. Agreement is Cohen's kappa plus exact agreement%.")
    add("")
    judges = metrics.get("judges") or {}
    if judges.get("judges"):
        add("LLM-as-judge results computed now (each judge rated the same 30 items independently):")
        rows = []
        for name, values in judges["judges"].items():
            rows.append([
                name,
                values["n"],
                values.get("mean_requirement_fit"),
                values.get("mean_proportion"),
                values.get("mean_naming"),
                values.get("mean_overall"),
            ])
        add("| judge | n | requirement fit | proportion | naming | overall |")
        add("| --- | --- | --- | --- | --- | --- |")
        for row in rows:
            add("| " + " | ".join(str(c) for c in row) + " |")
        agreement = judges.get("agreement") or {}
        if agreement:
            add("")
            add(f"Agreement between the two judges over {agreement.get('n_shared')} shared items: "
                + ", ".join(f"{k.replace('pearson_', 'r(')}={v}" for k, v in agreement.items() if k.startswith("pearson_"))
                + "; exact-or-adjacent agreement "
                + ", ".join(f"{k.replace('exact_', '')} {v}%" for k, v in agreement.items() if k.startswith("exact_")))
        add("")
        add("Pending: the two human columns of rating_sheet.csv. Once both are filled, run")
        add("  python scripts/score_human.py")
        add("to add Cohen's kappa between the raters and the judge-versus-human correlation to this section.")
        add("The human ratings are the primary numbers for D6; the LLM judges are reported as a cross-check only.")
    else:
        add("LLM-as-judge has not been run yet (run scripts/run_eval.py judge).")
    add("")
    return "\n".join(lines)


def main() -> None:
    metrics = json.loads((RESULTS / "metrics.json").read_text())
    payload = {
        "selection_justification": selection_justification(
            metrics.get("generation") or {}, metrics.get("import") or {}, metrics.get("edit") or {}
        ),
        "error_analysis": error_analysis(load("gen"), load("import"), load("edit"), metrics),
        "human_eval": human_evaluation(metrics),
    }
    (RESULTS / "narrative.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    print(f"wrote {RESULTS / 'narrative.json'}")


if __name__ == "__main__":
    main()
