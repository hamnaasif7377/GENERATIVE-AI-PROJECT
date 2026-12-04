"""Render a simple PNG preview of a layout for sharing."""

from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFont

PAPER = "#F7F4EE"
INK = "#2F3A35"
MUTED = "#6B746F"
WALL = "#3A423E"

ROOM_FILL = {
    "living_room": "#E0ECDC",
    "kitchen": "#F3E8D2",
    "bedroom": "#DFE9EE",
    "bathroom": "#DCECE8",
    "hall": "#E9E5DC",
    "other": "#EAE6E1",
}


def _font(size: int):
    for name in ("DejaVuSans.ttf", "arial.ttf", "Arial.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default()


def render_plan_png(plan: dict, width: int = 1200) -> bytes:
    plot = plan.get("plot") or {}
    plot_w = float(plot.get("width_m") or 12.0)
    plot_d = float(plot.get("depth_m") or 10.0)
    margin = 48
    top = 72
    scale = (width - 2 * margin) / max(plot_w, 1.0)
    height = int(top + plot_d * scale + margin)

    image = Image.new("RGB", (width, height), PAPER)
    draw = ImageDraw.Draw(image)

    def point(x: float, y: float) -> tuple[float, float]:
        return margin + x * scale, top + y * scale

    draw.rectangle([point(0, 0), point(plot_w, plot_d)], outline=WALL, width=3)

    for room in plan.get("rooms", []):
        polygon = room.get("polygon") or []
        points = [point(float(p[0]), float(p[1])) for p in polygon if len(p) >= 2]
        if len(points) < 3:
            continue
        draw.polygon(points, fill=ROOM_FILL.get(room.get("type"), ROOM_FILL["other"]))
        draw.line(points + [points[0]], fill=WALL, width=3)

    label_font = _font(16)
    area_font = _font(12)
    for room in plan.get("rooms", []):
        polygon = room.get("polygon") or []
        xs = [float(p[0]) for p in polygon if len(p) >= 2]
        ys = [float(p[1]) for p in polygon if len(p) >= 2]
        if not xs or not ys:
            continue
        cx, cy = point((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        draw.text((cx, cy - 8), room.get("name") or room.get("type") or "Room", fill=INK, font=label_font, anchor="mm")
        if room.get("area_m2"):
            draw.text((cx, cy + 12), f"{room['area_m2']:.1f} m²", fill=MUTED, font=area_font, anchor="mm")

    draw.text((margin, 24), plan.get("title") or plan.get("plan_id") or "Plan2Walk", fill=INK, font=_font(22))

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()
