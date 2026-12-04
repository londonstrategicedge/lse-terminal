"""A local chart link identifies an immutable snapshot in this terminal profile."""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import re
import tempfile


def save(folder: Path, layout: dict, specs: list[dict]) -> str:
    def text(value, limit):
        if not isinstance(value, str) or not value.strip() or len(value) > limit or not value.isprintable():
            raise ValueError("Invalid chart layout.")
        return value

    if not isinstance(layout, dict) or not isinstance(layout.get("shell"), dict):
        raise ValueError("A chart layout is required.")
    shell = layout["shell"]
    rows = shell.get("indicators")
    if not isinstance(rows, list) or len(rows) > 128:
        raise ValueError("Invalid saved indicator list.")
    available = {item["name"]: item for item in specs}
    studies = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid saved indicator.")
        name = text(row.get("name"), 192)
        if name not in available:
            raise ValueError(f"The indicator {name} is no longer installed.")
        params = row.get("params", {})
        if not isinstance(params, dict) or len(params) > 96:
            raise ValueError("Invalid indicator settings.")
        for key, value in params.items():
            text(key, 96)
            if isinstance(value, str):
                if len(value) > 1024:
                    raise ValueError("Invalid indicator setting.")
            elif not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Invalid indicator setting.")
        study = {"name": name, "params": params}
        kind = available[name].get("kind")
        if kind in ("pine", "chart-python"):
            # Only the locally installed source can become part of a link.
            study["source"] = available[name]["source"]
            if kind == "chart-python":
                study["language"] = "python"
        studies.append(study)
    snapshot = {"provider": text(shell.get("provider"), 96), "symbol": text(layout.get("symbol"), 192),
                "timeframe": text(layout.get("timeframe"), 12), "chartType": text(shell.get("chart_type"), 40),
                "studies": studies}
    data = json.dumps(snapshot, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    key = hashlib.sha256(data).hexdigest()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = folder / (key + ".json")
    if not dest.exists():
        with tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False) as tmp:
            try:
                tmp.write(data)
                tmp.close()
                os.replace(tmp.name, dest)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
    return key


def read(folder: Path, key: str) -> dict:
    if not re.fullmatch(r"[a-f0-9]{64}", key):
        raise FileNotFoundError
    return json.loads((folder / (key + ".json")).read_bytes())


def restore(folder: Path, key: str, specs: list[dict], keep_script, keep_python=None) -> dict:
    snapshot = read(folder, key)
    installed = {item["name"]: item for item in specs}
    for study in snapshot["studies"]:
        if "source" not in study and study["name"] not in installed:
            raise ValueError(f"Install the saved indicator {study['name']} to open this chart.")
    active = []
    for study in snapshot["studies"]:
        name = study["name"]
        if "source" in study and installed.get(name, {}).get("source") != study["source"]:
            # This source came from the installed indicator when the user saved the link.
            if study.get("language") == "python":
                if keep_python is None:
                    raise ValueError("The Python chart study could not be restored.")
                name = keep_python(study["source"])["name"]
            else:
                name = keep_script(study["source"])["name"]
        active.append({"name": name, "params": study["params"]})
    return {**snapshot, "studies": active}
