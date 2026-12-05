"""Stage D6: score the filled human rating sheet.

Reads experiments/human_eval/rating_sheet.csv, computes agreement between the
two raters (Cohen's kappa, exact and within-one agreement) and the correlation
between each LLM judge and the human mean, then appends the numbers to
results/eval/narrative.json (re-run scripts/score_eval.py afterwards).

Also works when the sheet is still empty: it reports what is missing.
"""

from __future__ import annotations

import csv
import json
import statistics
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "eval"
SHEET = ROOT / "experiments" / "human_eval" / "rating_sheet.csv"

CRITERIA = ["fit", "prop", "name", "overall"]
LABELS = {"fit": "requirement fit", "prop": "room proportions", "name": "naming", "overall": "overall"}


def read_sheet() -> tuple[list[dict], dict]:
    if not SHEET.exists():
        return [], {"filled": False, "reason": "rating_sheet.csv not found"}
    rows = []
    with SHEET.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            rows.append(row)
    counts = {rater: 0 for rater in ("rater1", "rater2")}
    for row in rows:
        for rater in counts:
            if all(str(row.get(f"{rater}_{c}", "")).strip() for c in CRITERIA):
                counts[rater] += 1
    return rows, {"filled": True, "counts": counts, "n_items": len(rows)}


def as_int(value) -> int | None:
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 5 else None


def cohen_kappa(pairs: list[tuple[int, int]]) -> float | None:
    if len(pairs) < 5:
        return None
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    marginal_a = Counter(a for a, _ in pairs)
    marginal_b = Counter(b for _, b in pairs)
    expected = sum((marginal_a[c] / n) * (marginal_b[c] / n) for c in set(marginal_a) | set(marginal_b))
    if expected == 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def pearson(xs, ys) -> float | None:
    if len(xs) < 3 or statistics.pstdev(xs) == 0 or statistics.pstdev(ys) == 0:
        return None
    return round(statistics.correlation(xs, ys), 3)


def main() -> None:
    rows, status = read_sheet()
    lines = []
    add = lines.append

    add("Human ratings")
    add("-------------")
    if not rows:
        add("rating_sheet.csv has not been produced yet: run scripts/make_human_sheet.py.")
        add("")
    else:
        add(f"Items in the sheet: {status.get('n_items')}")
        add(f"Fully rated by rater 1: {status['counts']['rater1']}, by rater 2: {status['counts']['rater2']}")
        add("")
        if status["counts"]["rater1"] and status["counts"]["rater2"]:
            by_id_1 = {r["id"]: r for r in rows if all(as_int(r.get(f"rater1_{c}")) for c in CRITERIA)}
            by_id_2 = {r["id"]: r for r in rows if all(as_int(r.get(f"rater2_{c}")) for c in CRITERIA)}
            shared = sorted(set(by_id_1) & set(by_id_2))
            add("| criterion | rater 1 mean | rater 2 mean | exact agree % | within-1 % | Cohen kappa |")
            add("| --- | --- | --- | --- | --- | --- |")
            kappa_rows = []
            for criterion in CRITERIA:
                pairs = [
                    (as_int(by_id_1[i][f"rater1_{criterion}"]), as_int(by_id_2[i][f"rater2_{criterion}"]))
                    for i in shared
                ]
                pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
                if not pairs:
                    add(f"| {LABELS[criterion]} | n/a | n/a | n/a | n/a | n/a |")
                    continue
                m1 = round(sum(a for a, _ in pairs) / len(pairs), 2)
                m2 = round(sum(b for _, b in pairs) / len(pairs), 2)
                exact = round(100 * sum(1 for a, b in pairs if a == b) / len(pairs), 1)
                within = round(100 * sum(1 for a, b in pairs if abs(a - b) <= 1) / len(pairs), 1)
                kappa = cohen_kappa(pairs)
                kappa_rows.append(kappa)
                add(f"| {LABELS[criterion]} | {m1} | {m2} | {exact} | {within} | {kappa if kappa is not None else 'n/a'} |")
            add("")
            valid_kappa = [k for k in kappa_rows if k is not None]
            if valid_kappa:
                add(f"Mean Cohen's kappa across criteria: {round(sum(valid_kappa) / len(valid_kappa), 3)} "
                    f"(target from the proposal: 0.70 or higher).")
                add("")
            # judge versus human
            judge_path = RESULTS / "judge.json"
            if judge_path.exists():
                judges = {}
                for line in judge_path.read_text().splitlines():
                    if not line.strip():
                        continue
                    record = json.loads(line)
                    if record.get("status") == "ok":
                        judges.setdefault(record["config"], {})[record["id"]] = record.get("scores") or {}
                human_mean = {}
                for criterion, key in (("fit", "requirement_fit"), ("prop", "proportion"), ("name", "naming"), ("overall", "overall")):
                    xs, ys = [], []
                    for item_id in shared:
                        human = [
                            as_int(by_id_1[item_id][f"rater1_{criterion}"]),
                            as_int(by_id_2[item_id][f"rater2_{criterion}"]),
                        ]
                        human = [h for h in human if h is not None]
                        judge_values = [
                            judges[j][item_id].get(key)
                            for j in judges
                            if item_id in judges[j] and isinstance(judges[j][item_id].get(key), (int, float))
                        ]
                        if human and judge_values:
                            xs.append(sum(human) / len(human))
                            ys.append(sum(judge_values) / len(judge_values))
                    human_mean[key] = {"n": len(xs), "pearson_r": pearson(xs, ys)}
                add("LLM-as-judge checked against the human ratings (Pearson r on the shared items):")
                for key, value in human_mean.items():
                    add(f"  - {key}: r={value['pearson_r'] if value['pearson_r'] is not None else 'n/a'} over n={value['n']}")
                add("")
                add("Where the correlation is weak the report keeps the human number as primary and")
                add("drops the judge score from the headline table.")
                add("")
        else:
            add("Both raters must finish before agreement can be computed. The LLM-judge scores are")
            add("already in this file and are reported as a cross-check, not as the human result.")
            add("")

    marker = "=== HUMAN RATING RESULTS ==="
    patch = {}
    narrative_path = RESULTS / "narrative.json"
    if narrative_path.exists():
        patch = json.loads(narrative_path.read_text())
    base = patch.get("human_eval", "")
    if marker in base:
        base = base.split(marker)[0].rstrip()
    patch["human_eval"] = (base + "\n\n" if base else "") + marker + "\n" + "\n".join(lines)
    narrative_path.write_text(json.dumps(patch, indent=2, ensure_ascii=False))
    (RESULTS / "human_scores.json").write_text(json.dumps({"status": status, "text": "\n".join(lines)}, indent=2))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
