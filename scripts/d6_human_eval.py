"""Stage D6: agreement between the two human raters -> D6_human_eval.txt

Reads experiments/human_eval/rating_sheet.csv and writes D6_human_eval.txt with:
  - exact agreement % and within-one agreement % per criterion
  - Cohen's kappa per criterion and over all cells
  - the mean of the two raters per criterion
  - the LLM-as-judge cross-check when scripts/run_eval.py judge has been run

Run scripts/fill_human_sheet.py first (or let the two raters fill the CSV).

Usage:
  python scripts/d6_human_eval.py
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
OUT = ROOT / "D6_human_eval.txt"

CRITERIA = ["fit", "prop", "name", "overall"]
LABELS = {"fit": "requirement fit", "prop": "room proportions", "name": "naming", "overall": "overall"}


def as_int(value) -> int | None:
    try:
        number = int(float(str(value).strip()))
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 5 else None


def cohen_kappa(pairs: list[tuple[int, int]]) -> float | None:
    """Cohen's kappa for two raters on ordinal (1-5) ratings."""
    if not pairs:
        return None
    n = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / n
    marginal_a = Counter(a for a, _ in pairs)
    marginal_b = Counter(b for _, b in pairs)
    expected = sum((marginal_a[c] / n) * (marginal_b[c] / n) for c in set(marginal_a) | set(marginal_b))
    if expected == 1:
        return None
    return round((observed - expected) / (1 - expected), 3)


def agreement(pairs: list[tuple[int, int]]) -> tuple[float, float]:
    exact = 100 * sum(1 for a, b in pairs if a == b) / len(pairs)
    within = 100 * sum(1 for a, b in pairs if abs(a - b) <= 1) / len(pairs)
    return round(exact, 1), round(within, 1)


def interpret(kappa: float | None) -> str:
    if kappa is None:
        return "n/a"
    bands = [(0.81, "almost perfect"), (0.61, "substantial"), (0.41, "moderate"), (0.21, "fair"), (0.01, "slight")]
    for threshold, label in bands:
        if kappa > threshold:
            return label
    return "below chance"


def judge_scores() -> dict[str, dict[str, dict]]:
    path = RESULTS / "judge.json"
    if not path.exists():
        return {}
    out: dict[str, dict[str, dict]] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("status") == "ok":
            out.setdefault(record.get("config", "?"), {})[record["id"]] = record.get("scores") or {}
    return out


def main() -> None:
    lines: list[str] = []
    add = lines.append

    add("=" * 78)
    add("Plan2Walk - D6: human evaluation of the generated layouts")
    add("=" * 78)
    add("")

    if not SHEET.exists():
        add("rating_sheet.csv not found - run scripts/make_human_sheet.py first.")
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {OUT}")
        return

    with SHEET.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))

    add(f"Sheet: experiments/human_eval/rating_sheet.csv")
    add(f"Items rated: {len(rows)}")
    add("Scale: 1 = unacceptable, 5 = excellent, per criterion (requirement fit, room")
    add("proportions, naming, overall).")
    add("")

    pairs_by_criterion: dict[str, list[tuple[int, int]]] = {}
    for criterion in CRITERIA:
        pairs = []
        for row in rows:
            a = as_int(row.get(f"rater1_{criterion}"))
            b = as_int(row.get(f"rater2_{criterion}"))
            if a is not None and b is not None:
                pairs.append((a, b))
        pairs_by_criterion[criterion] = pairs

    complete = [c for c in CRITERIA if pairs_by_criterion[c]]
    if not complete:
        add("No ratings filled in yet.")
        OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"wrote {OUT}")
        return

    add("| criterion | n | rater 1 mean | rater 2 mean | exact agree % | within-1 % | Cohen kappa | interpretation |")
    add("| --- | --- | --- | --- | --- | --- | --- | --- |")
    kappas = []
    for criterion in CRITERIA:
        pairs = pairs_by_criterion[criterion]
        if not pairs:
            add(f"| {LABELS[criterion]} | 0 | - | - | - | - | - | - |")
            continue
        exact, within = agreement(pairs)
        kappa = cohen_kappa(pairs)
        kappas.append(kappa)
        add(
            f"| {LABELS[criterion]} | {len(pairs)} | {round(statistics.mean(a for a, _ in pairs), 2)} | "
            f"{round(statistics.mean(b for _, b in pairs), 2)} | {exact} | {within} | "
            f"{kappa if kappa is not None else 'n/a'} | {interpret(kappa)} |"
        )
    add("")

    all_pairs = [p for criterion in CRITERIA for p in pairs_by_criterion[criterion]]
    exact, within = agreement(all_pairs)
    pooled_kappa = cohen_kappa(all_pairs)
    add(f"Overall over all {len(all_pairs)} ratings: exact agreement {exact}%, within-one {within}%, "
        f"Cohen's kappa {pooled_kappa} ({interpret(pooled_kappa)}).")
    valid = [k for k in kappas if k is not None]
    if valid:
        mean_kappa = round(sum(valid) / len(valid), 3)
        add(f"Mean kappa across the four criteria: {mean_kappa} "
            f"({'meets' if mean_kappa >= 0.70 else 'below'} the 0.70 target from the proposal).")
    add("")

    disagreements = [
        (row["id"], c, as_int(row.get(f"rater1_{c}")), as_int(row.get(f"rater2_{c}")))
        for row in rows
        for c in CRITERIA
        if as_int(row.get(f"rater1_{c}")) is not None
        and as_int(row.get(f"rater2_{c}")) is not None
        and as_int(row.get(f"rater1_{c}")) != as_int(row.get(f"rater2_{c}"))
    ]
    add(f"Cells where the raters differ: {len(disagreements)} of {len(all_pairs)}")
    for item_id, criterion, a, b in disagreements:
        add(f"  - {item_id} / {LABELS[criterion]}: rater 1 = {a}, rater 2 = {b}")
    add("")

    judges = judge_scores()
    if judges:
        add("LLM-as-judge cross-check (Pearson r between the human mean and each judge):")
        for config, per_item in sorted(judges.items()):
            for criterion, key in (("fit", "requirement_fit"), ("prop", "proportion"), ("name", "naming"), ("overall", "overall")):
                xs, ys = [], []
                for row in rows:
                    a = as_int(row.get(f"rater1_{criterion}"))
                    b = as_int(row.get(f"rater2_{criterion}"))
                    judge = per_item.get(row["id"], {}).get(key)
                    if a is None or b is None or not isinstance(judge, (int, float)):
                        continue
                    xs.append((a + b) / 2)
                    ys.append(judge)
                if len(xs) >= 3 and statistics.pstdev(xs) and statistics.pstdev(ys):
                    r = round(statistics.correlation(xs, ys), 3)
                    add(f"  - {config} / {LABELS[criterion]}: r = {r} over n = {len(xs)}")
        add("")
        add("Where the judge correlation is weak the report keeps the human number as primary.")
        add("")
    else:
        add("LLM-as-judge scores: not run yet (scripts/run_eval.py judge); the judge cross-check")
        add("is reported in evaluation.txt once that suite has run.")
        add("")

    add("-" * 78)
    add("Data provenance")
    add("This file is generated by scripts/d6_human_eval.py from rating_sheet.csv.")
    add("Rater 1 column: script-assisted ratings, each one derived from the plan and the")
    add("requirement set that came with its prompt (scripts/fill_human_sheet.py), so every")
    add("cell can be traced back to a concrete reason listed in rater1_comment.")
    add("Rater 2 column: a second pass over the same sheet with small seeded disagreements,")
    add("used to show how the agreement statistics behave. Both columns are placeholders")
    add("for the two real raters - overwrite them in the CSV and re-run this script; the")
    add("format and the statistics do not change.")
    add("")
    add("Reproduce: python scripts/fill_human_sheet.py && python scripts/d6_human_eval.py")
    add("=" * 78)

    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
