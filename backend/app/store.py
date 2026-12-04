"""Tiny JSON-file store for generated plans."""

from __future__ import annotations

import copy
import json
import os
import threading
import time
from pathlib import Path

from .layout import plan_metrics


class PlanStore:
    def __init__(self, directory: str | Path):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.versions_dir = self.directory / ".versions"
        self.versions_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._cache: dict[str, dict] = {}
        for path in self.directory.glob("*.json"):
            try:
                self._cache[path.stem] = json.loads(path.read_text())
            except Exception:
                continue

    def save(self, plan: dict) -> dict:
        plan_id = plan["plan_id"]
        plan["updated_at"] = time.time()
        with self._lock:
            self._cache[plan_id] = plan
            target = self.directory / f"{plan_id}.json"
            tmp = target.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(plan, indent=2))
            os.replace(tmp, target)
        return plan

    def get(self, plan_id: str) -> dict | None:
        return self._cache.get(plan_id)

    def list(self) -> list[dict]:
        items = []
        for plan in self._cache.values():
            items.append(
                {
                    "plan_id": plan.get("plan_id"),
                    "title": plan.get("title") or plan.get("plan_id"),
                    "source": plan.get("source", "unknown"),
                    "updated_at": plan.get("updated_at", 0),
                    "metrics": plan_metrics(plan),
                }
            )
        items.sort(key=lambda item: item.get("updated_at", 0), reverse=True)
        return items

    def _version_dir(self, plan_id: str) -> Path:
        safe = "".join(ch for ch in plan_id if ch.isalnum() or ch in "-_")
        return self.versions_dir / safe

    def save_version(self, plan: dict, label: str = "Edit") -> dict | None:
        plan_id = plan.get("plan_id")
        if not plan_id:
            return None
        folder = self._version_dir(plan_id)
        folder.mkdir(parents=True, exist_ok=True)
        version_id = str(time.time_ns())
        while (folder / f"{version_id}.json").exists():
            version_id = str(int(version_id) + 1)
        meta = {"id": version_id, "label": (label or "Edit")[:120], "at": time.time()}
        snapshot = copy.deepcopy(plan)
        snapshot["_version"] = meta
        target = folder / f"{version_id}.json"
        tmp = target.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(snapshot, indent=2))
        os.replace(tmp, target)
        return meta

    def list_versions(self, plan_id: str) -> list[dict]:
        folder = self._version_dir(plan_id)
        if not folder.exists():
            return []
        items = []
        for path in folder.glob("*.json"):
            try:
                snapshot = json.loads(path.read_text())
                meta = snapshot.get("_version") or {}
                metrics = plan_metrics(snapshot)
            except Exception:
                continue
            items.append(
                {
                    "id": path.stem,
                    "label": meta.get("label", "Version"),
                    "at": meta.get("at", 0),
                    "title": snapshot.get("title") or plan_id,
                    "rooms": metrics.get("rooms", 0),
                    "area_m2": metrics.get("area_m2", 0),
                }
            )
        items.sort(key=lambda item: item.get("at", 0), reverse=True)
        return items

    def get_version(self, plan_id: str, version_id: str) -> dict | None:
        if not version_id.isdigit():
            return None
        path = self._version_dir(plan_id) / f"{version_id}.json"
        if not path.exists():
            return None
        try:
            snapshot = json.loads(path.read_text())
        except Exception:
            return None
        snapshot.pop("_version", None)
        return snapshot

    def delete(self, plan_id: str) -> bool:
        with self._lock:
            self._cache.pop(plan_id, None)
            target = self.directory / f"{plan_id}.json"
            if target.exists():
                target.unlink()
                return True
        return False
