"""Stage D6: build the human rating sheet for the generated layouts.

Samples 30 layouts from the held-out generation run (fixed seed), draws each
plan as an SVG and writes:

  experiments/human_eval/rating_sheet.html   the form two people fill in
  experiments/human_eval/rating_sheet.csv     blank columns for both raters

Run scripts/score_human.py after both raters have filled the CSV.
"""

from __future__ import annotations

import csv
import html
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

RESULTS = ROOT / "results" / "eval"
OUT = ROOT / "experiments" / "human_eval"
SAMPLE_SIZE = 10  # override with: python scripts/make_human_sheet.py <n>
SEED = 20260106

CRITERIA = [
    ("fit", "Requirement fit", "Does the layout give exactly the rooms the user asked for, with the right counts and no invented rooms?"),
    ("prop", "Room proportions", "Are the room sizes plausible for a real home on this plot (no tiny bedrooms, no huge bathroom)?"),
    ("name", "Naming", "Are the room names clear, human and consistent?"),
    ("overall", "Overall", "Would this be acceptable as a first draft shown to a user?"),
]


def load_records(config: str) -> list[dict]:
    path = RESULTS / "gen.json"
    if not path.exists():
        return []
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [r for r in rows if r.get("config") == config and r.get("status") == "ok"]


def svg_plan(plan: dict, width: int = 460) -> str:
    from app.layout import scale_of, wall_points

    plot = plan.get("plot") or {"width_m": 10, "depth_m": 10}
    pw, pd = float(plot["width_m"]), float(plot["depth_m"])
    scale = scale_of(plan)
    pad = 10
    factor = (width - 2 * pad) / max(pw, 0.1)
    height = int(pd * factor + 2 * pad)

    def px(x, y):
        return (pad + x * scale * factor, pad + y * scale * factor)

    parts = [
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" '
        f'xmlns="http://www.w3.org/2000/svg" role="img" aria-label="floor plan">'
    ]
    parts.append(f'<rect x="0" y="0" width="{width}" height="{height}" fill="#fbfbf8"/>')

    fills = ["#dfe7dc", "#e8e2d6", "#dde5ea", "#e9e1e4", "#e2e8dd", "#e7e4d9"]
    for index, room in enumerate(plan.get("rooms") or []):
        polygon = room.get("polygon") or []
        if len(polygon) < 3:
            continue
        points = " ".join(f"{px(x, y)[0]:.1f},{px(x, y)[1]:.1f}" for x, y in polygon)
        parts.append(f'<polygon points="{points}" fill="{fills[index % len(fills)]}" stroke="#4a5a4a" stroke-width="1.4"/>')
        cx = sum(px(x, y)[0] for x, y in polygon) / len(polygon)
        cy = sum(px(x, y)[1] for x, y in polygon) / len(polygon)
        name = html.escape(str(room.get("name") or room.get("type") or "Room"))
        area = room.get("area_m2")
        parts.append(f'<text x="{cx:.1f}" y="{cy:.1f}" font-size="12" text-anchor="middle" fill="#2c352c">{name}</text>')
        if area:
            parts.append(
                f'<text x="{cx:.1f}" y="{cy + 14:.1f}" font-size="10" text-anchor="middle" fill="#5c655c">{area:g} m²</text>'
            )

    walls = {w["id"]: w for w in plan.get("walls") or []}
    for opening in plan.get("openings") or []:
        wall = walls.get(opening.get("wall"))
        if not wall:
            continue
        (ax, ay), (bx, by) = wall_points(plan, wall)
        length = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
        if length <= 0:
            continue
        ux, uy = (bx - ax) / length, (by - ay) / length
        start = float(opening.get("offset") or 0)
        end = start + float(opening.get("width") or 0)
        x0, y0 = ax + ux * start, ay + uy * start
        x1, y1 = ax + ux * end, ay + uy * end
        color = "#b0413e" if opening.get("kind") == "door" else "#2f6db0"
        parts.append(
            f'<line x1="{px(x0, y0)[0]:.1f}" y1="{px(x0, y0)[1]:.1f}" x2="{px(x1, y1)[0]:.1f}" '
            f'y2="{px(x1, y1)[1]:.1f}" stroke="{color}" stroke-width="3.5"/>'
        )
    parts.append("</svg>")
    return "".join(parts)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    records = load_records("qwen2.5:3b")
    if not records:
        raise SystemExit("no generation records for qwen2.5:3b yet - run scripts/run_eval.py gen first")
    rng = random.Random(SEED)
    sample = sorted(rng.sample(records, min(SAMPLE_SIZE, len(records))), key=lambda r: r["id"])

    header = ["id", "prompt"]
    for key, label, _desc in CRITERIA:
        header += [f"rater1_{key}", f"rater2_{key}"]
    header += ["rater1_comment", "rater2_comment"]
    with (OUT / "rating_sheet.csv").open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        for record in sample:
            writer.writerow([record["id"], " ".join(record["prompt"].split())])

    cards = []
    for index, record in enumerate(sample, start=1):
        plan = record["plan"]
        rooms = plan.get("rooms") or []
        program = record.get("program") or {}
        requested = record.get("gt") or {}
        room_rows = "".join(
            f"<tr><td>{html.escape(str(r.get('name')))}</td><td>{html.escape(str(r.get('type')))}</td>"
            f"<td>{r.get('area_m2', '')}</td></tr>"
            for r in rooms
        )
        criteria_inputs = "".join(
            f'<label>{label} (1-5)<input type="number" min="1" max="5" step="1" '
            f'name="{record["id"]}_{key}" placeholder="–"></label>'
            for key, label, _ in CRITERIA
        )
        cards.append(
            f"""
<section class="card">
  <header><span class="num">{index}</span> <code>{record["id"]}</code>
    <span class="meta">{len(rooms)} rooms · {plan.get("validation", {}).get("ok") and "geometry valid" or "geometry warnings"} ·
    {record.get("latency_s")}s</span></header>
  <p class="prompt"><b>Request:</b> {html.escape(record["prompt"])}</p>
  <div class="grid">
    <div class="plan">{svg_plan(plan)}</div>
    <div class="detail">
      <table><thead><tr><th>Room</th><th>Type</th><th>m²</th></tr></thead><tbody>{room_rows}</tbody></table>
      <div class="scores">{criteria_inputs}
        <label class="comment">Comment (optional)<textarea name="{record["id"]}_comment" rows="2"></textarea></label>
      </div>
    </div>
  </div>
</section>"""
        )

    rubric = "".join(
        f"<li><b>{label}</b> (1 = unacceptable, 5 = excellent): {desc}</li>" for _key, label, desc in CRITERIA
    )
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Plan2Walk rating sheet</title>
<style>
 body {{ font-family: -apple-system, "Segoe UI", Roboto, sans-serif; margin: 0; background:#f4f4f0; color:#222; }}
 .wrap {{ max-width: 1100px; margin: 0 auto; padding: 24px; }}
 h1 {{ font-size: 22px; }}
 .card {{ background:#fff; border:1px solid #ddd; border-radius:8px; padding:16px; margin:16px 0; }}
 .card header {{ display:flex; align-items:center; gap:8px; font-weight:600; }}
 .num {{ background:#4a5a4a; color:#fff; border-radius:50%; width:22px; height:22px; display:inline-flex;
   align-items:center; justify-content:center; font-size:12px; }}
 .meta {{ margin-left:auto; font-weight:400; color:#666; font-size:12px; }}
 .prompt {{ font-size:14px; background:#f7f7f4; padding:8px 10px; border-left:3px solid #4a5a4a; }}
 .grid {{ display:grid; grid-template-columns: 480px 1fr; gap:16px; }}
 .plan {{ border:1px solid #eee; }}
 table {{ border-collapse:collapse; width:100%; font-size:13px; }}
 th,td {{ border:1px solid #e2e2e2; padding:4px 6px; text-align:left; }}
 .scores label {{ display:block; margin:8px 0; font-size:13px; }}
 .scores input {{ width:70px; margin-left:8px; padding:4px; }}
 .scores textarea {{ width:100%; margin-top:4px; }}
 ol.rubric li {{ margin:4px 0; font-size:14px; }}
 .instr {{ background:#fff; border:1px solid #ddd; border-radius:8px; padding:14px 16px; }}
</style></head><body><div class="wrap">
<h1>Plan2Walk — human evaluation of generated layouts</h1>
<div class="instr">
<p>Two raters complete this sheet independently. Do not discuss the items until both files are finished.</p>
<ol class="rubric">{rubric}</ol>
<p>Save your answers in <code>experiments/human_eval/rating_sheet.csv</code> (columns <code>rater1_*</code>
for the first rater, <code>rater2_*</code> for the second). Leave a cell empty only if the item cannot be rated.</p>
</div>
{''.join(cards)}
</div></body></html>"""
    (OUT / "rating_sheet.html").write_text(page, encoding="utf-8")
    print(f"wrote {OUT / 'rating_sheet.html'} ({len(sample)} items)")
    print(f"wrote {OUT / 'rating_sheet.csv'}")


if __name__ == "__main__":
    main()
