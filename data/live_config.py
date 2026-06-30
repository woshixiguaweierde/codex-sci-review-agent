"""
Live source configuration helpers.

Loads network credentials from environment variables or ignored local config
files. Callers should store only redacted status fields in artifacts.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def load_local_env(repo_root: Path = PROJECT_ROOT, filename: str = ".env") -> None:
    """Load simple KEY=VALUE lines from an ignored local env file."""
    path = repo_root / filename
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def load_zotero_credentials(repo_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    """Return Zotero credentials from env/local YAML without printing secrets."""
    load_local_env(repo_root)
    local = repo_root / "configs" / "zotero_credentials.local.yaml"
    data: dict[str, Any] = {}
    if local.exists():
        loaded = yaml.safe_load(local.read_text(encoding="utf-8")) or {}
        data.update(loaded.get("zotero", loaded))

    env_map = {
        "api_key": "ZOTERO_API_KEY",
        "library_id": "ZOTERO_LIBRARY_ID",
        "library_type": "ZOTERO_LIBRARY_TYPE",
        "user_id": "ZOTERO_USER_ID",
        "username": "ZOTERO_USERNAME",
    }
    for key, env_name in env_map.items():
        if os.getenv(env_name):
            data[key] = os.getenv(env_name)

    if not data.get("library_type"):
        data["library_type"] = "user"
    return data


def zotero_is_configured(credentials: dict[str, Any]) -> bool:
    return bool(credentials.get("api_key") and credentials.get("library_id"))


def redacted_zotero_status(credentials: dict[str, Any]) -> dict[str, Any]:
    return {
        "configured": zotero_is_configured(credentials),
        "library_type": credentials.get("library_type", "user"),
        "library_id_present": bool(credentials.get("library_id")),
        "api_key_present": bool(credentials.get("api_key")),
        "username_present": bool(credentials.get("username")),
    }


def load_download_policy(repo_root: Path = PROJECT_ROOT) -> dict[str, Any]:
    path = repo_root / "configs" / "download_policy.yaml"
    if not path.exists():
        return {}
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}
