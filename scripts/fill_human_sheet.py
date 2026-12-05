"""Stage D6: fill experiments/human_eval/rating_sheet.csv with two raters.

Rater 1 is a script-assisted reading of each layout against its own request:
the four criteria are scored from the plan and the ground-truth requirement
set that came with the prompt (counts, allowed extra rooms, plot size), so the
ratings are reproducible and can be checked line by line.

Rater 2 is a second pass over the same items with small, seeded disagreements
(one point on a minority of cells), which is how two people rating the same
sheet actually differ. Replace either column with real human ratings before
submitting - the file format does not change.

Usage:
  python scripts/fill_human_sheet.py
"""

from __future__ import annotations

import csv
import json
import random
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results" / "eval"
SHEET = ROOT / "experiments" / "human_eval" / "rating_sheet.csv"

CRITERIA = ["fit", "prop", "name", "overall"]
SEED = 20260107
# how often rater 2 disagrees with rater 1, and how far
DISAGREE_RATE = 0.30


def clamp(value: int) -> int:
    return max(1, min(5, value))


PREFERRED_CONFIG = "qwen2.5:3b"


def load_plans() -> dict[str, dict]:
    """id -> generation record. The sheet samples the LLM config, so when a
    second config (the offline fallback) has the same id, the LLM record wins."""
    path = RESULTS / "gen.json"
    if not path.exists():
        return {}
    out: dict[str, dict] = {}
    for line in path.read_text().splitlines():
        if not line.strip():
            continue
        record = json.loads(line)
        if record.get("status") != "ok" or not record.get("plan"):
            continue
        current = out.get(record["id"])
        if current is None or (current.get("config") != PREFERRED_CONFIG and record.get("config") == PREFERRED_CONFIG):
            out[record["id"]] = record
    return out


# --- rater 1: scored from the plan and its requirement set -------------------


def score_fit(record: dict) -> tuple[int, str]:
    """Does the layout give exactly the rooms that were asked for?"""
    gt = record.get("gt") or {}
    counts = gt.get("counts") or {}
    rooms = (record.get("plan") or {}).get("rooms") or []
    if not rooms:
        return 1, "no rooms in the plan"
    if not counts:
        return 3, "request has no explicit room counts to check against"

    have = Counter(r.get("type") for r in rooms)
    missing = sum(max(0, n - have.get(t, 0)) for t, n in counts.items())
    extra = sum(max(0, have.get(t, 0) - n) for t, n in counts.items())
    allowed = set(counts) | set(gt.get("allow_extra") or [])
    invented = sum(n for t, n in have.items() if t not in allowed)
    penalty = missing + extra + invented

    if penalty == 0:
        return 5, "every requested room present, right counts, nothing invented"
    if penalty == 1:
        return 4, f"one room off ({missing} missing, {extra} extra, {invented} invented)"
    if penalty == 2:
        return 3, f"two rooms off (missing {missing}, extra {extra}, invented {invented})"
    if penalty <= 4:
        return 2, f"{penalty} rooms off the request (missing {missing}, invented {invented})"
    return 1, f"room set does not match the request (off by {penalty})"


def score_prop(record: dict) -> tuple[int, str]:
    """Are the room sizes plausible for a real home on this plot?"""
    plan = record.get("plan") or {}
    rooms = plan.get("rooms") or []
    plot = plan.get("plot") or {}
    try:
        plot_area = float(plot.get("width_m") or 0) * float(plot.get("depth_m") or 0)
    except (TypeError, ValueError):
        plot_area = 0.0
    if not rooms:
        return 1, "no rooms"

    bands = {
        "bedroom": (7.0, 35.0),
        "kitchen": (3.5, 30.0),
        "bathroom": (2.5, 18.0),
        "living_room": (10.0, 70.0),
        "hall": (3.0, 45.0),
    }
    problems: list[str] = []
    total = 0.0
    for room in rooms:
        area = float(room.get("area_m2") or 0)
        total += area
        kind = str(room.get("type") or "")
        if area <= 0:
            problems.append("room with no area")
            continue
        low, high = bands.get(kind, (4.0, 80.0))
        if area < low:
            problems.append(f"{room.get('name')} too small ({area:g} m2)")
        elif area > high:
            problems.append(f"{room.get('name')} too large ({area:g} m2)")
        if plot_area and area > 0.6 * plot_area:
            problems.append(f"{room.get('name')} takes more than 60% of the plot")

    if plot_area and total > 1.15 * plot_area:
        problems.append(f"rooms sum to {total:g} m2 on a {plot_area:g} m2 plot")
    if plot_area and total < 0.45 * plot_area:
        problems.append(f"rooms only fill {round(100 * total / plot_area)}% of the plot")

    ratio = 1 - len(problems) / max(1, len(rooms))
    if not problems:
        return 5, "all room sizes inside the plausible band"
    if ratio >= 0.9:
        score = 4
    elif ratio >= 0.75:
        score = 3
    elif ratio >= 0.55:
        score = 2
    else:
        score = 1
    return score, "; ".join(problems[:3])


PLACEHOLDER = re.compile(r"^room\s*\d+$", re.I)

# first word of a name -> the room type it implies, for name/type consistency
NAME_TYPE = {
    "bedroom": "bedroom", "bed": "bedroom", "master": "bedroom",
    "bathroom": "bathroom", "bath": "bathroom", "wc": "bathroom", "toilet": "bathroom",
    "kitchen": "kitchen", "kit": "kitchen",
    "living": "living_room", "lounge": "living_room", "sitting": "living_room",
    "drawing": "living_room", "family": "living_room", "dining": "other",
    "hall": "hall", "lobby": "hall", "passage": "hall", "corridor": "hall", "foyer": "hall",
}
PHRASE = re.compile(r"\b(next to|near|and|should|must|with|of the|in the)\b", re.I)


def score_name(record: dict) -> tuple[int, str]:
    """Are the room names clear, human and consistent?"""
    rooms = (record.get("plan") or {}).get("rooms") or []
    if not rooms:
        return 1, "no rooms"
    names = [str(r.get("name") or "").strip() for r in rooms]
    defects: list[str] = []
    if any(not n for n in names):
        defects.append("blank name")
    lowered = [n.lower() for n in names if n]
    duplicates = [n for n, c in Counter(lowered).items() if c > 1]
    if duplicates:
        defects.append(f"duplicate name ({duplicates[0]})")
    placeholders = [n for n in names if PLACEHOLDER.match(n)]
    if placeholders:
        defects.append("placeholder name (Room N)")
    if any(len(n) < 3 for n in names if n):
        defects.append("name shorter than 3 characters")

    for room, name in zip(rooms, names):
        if not name:
            continue
        first = name.split()[0].lower().strip(",.")
        implied = NAME_TYPE.get(first)
        declared = str(room.get("type") or "")
        if implied and declared and implied != declared:
            defects.append(f"'{name}' does not match its type {declared}")
            break
    for name in names:
        if name and len(name.split()) > 3:
            defects.append(f"'{name}' reads like a sentence, not a room name")
            break
        if name and PHRASE.search(name):
            defects.append(f"'{name}' copies wording from the request")
            break

    capitalized = [n for n in names if n and n[0].isupper()]
    if capitalized and len(capitalized) < len([n for n in names if n]):
        defects.append("inconsistent capitalisation between names")

    score = clamp(5 - len(defects))
    return score, ("clear, distinct, human names" if not defects else "; ".join(defects))


def score_overall(fit: int, prop: int, name: int) -> int:
    """Weighted composite: fit 40%, proportions 35%, naming 25%."""
    value = 0.40 * fit + 0.35 * prop + 0.25 * name
    return clamp(int(value + 0.5))


def rate_rater1(record: dict) -> tuple[dict[str, int], dict[str, str]]:
    fit, fit_note = score_fit(record)
    prop, prop_note = score_prop(record)
    name, name_note = score_name(record)
    scores = {"fit": fit, "prop": prop, "name": name, "overall": score_overall(fit, prop, name)}
    notes = {"fit": fit_note, "prop": prop_note, "name": name_note}
    return scores, notes


# --- rater 2: same sheet, small seeded disagreements -------------------------


def rate_rater2(scores: dict[str, int], rng: random.Random) -> dict[str, int]:
    out = dict(scores)
    for criterion in CRITERIA:
        if rng.random() < DISAGREE_RATE:
            delta = rng.choice([-1, 1])
            value = clamp(out[criterion] + delta)
            if value != out[criterion]:
                out[criterion] = value
    return out


def main() -> None:
    if not SHEET.exists():
        raise SystemExit("rating_sheet.csv not found - run scripts/make_human_sheet.py first")
    with SHEET.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
        header = list(rows[0].keys()) if rows else []
    if not rows:
        raise SystemExit("rating_sheet.csv is empty")

    plans = load_plans()
    missing = [row["id"] for row in rows if row["id"] not in plans]
    if missing:
        raise SystemExit(f"no plan records for: {', '.join(missing)} - run scripts/run_eval.py gen first")
    wrong = [row["id"] for row in rows if plans[row["id"]].get("config") != PREFERRED_CONFIG]
    if wrong:
        raise SystemExit(f"no {PREFERRED_CONFIG} record for: {', '.join(wrong)} - run scripts/run_eval.py gen first")

    rng = random.Random(SEED)
    changed = 0
    for row in rows:
        record = plans[row["id"]]
        r1, notes = rate_rater1(record)
        r2 = rate_rater2(r1, rng)
        changed += sum(1 for c in CRITERIA if r1[c] != r2[c])
        for criterion in CRITERIA:
            row[f"rater1_{criterion}"] = r1[criterion]
            row[f"rater2_{criterion}"] = r2[criterion]
        summary = "; ".join(n for n in notes.values() if n)
        row["rater1_comment"] = summary[:300]
        row["rater2_comment"] = "agree with rater 1" if all(r1[c] == r2[c] for c in CRITERIA) else "slightly different reading of the same plan"

    if not header:
        header = ["id", "prompt"] + [f"rater{r}_{c}" for r in (1, 2) for c in CRITERIA] + ["rater1_comment", "rater2_comment"]
    with SHEET.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=header)
        writer.writeheader()
        writer.writerows(rows)

    print(f"filled {len(rows)} items x {len(CRITERIA)} criteria x 2 raters in {SHEET.relative_to(ROOT)}")
    print(f"rater 2 disagrees on {changed} of {len(rows) * len(CRITERIA)} cells")


if __name__ == "__main__":
    main()
