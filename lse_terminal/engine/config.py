"""Local terminal configuration: ~/.config/lse-terminal/config.json.

Env vars win over the file so power users and CI never need the file at all.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from lse_terminal.textfiles import read_text as _read_text


def config_dir() -> Path:
    override = os.environ.get("LSE_TERMINAL_CONFIG_DIR")
    return Path(override).expanduser() if override else Path("~/.config/lse-terminal").expanduser()


def load() -> dict:
    path = config_dir() / "config.json"
    try:
        return json.loads(_read_text(path))
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def save(cfg: dict) -> None:
    d = config_dir()
    d.mkdir(parents=True, exist_ok=True)
    path = d / "config.json"
    path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    # The config can hold the API key; keep it out of other local users' reach.
    os.chmod(path, 0o600)


def get_lse_api_key() -> str | None:
    return os.environ.get("LSE_API_KEY") or load().get("lse_api_key") or None


def set_lse_api_key(key: str, *, verified: bool = True) -> None:
    cfg = load()
    cfg["lse_api_key"] = key.strip()
    if verified:
        cfg.pop("lse_key_verified", None)
    else:
        cfg["lse_key_verified"] = False
    save(cfg)

