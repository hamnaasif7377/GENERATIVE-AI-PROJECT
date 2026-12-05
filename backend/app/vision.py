"""F2: uploaded plan image (PNG/JPG/PDF) -> layout, read by a vision model."""

from __future__ import annotations

import base64
import io
import math
import re

from PIL import Image, ImageOps

from .genai import GenAIError, get_provider
from .layout import new_plan_id, normalise_type
from .packing import normalise_program, program_to_layout
from .validator import validate

VISION_PROMPT_VERSION = "v2_fixed_scaling"

VISION_PROMPT = """You are Plan2Walk's floor-plan reader. Read the uploaded floor plan image and return ONLY JSON:
{
  "title": "short title",
  "plot_aspect": 1.2,
  "plot_width_m": 12.0,
  "rooms": [
    {"name": "<the label written on that room>", "type": "kitchen", "bbox": [x0, y0, x1, y1], "windows": 1, "doors": 1}
  ],
  "openings": [
    {"type": "door", "room": "<the room it belongs to>", "x": 0.5, "y": 0.4},
    {"type": "window", "room": "<the room it belongs to>", "x": 0.2, "y": 0.05}
  ],
  "entrance": "Hall",
  "notes": "one sentence about what is legible"
}

Rules:
- bbox MUST be [x0, y0, x1, y1] in normalized image coordinates (0..1, x right, y down). x1 is the right edge, y1 is the bottom edge, not width/height.
- Coordinates come from THIS image only. Measure where each room actually sits before writing its number: look at the image first, then write the box. Two rooms never share the same coordinates, and no box may be left as the placeholder symbols shown above.
- You MUST extract all doors and windows. For every opening you can see, add one object to "openings" with a "type" of either "door" or "window", the "room" it opens from, and its "x"/"y" center point in the same 0..1 image coordinates. Rooms with no opening are listed with "doors": 0, "windows": 0.
- doors / windows on a room are the number of entries in "openings" for that room; keep them equal to the list.
- Use the room labels written on the drawing. Include every enclosed room exactly once.
- Ignore coloured annotation lines and symbols; read the black walls and the room labels.
- type is one of: living_room, kitchen, bedroom, bathroom, hall, other.
- plot_aspect is plot width divided by depth. plot_width_m is only set if a dimension is legible, otherwise null.
- Do not invent rooms that are not in the drawing. If a room has no label, call it "Room 1", "Room 2", etc. with type "other".
- Return at most 16 rooms.
"""


class VisionError(RuntimeError):
    pass


def image_to_png(data: bytes, filename: str = "") -> tuple[bytes, int, int]:
    """Normalise an upload to PNG. PDFs are rendered on page 1."""
    if data[:4] == b"%PDF" or filename.lower().endswith(".pdf"):
        try:
            import fitz  # PyMuPDF
        except ImportError as exc:  # pragma: no cover
            raise VisionError("PDF support needs PyMuPDF (pip install pymupdf)") from exc
        document = fitz.open(stream=data, filetype="pdf")
        try:
            if document.page_count == 0:
                raise VisionError("the PDF has no pages")
            page = document.load_page(0)
            pixmap = page.get_pixmap(dpi=150, alpha=False)
            png = pixmap.tobytes("png")
            image = Image.open(io.BytesIO(png)).convert("RGB")
        finally:
            document.close()
    else:
        try:
            image = Image.open(io.BytesIO(data))
            image = ImageOps.exif_transpose(image).convert("RGB")
        except Exception as exc:  # noqa: BLE001
            raise VisionError("could not read the image (use PNG, JPG or PDF)") from exc

    # Bounded so the image plus a full room program both fit in Ollama's
    # 4096-token context. The encoder clamps to ~800k pixels anyway.
    if max(image.size) > 1024:
        scale = 1024 / max(image.size)
        image = image.resize((max(1, int(image.width * scale)), max(1, int(image.height * scale))))
    image = ImageOps.autocontrast(image, cutoff=1)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue(), image.width, image.height


def _detect_unit(values: list[float], width: int, height: int, plot_width: float | None) -> str:
    """Which coordinate space a batch of boxes is written in.

    "norm"   -> already 0..1
    "pixel"  -> image pixels (divided by the image size)
    "metre"  -> metres/feet on the plot (divided by the plot size)

    A whole reading is classified together, because a single room box is
    ambiguous: 40 could be a pixel or 40 m.
    """
    if not values:
        return "norm"
    peak = max(abs(v) for v in values)
    if peak <= 1.5:
        return "norm"
    if peak > 0.15 * max(width, height):
        return "pixel"  # large numbers: clearly pixels of the image
    if plot_width and peak <= 64:
        return "metre"  # small numbers: a plot dimension, not pixels
    return "pixel"


def _norm_bbox(
    raw,
    width: int,
    height: int,
    unit: str = "norm",
    plot_width: float | None = None,
    plot_depth: float | None = None,
) -> tuple[float, float, float, float] | None:
    """Return a normalized (x0, y0, x1, y1) box.

    The prompt asks for x0/y0/x1/y1 in 0..1 image coordinates, but small models
    sometimes return pixel coordinates, plot metres, or swap the edges. All
    three are handled; a box that is still degenerate after cleaning is
    rejected rather than creating a bad room.
    """
    if not isinstance(raw, (list, tuple)) or len(raw) < 4:
        return None
    try:
        values = [float(v) for v in raw[:4]]
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in values):
        return None

    x0, y0, x1, y1 = values
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    if unit == "pixel":
        x0, x1 = x0 / max(1, width), x1 / max(1, width)
        y0, y1 = y0 / max(1, height), y1 / max(1, height)
    elif unit == "metre":
        # metres along the plot; the drawing keeps its own aspect ratio
        x0, x1 = x0 / max(plot_width or 1.0, 1.0), x1 / max(plot_width or 1.0, 1.0)
        y0, y1 = y0 / max(plot_depth or 1.0, 1.0), y1 / max(plot_depth or 1.0, 1.0)

    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(1.0, x1), min(1.0, y1)
    if x1 - x0 < 0.02 or y1 - y0 < 0.02:
        return None
    return x0, y0, x1, y1


def _zone_for(x0: float, y0: float, x1: float, y1: float) -> str:
    cx = (x0 + x1) / 2
    cy = (y0 + y1) / 2
    if cy < 0.38:
        return "back"
    if cy > 0.62:
        return "front"
    if cx < 0.4:
        return "left"
    if cx > 0.6:
        return "right"
    return "middle"


def _scale_hint(value: float | str | None) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    match = re.search(r"(\d+(?:\.\d+)?)", str(value))
    if not match:
        return None
    number = float(match.group(1))
    if "cm" in str(value).lower():
        number /= 100
    if "ft" in str(value).lower() or "feet" in str(value).lower():
        number *= 0.3048
    return number if number > 0 else None


def _norm_point(value, unit: str, image_w: int, image_h: int, width: float, depth: float) -> tuple[float, float] | None:
    """Normalize a single opening centre to 0..1 image coordinates."""
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        x, y = value[0], value[1]
    elif isinstance(value, dict):
        x, y = value.get("x"), value.get("y")
    else:
        return None
    try:
        x, y = float(x), float(y)
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y)):
        return None
    if unit == "pixel":
        x, y = x / max(1, image_w), y / max(1, image_h)
    elif unit == "metre":
        x, y = x / max(width, 1.0), y / max(depth, 1.0)
    else:
        # the model wrote raw image pixels for the point but 0..1 for rooms
        if abs(x) > 1.5 or abs(y) > 1.5:
            x, y = x / max(1, image_w), y / max(1, image_h)
    return min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)


def _count_openings(
    reading: dict,
    rooms: list[dict],
    unit: str,
    image_w: int,
    image_h: int,
    width: float,
    depth: float,
) -> None:
    """Set rooms[].doors / rooms[].windows from the explicit "openings" list.

    v2 of the prompt asks for one object per door/window with an x/y centre;
    each opening is charged to the room box that contains it (smallest room
    wins, so a hall opening is not swallowed by the whole floor). Rooms the
    model only reported as counts keep those counts.
    """
    openings = reading.get("openings")
    if not isinstance(openings, list) or not openings:
        return

    # A small model often answers with one repeated centre for every opening;
    # that is a loop, not a measurement, so the declared per-room counts win.
    centres = {
        (round(float(o.get("x", 0)), 3), round(float(o.get("y", 0)), 3))
        for o in openings
        if isinstance(o, dict)
    }
    if len(centres) < 2:
        return

    for room in rooms:
        room["doors"] = 0
        room["windows"] = 0
    for opening in openings:
        if not isinstance(opening, dict):
            continue
        kind = str(opening.get("type") or opening.get("kind") or "").lower()
        if kind not in ("door", "window"):
            continue
        point = _norm_point(opening, unit, image_w, image_h, width, depth)
        if point is None:
            continue
        cx, cy = point
        best, best_area = None, None
        for index, room in enumerate(rooms):
            x0, y0, x1, y1 = room["bbox"]
            if x0 <= cx <= x1 and y0 <= cy <= y1:
                area = (x1 - x0) * (y1 - y0)
                if best_area is None or area < best_area:
                    best, best_area = index, area
        if best is None:
            # not inside any box: nearest room centre, within a quarter of the plan
            for index, room in enumerate(rooms):
                x0, y0, x1, y1 = room["bbox"]
                dx, dy = cx - (x0 + x1) / 2, cy - (y0 + y1) / 2
                distance = math.hypot(dx, dy)
                if best_area is None or distance < best_area:
                    best, best_area = index, distance
            if best is None or (best_area or 1) > 0.25:
                continue
        key = "doors" if kind == "door" else "windows"
        rooms[best][key] += 1


def program_from_reading(reading: dict, image_w: int, image_h: int, width_m: float | None) -> dict:
    aspect = reading.get("plot_aspect")
    try:
        aspect = float(aspect)
    except (TypeError, ValueError):
        aspect = image_w / max(1, image_h)
    aspect = min(max(aspect, 0.4), 3.0)

    width = _scale_hint(width_m) or _scale_hint(reading.get("plot_width_m"))
    if not width:
        width = 12.0
    width = min(max(width, 6.0), 30.0)
    depth = min(max(width / aspect, 6.0), 30.0)

    # One coordinate space per reading: pixels, plot metres, or already 0..1.
    raw_boxes = [
        r.get("bbox") or r.get("box")
        for r in (reading.get("rooms") or [])
        if isinstance(r, dict) and isinstance(r.get("bbox") or r.get("box"), (list, tuple))
    ]
    unit = _detect_unit([v for box in raw_boxes for v in box if isinstance(v, (int, float))], image_w, image_h, width)

    rooms = []
    seen_boxes: set[tuple] = set()
    for raw in reading.get("rooms") or []:
        if not isinstance(raw, dict):
            continue
        bbox = _norm_bbox(raw.get("bbox") or raw.get("box"), image_w, image_h, unit, width, depth)
        if bbox is None:
            continue
        name = str(raw.get("name") or raw.get("label") or "Room").strip()
        # A vision model that loops re-emits the same room; drop only a repeat
        # of the same name in the same place. Different rooms that landed on
        # one shared box (small models copy coordinates) are kept, otherwise
        # the plan silently loses rooms.
        key = (tuple(round(v, 2) for v in bbox), name.lower())
        if key in seen_boxes:
            continue
        seen_boxes.add(key)
        x0, y0, x1, y1 = bbox
        room_type = normalise_type(raw.get("type"), name)
        area = max((x1 - x0) * (y1 - y0), 0.01)
        weight = min(max(area * 11.0, 0.8), 6.0)
        rooms.append(
            {
                "name": name,
                "type": room_type,
                "weight": round(weight, 2),
                "zone": _zone_for(x0, y0, x1, y1),
                "bbox": [round(x0, 4), round(y0, 4), round(x1, 4), round(y1, 4)],
                "windows": int(raw.get("windows") or 0),
                "doors": int(raw.get("doors") or 0),
            }
        )
    if not rooms:
        raise VisionError("the vision model did not find any rooms in the image")

    rooms = rooms[:16]
    _count_openings(reading, rooms, unit, image_w, image_h, width, depth)
    entrance = str(reading.get("entrance") or "").strip()
    if not entrance:
        for room in rooms:
            if room["type"] == "hall":
                entrance = room["name"]
                break
        else:
            entrance = rooms[0]["name"]

    return {
        "title": str(reading.get("title") or "Plan from image").strip(),
        "summary": str(reading.get("notes") or "").strip(),
        "plot": {"width_m": round(width, 2), "depth_m": round(depth, 2)},
        "rooms": rooms,
        "entrance": entrance,
        "notes": str(reading.get("notes") or "").strip(),
    }


def plan_from_image(
    data: bytes,
    filename: str = "",
    width_m: float | None = None,
    provider=None,
) -> dict:
    png, image_w, image_h = image_to_png(data, filename)
    provider = provider or get_provider()
    if provider is None or not provider.available():
        raise VisionError("no GenAI vision provider is reachable; start Ollama or set OPENAI_API_KEY")

    image_b64 = base64.b64encode(png).decode("ascii")
    hint = ""
    if width_m:
        hint = f"\nThe user says the plot is {width_m:.1f} m wide; use that scale."
    base_user = f"Read this floor plan and return the JSON room program.{hint}"

    reading = None
    program = None
    last_error = None
    for attempt in range(2):
        user = base_user
        if attempt:
            user += (
                "\nThe previous attempt had no usable rooms. Return every enclosed "
                "room exactly once with a valid normalized [x0, y0, x1, y1] bbox."
            )
        try:
            reading = provider.vision_json(VISION_PROMPT, user, image_b64)
            program = program_from_reading(reading, image_w, image_h, width_m)
            break
        except (GenAIError, VisionError) as exc:
            last_error = exc
    if program is None:
        raise VisionError(f"vision model failed after 2 attempts: {last_error}")

    program = normalise_program(program, "", 0)
    plan = program_to_layout(program, new_plan_id(program["title"]), 0)
    report = validate(plan)
    if not report["ok"]:
        report = validate(plan, repair=True)
    plan["validation"] = report
    plan["source"] = f"vlm:{provider.name}:{getattr(provider, 'vision_model', '')}"
    plan["image_size"] = [image_w, image_h]

    names = ", ".join(r.get("name", "Room") for r in plan["rooms"])
    message = (
        f"I read {len(plan['rooms'])} rooms from the plan ({names}) and rebuilt them as a "
        f"{program['plot']['width_m']:.1f} × {program['plot']['depth_m']:.1f} m layout. "
        + ("The geometry passed validation." if report["ok"] else "Some geometry warnings remain.")
    )
    return {
        "plan": plan,
        "message": message,
        "provider": f"vlm:{provider.name}",
        "warnings": [],
        "program": program,
        "reading": reading,
        "prompt_version": VISION_PROMPT_VERSION,
    }
