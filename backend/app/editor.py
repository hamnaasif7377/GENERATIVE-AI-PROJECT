"""F6: edit the current plan from a chat instruction."""

from __future__ import annotations

import copy
import re

from .genai import GenAIError, get_provider
from .layout import normalise_type, polygon_area, room_label, scale_of, wall_length
from .packing import build_walls, place_openings
from .validator import wall_adjacent_rooms

MIN_ROOM_M2 = 1.5
MIN_ROOM_DIM = 0.6

EDIT_SYSTEM = """You are Plan2Walk's edit agent. Convert one user request into one JSON edit operation.
Return ONLY a JSON object, never prose. Allowed operations:

{"operation":"rename_room","room":"Bedroom 1","name":"Master bedroom"}
{"operation":"add_opening","room":"Bedroom 1","kind":"door"|"window"}
{"operation":"move_opening","room":"Bedroom 1","kind":"door"|"window","direction":"left"|"right"|"center"|"corner","amount_m":0.3}
{"operation":"resize_opening","room":"Bedroom 1","kind":"door"|"window","amount_m":0.2}
{"operation":"delete_opening","room":"Bedroom 1","kind":"door"|"window"}
{"operation":"resize_room","room":"Bedroom 1","direction":"bigger"|"smaller","amount_m":0.5}
{"operation":"undo"}

Rules:
- Choose an existing room name from the plan.
- Use resize_room only for requests about a room's size.
- Use resize_opening only for requests about a door or window width.
- If the request is unclear, return {"operation":"unknown"}.
"""


class EditError(ValueError):
    pass


def looks_like_new_plan(message: str) -> bool:
    text = (message or "").lower()
    phrases = (
        "new plan",
        "start over",
        "from scratch",
        "another option",
        "different plan",
        "generate a new",
        "create a new",
        "redesign the whole",
    )
    return any(phrase in text for phrase in phrases)


def is_undo(message: str) -> bool:
    return bool(re.search(r"\b(undo|revert|go back)\b", (message or "").lower()))


def _amount_m(text: str, default: float) -> float:
    match = re.search(r"(\d+(?:\.\d+)?)\s*(m|metres?|meters?|cm|ft|feet)\b", text.lower())
    if not match:
        return default
    value = float(match.group(1))
    unit = match.group(2)
    if unit == "cm":
        value /= 100.0
    elif unit in ("ft", "feet"):
        value *= 0.3048
    return value


def _room_candidates(plan: dict) -> list[tuple[str, int]]:
    candidates: list[tuple[str, int]] = []
    for room in plan.get("rooms", []):
        rid = room.get("id")
        name = (room.get("name") or "").strip().lower()
        label = room_label(room).strip().lower()
        rtype = (room.get("type") or "").replace("_", " ").strip().lower()
        for value in (name, label, rtype):
            if value:
                candidates.append((value, rid))
    return candidates


def _room_query_from_text(plan: dict, text: str) -> int | None:
    text = (text or "").lower()
    matches = [(len(value), rid) for value, rid in _room_candidates(plan) if value in text]
    if not matches:
        return None
    matches.sort(key=lambda item: item[0], reverse=True)
    return matches[0][1]


def _resolve_room(plan: dict, query) -> dict:
    if isinstance(query, int):
        for room in plan.get("rooms", []):
            if room.get("id") == query:
                return room
    text = str(query or "").strip().lower()
    if text:
        exact = [room for room in plan.get("rooms", []) if (room.get("name") or "").lower() == text]
        if exact:
            return exact[0]
        partial = [
            room
            for room in plan.get("rooms", [])
            if text in (room.get("name") or "").lower()
            or text in (room.get("type") or "").replace("_", " ").lower()
        ]
        if partial:
            return partial[0]
        rid = _room_query_from_text(plan, text)
        if rid is not None:
            for room in plan.get("rooms", []):
                if room.get("id") == rid:
                    return room
    raise EditError("I could not tell which room you mean. Use the room name, for example 'Bedroom 1'.")


def _room_walls(plan: dict, room_id: int) -> list[tuple[dict, int | None, int | None]]:
    found = []
    for wall in plan.get("walls", []):
        left, right = wall_adjacent_rooms(plan, wall)
        if room_id in (left, right):
            found.append((wall, left, right))
    return found


def _choose_wall(plan: dict, room_id: int, kind: str) -> dict:
    candidates = _room_walls(plan, room_id)
    if kind == "window":
        preferred = [item for item in candidates if item[0].get("cls") == "exterior" or None in item[1:]]
    else:
        preferred = [
            item
            for item in candidates
            if item[0].get("cls") == "interior" and item[1] is not None and item[2] is not None
        ]
        if not preferred:
            preferred = candidates
    if not preferred:
        raise EditError(f"{room_label(_resolve_room(plan, room_id))} has no wall for a {kind}.")
    return max(preferred, key=lambda item: wall_length(plan, item[0]))[0]


def _find_opening(plan: dict, room: dict, kind: str) -> tuple[dict, dict]:
    walls = {wall["id"]: wall for wall in plan.get("walls", [])}
    for wall, _left, _right in _room_walls(plan, room.get("id")):
        for opening in plan.get("openings", []):
            if opening.get("wall") == wall.get("id") and opening.get("kind") == kind:
                return opening, walls[wall["id"]]
    raise EditError(f"{room_label(room)} has no {kind} to edit.")


def _find_free_offset(length_units: float, width_units: float, used: list[tuple[float, float]]) -> float | None:
    low = 0.02
    high = max(low, length_units - width_units - 0.02)

    def free(start: float) -> bool:
        end = start + width_units
        return all(end <= a - 0.02 or start >= b + 0.02 for a, b in used)

    preferred = (length_units - width_units) / 2
    if free(preferred):
        return preferred
    steps = max(1, int((high - low) / 0.05))
    for i in range(steps + 1):
        for start in (preferred + i * 0.05, preferred - i * 0.05):
            if low <= start <= high and free(start):
                return start
    return None


def _add_opening(plan: dict, room: dict, kind: str) -> dict:
    wall = _choose_wall(plan, room.get("id"), kind)
    scale = scale_of(plan)
    length_units = wall_length(plan, wall) / scale
    width_m = 0.9 if kind == "door" else 1.2
    width_units = min(max(width_m / scale, 0.4 / scale), max(length_units * 0.8, 0.5 / scale))
    used = [
        (float(o.get("offset") or 0), float(o.get("offset") or 0) + float(o.get("width") or 0))
        for o in plan.get("openings", [])
        if o.get("wall") == wall.get("id")
    ]
    offset = _find_free_offset(length_units, width_units, used)
    if offset is None:
        raise EditError(f"There is no free space on that wall for another {kind}.")
    opening = {
        "id": max([o.get("id", -1) for o in plan.get("openings", [])] + [-1]) + 1,
        "kind": kind,
        "wall": wall["id"],
        "offset": round(offset, 4),
        "width": round(width_units, 4),
        "sill": 0.0 if kind == "door" else 0.9,
        "height": 2.05 if kind == "door" else 1.2,
    }
    plan.setdefault("openings", []).append(opening)
    return opening


def _rects_from_plan(plan: dict) -> list[dict] | None:
    rects = []
    for room in plan.get("rooms", []):
        polygon = room.get("polygon") or []
        if len(polygon) != 4:
            return None
        xs = sorted({round(float(p[0]), 4) for p in polygon})
        ys = sorted({round(float(p[1]), 4) for p in polygon})
        if len(xs) != 2 or len(ys) != 2:
            return None
        rects.append({"x": xs[0], "y": ys[0], "w": xs[1] - xs[0], "h": ys[1] - ys[0]})
    return rects


def _rebuild_from_rects(plan: dict, rects: list[dict]) -> None:
    width = float(plan["plot"]["width_m"])
    depth = float(plan["plot"]["depth_m"])
    walls, vertices = build_walls(rects, width, depth)

    program = dict(plan.get("program") or {})
    old_program_rooms = program.get("rooms") or []
    program_rooms = []
    for index, (room, rect) in enumerate(zip(plan.get("rooms", []), rects)):
        polygon = [
            [round(rect["x"], 3), round(rect["y"], 3)],
            [round(rect["x"] + rect["w"], 3), round(rect["y"], 3)],
            [round(rect["x"] + rect["w"], 3), round(rect["y"] + rect["h"], 3)],
            [round(rect["x"], 3), round(rect["y"] + rect["h"], 3)],
        ]
        room["polygon"] = polygon
        room["area_m2"] = round(polygon_area(polygon), 2)
        old_room = old_program_rooms[index] if index < len(old_program_rooms) else {}
        program_rooms.append(
            {
                "name": room.get("name"),
                "type": room.get("type"),
                "weight": max(room.get("area_m2", 1.0), 0.6),
                "zone": old_room.get("zone", ""),
                "windows": int(room.get("windows") or 0),
                "doors": int(room.get("doors") or 1),
            }
        )

    program["rooms"] = program_rooms
    program["plot"] = plan["plot"]
    if not program.get("entrance"):
        program["entrance"] = plan.get("rooms", [{}])[0].get("name", "")
    plan["program"] = program
    plan["vertices"] = vertices
    plan["walls"] = walls
    plan["openings"] = place_openings(plan, program, walls, vertices)


def _resize_room(plan: dict, room: dict, bigger: bool, amount_m: float) -> str:
    if plan.get("units") != "m":
        raise EditError("Room resizing currently works on generated or imported metre plans.")
    rects = _rects_from_plan(plan)
    if rects is None:
        raise EditError("Room resizing currently needs rectangular rooms.")

    target_id = room.get("id")
    target_index = next((i for i, r in enumerate(plan["rooms"]) if r.get("id") == target_id), None)
    if target_index is None:
        raise EditError("I could not find that room in the current plan.")
    target = rects[target_index]

    candidates = []
    for index, other in enumerate(rects):
        if index == target_index:
            continue
        overlap_y = min(target["y"] + target["h"], other["y"] + other["h"]) - max(target["y"], other["y"])
        overlap_x = min(target["x"] + target["w"], other["x"] + other["w"]) - max(target["x"], other["x"])
        if (
            abs(target["x"] + target["w"] - other["x"]) < 0.02
            and overlap_y >= target["h"] - 0.02
        ):
            candidates.append((overlap_y, index, "left"))
        elif (
            abs(other["x"] + other["w"] - target["x"]) < 0.02
            and overlap_y >= target["h"] - 0.02
        ):
            candidates.append((overlap_y, index, "right"))
        elif (
            abs(target["y"] + target["h"] - other["y"]) < 0.02
            and overlap_x >= target["w"] - 0.02
        ):
            candidates.append((overlap_x, index, "top"))
        elif (
            abs(other["y"] + other["h"] - target["y"]) < 0.02
            and overlap_x >= target["w"] - 0.02
        ):
            candidates.append((overlap_x, index, "bottom"))
    if not candidates:
        raise EditError(f"{room_label(room)} has no neighbouring room to take space from.")

    candidates.sort(reverse=True)
    for _overlap, neighbor_index, side in candidates:
        trial = copy.deepcopy(rects)
        trial_target = trial[target_index]
        trial_neighbor = trial[neighbor_index]
        delta = min(max(amount_m, 0.2), 1.5)
        if side in ("left", "right"):
            min_neighbor = max(MIN_ROOM_DIM, MIN_ROOM_M2 / max(trial_neighbor["h"], MIN_ROOM_DIM))
            limit = trial_neighbor["w"] - min_neighbor if bigger else trial_target["w"] - MIN_ROOM_DIM
        else:
            min_neighbor = max(MIN_ROOM_DIM, MIN_ROOM_M2 / max(trial_neighbor["w"], MIN_ROOM_DIM))
            limit = trial_neighbor["h"] - min_neighbor if bigger else trial_target["h"] - MIN_ROOM_DIM
        delta = min(delta, max(0.0, limit))
        if delta < 0.05:
            continue
        signed = delta if bigger else -delta

        if side == "left":
            trial_target["w"] += signed
            trial_neighbor["x"] += signed
            trial_neighbor["w"] -= signed
        elif side == "right":
            trial_target["x"] -= signed
            trial_target["w"] += signed
            trial_neighbor["w"] -= signed
        elif side == "top":
            trial_target["h"] += signed
            trial_neighbor["y"] += signed
            trial_neighbor["h"] -= signed
        else:
            trial_target["y"] -= signed
            trial_target["h"] += signed
            trial_neighbor["h"] -= signed

        if (
            trial_target["w"] < MIN_ROOM_DIM
            or trial_target["h"] < MIN_ROOM_DIM
            or trial_target["w"] * trial_target["h"] < MIN_ROOM_M2
            or trial_neighbor["w"] < MIN_ROOM_DIM
            or trial_neighbor["h"] < MIN_ROOM_DIM
            or trial_neighbor["w"] * trial_neighbor["h"] < MIN_ROOM_M2
        ):
            continue
        _rebuild_from_rects(plan, trial)
        other_room = plan["rooms"][neighbor_index]
        verb = "bigger" if bigger else "smaller"
        return f"Made {room_label(room)} {verb} by adjusting the shared wall with {room_label(other_room)}."

    raise EditError(f"There is not enough space next to {room_label(room)} to resize it.")


def _apply(plan: dict, operation: dict) -> str:
    op = str(operation.get("operation") or "").lower()
    if op == "undo":
        return "undo"

    if op == "rename_room":
        room = _resolve_room(plan, operation.get("room"))
        name = str(operation.get("name") or "").strip()
        if not name:
            raise EditError("Tell me the new room name.")
        old = room_label(room)
        room["name"] = name[:80]
        room["type"] = normalise_type(room.get("type"), name)
        return f'Renamed "{old}" to "{room["name"]}".'

    if op == "add_opening":
        kind = "door" if operation.get("kind") == "door" else "window"
        room = _resolve_room(plan, operation.get("room"))
        _add_opening(plan, room, kind)
        return f"Added a {kind} to {room_label(room)}."

    if op == "delete_opening":
        kind = "door" if operation.get("kind") == "door" else "window"
        room = _resolve_room(plan, operation.get("room"))
        opening, _wall = _find_opening(plan, room, kind)
        plan["openings"] = [item for item in plan.get("openings", []) if item is not opening]
        return f"Removed a {kind} from {room_label(room)}."

    if op == "move_opening":
        kind = "door" if operation.get("kind") == "door" else "window"
        room = _resolve_room(plan, operation.get("room"))
        opening, wall = _find_opening(plan, room, kind)
        scale = scale_of(plan)
        length = wall_length(plan, wall) / scale
        width = float(opening.get("width") or 0)
        amount = float(operation.get("amount_m") or 0.3) / scale
        direction = str(operation.get("direction") or "").lower()
        current = float(opening.get("offset") or 0)
        if direction in ("left", "start"):
            offset = current - amount
        elif direction in ("right", "end"):
            offset = current + amount
        elif direction == "center":
            offset = (length - width) / 2
        elif direction == "corner":
            offset = 0.02 if current < (length - width) / 2 else length - width - 0.02
        else:
            offset = current + amount
        opening["offset"] = round(min(max(offset, 0.02), max(0.02, length - width - 0.02)), 4)
        return f"Moved the {kind} in {room_label(room)}."

    if op == "resize_opening":
        kind = "door" if operation.get("kind") == "door" else "window"
        room = _resolve_room(plan, operation.get("room"))
        opening, wall = _find_opening(plan, room, kind)
        scale = scale_of(plan)
        length = wall_length(plan, wall) / scale
        current = float(opening.get("width") or 0) * scale
        delta = float(operation.get("amount_m") or 0.2)
        width_m = current + delta
        min_width = 0.55 if kind == "door" else 0.4
        width_m = min(max(width_m, min_width), max(min_width, length * 0.8))
        opening["width"] = round(width_m / scale, 4)
        opening["offset"] = round(
            min(float(opening.get("offset") or 0), max(0.02, length - width_m / scale - 0.02)),
            4,
        )
        return f"Resized the {kind} in {room_label(room)}."

    if op == "resize_room":
        room = _resolve_room(plan, operation.get("room"))
        bigger = str(operation.get("direction") or "bigger").lower() != "smaller"
        return _resize_room(plan, room, bigger, float(operation.get("amount_m") or 0.5))

    raise EditError("I could not understand that edit. Try: 'make Bedroom 1 bigger', 'add a window to the kitchen', or 'rename the hall to lobby'.")


def _parse_rules(text: str, plan: dict) -> dict | None:
    lower = text.lower()
    if is_undo(lower):
        return {"operation": "undo"}

    match = re.search(r"\brename\s+(?:the\s+)?(.+?)\s+(?:to|as)\s+(.+)$", text, re.IGNORECASE)
    if not match:
        match = re.search(r"\bchange\s+(?:the\s+)?(.+?)\s+name\s+to\s+(.+)$", text, re.IGNORECASE)
    if match:
        return {"operation": "rename_room", "room": match.group(1).strip(), "name": match.group(2).strip()}

    has_door = "door" in lower
    has_window = "window" in lower
    if has_door or has_window:
        kind = "door" if has_door else "window"
        room = _room_query_from_text(plan, lower)
        if re.search(r"\b(remove|delete)\b", lower):
            return {"operation": "delete_opening", "room": room, "kind": kind}
        if re.search(r"\b(add|put|place|install)\b", lower):
            return {"operation": "add_opening", "room": room, "kind": kind}
        if re.search(r"\b(wider|narrower|bigger|smaller|increase|decrease|resize)\b", lower):
            delta = _amount_m(lower, 0.2)
            if re.search(r"\b(narrower|smaller|decrease)\b", lower):
                delta = -abs(delta)
            return {"operation": "resize_opening", "room": room, "kind": kind, "amount_m": delta}
        if re.search(r"\b(move|shift|slide)\b", lower):
            direction = "corner" if "corner" in lower else "center" if "center" in lower else "right"
            if "left" in lower:
                direction = "left"
            elif "right" in lower:
                direction = "right"
            return {
                "operation": "move_opening",
                "room": room,
                "kind": kind,
                "direction": direction,
                "amount_m": _amount_m(lower, 0.3),
            }

    if re.search(r"\b(bigger|larger|smaller|increase|decrease|expand|shrink|grow|widen|reduce|resize)\b", lower):
        room = _room_query_from_text(plan, lower)
        if room is not None:
            bigger = not re.search(r"\b(smaller|decrease|shrink|reduce|narrow)\b", lower)
            return {"operation": "resize_room", "room": room, "direction": "bigger" if bigger else "smaller", "amount_m": _amount_m(lower, 0.5)}

    return None


def _plan_summary(plan: dict) -> str:
    rooms = []
    for room in plan.get("rooms", []):
        rooms.append(f"- {room.get('name')} ({room.get('type')}) {room.get('area_m2', '?')} m2")
    openings = [
        f"- {opening.get('kind')} on wall {opening.get('wall')}"
        for opening in plan.get("openings", [])
    ]
    return "Rooms:\n" + "\n".join(rooms) + "\nOpenings:\n" + "\n".join(openings)


def _parse_with_model(provider, plan: dict, message: str) -> dict | None:
    try:
        data = provider.chat_json(
            EDIT_SYSTEM,
            f"Current plan:\n{_plan_summary(plan)}\n\nRequest: {message}",
            temperature=0.1,
        )
    except GenAIError:
        return None
    if not isinstance(data, dict) or str(data.get("operation") or "").lower() == "unknown":
        return None
    return data


def edit_plan(plan: dict, message: str, provider=None) -> dict:
    text = (message or "").strip()
    if not text:
        raise EditError("Tell me what you want to change.")

    operation = _parse_rules(text, plan)
    used = "rules"
    if operation is None:
        provider = provider or get_provider()
        if provider is not None and provider.available():
            operation = _parse_with_model(provider, plan, text)
            used = provider.name
    if operation is None:
        raise EditError(
            "I could not understand that edit. Try: 'make Bedroom 1 bigger', "
            "'add a window to the kitchen', or 'rename the hall to lobby'."
        )

    if str(operation.get("operation") or "").lower() == "undo":
        return {"plan": plan, "message": "undo", "provider": used, "warnings": [], "operation": operation}

    working = copy.deepcopy(plan)
    try:
        message_out = _apply(working, operation)
    except EditError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise EditError(f"That edit could not be applied: {exc}") from exc

    report = validate_edit(working)
    if not report["ok"]:
        raise EditError(_edit_error_message(report))
    working["validation"] = report
    return {
        "plan": working,
        "message": message_out,
        "provider": used,
        "warnings": [],
        "operation": operation,
    }


def validate_edit(plan: dict) -> dict:
    from .validator import validate

    report = validate(plan)
    if report["ok"]:
        return report
    repaired = validate(plan, repair=True)
    if repaired["ok"]:
        return repaired
    return repaired


def _edit_error_message(report: dict) -> str:
    errors = report.get("errors") or []
    if not errors:
        return "That edit would make the layout invalid."
    first = errors[0]
    return f"That edit would break the plan: {first.get('message') or first.get('code')}."
