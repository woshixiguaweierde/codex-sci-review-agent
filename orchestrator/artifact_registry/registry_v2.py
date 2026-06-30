"""
Artifact Registry v2 — 增强版。

新增 V4 模式:
  - SHA-256 校验和 (每个注册文件自动计算)
  - 自动版本递增 + supersede 标记
  - 路径安全检测 (禁止跑出 run root)
  - 全局 artifact_id 模式: {run_id}::{stage}::{producer}::{basename}::v{version}
"""

import hashlib
import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Any

import jsonschema


class ArtifactRegistryV2:
    """增强版产物注册表 — 校验和、版本化、安全检测。"""

    def __init__(self, artifacts_root: Path, schemas_dir: Path):
        self.root = Path(artifacts_root).resolve()
        self.schemas_dir = Path(schemas_dir).resolve()
        self._manifest: dict[str, dict] = {}
        self._history: dict[str, list[dict]] = {}
        self._version_index: dict[str, int] = {}

    # ---- security ----

    def _ensure_inside_root(self, path: Path) -> Path:
        resolved = path.resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError:
            raise ValueError(f"Artifact path escapes run root: {path}")
        return resolved

    def _ensure_run_dir(self, run_id: str, stage: str) -> Path:
        d = self.root / f"run-{run_id}" / stage
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _next_version(self, run_id: str, stage: str, name: str) -> int:
        key = f"{run_id}/{stage}/{name}"
        current = self._version_index.get(key)
        if current is None:
            current = self._latest_existing_version(run_id, stage, name)
        v = current + 1
        self._version_index[key] = v
        return v

    def _latest_existing_version(self, run_id: str, stage: str, name: str) -> int:
        stage_dir = self.root / f"run-{run_id}" / stage
        if not stage_dir.exists():
            return 0
        base, ext = (name.rsplit(".", 1) + ["", ""])[:2]
        pattern = f"{base}.v*.{ext}" if ext else f"{name}.v*"
        versions = []
        for path in stage_dir.glob(pattern):
            match = re.search(r"\.v(\d+)(?:\.|$)", path.name)
            if match:
                versions.append(int(match.group(1)))
        return max(versions, default=0)

    def _compute_checksum(self, path: Path) -> str:
        if path.is_dir():
            children = sorted(str(p.relative_to(path)) for p in path.rglob("*") if p.is_file())
            payload = "dir:" + ";".join(children)
            return hashlib.sha256(payload.encode()).hexdigest()[:16]
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]

    # ---- register ----

    def register(
        self,
        run_id: str,
        stage: str,
        artifact_name: str,
        content: Any,
        schema_name: Optional[str] = None,
        producer: str = "unknown",
        metadata: Optional[dict] = None,
    ) -> Path:
        """注册产物，返回写入路径。自动版本递增、计算校验和、记录依赖。"""
        stage_dir = self._ensure_run_dir(run_id, stage)
        version = self._next_version(run_id, stage, artifact_name)

        # Build path with version
        base, ext = (artifact_name.rsplit(".", 1) + ["", ""])[:2]
        if ext:
            versioned_name = f"{base}.v{version}.{ext}"
        else:
            versioned_name = f"{artifact_name}.v{version}"
        path = stage_dir / versioned_name

        # Schema validation
        if schema_name and isinstance(content, (dict, list)):
            schema_path = self.schemas_dir / schema_name
            if schema_path.exists():
                schema = json.loads(schema_path.read_text(encoding="utf-8"))
                jsonschema.validate(content, schema)

        # Write
        if artifact_name.endswith(".json") and isinstance(content, (dict, list)):
            path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        elif isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_text(str(content), encoding="utf-8")

        path = self._ensure_inside_root(path)
        checksum = self._compute_checksum(path)

        # Build artifact_id
        artifact_id = f"{run_id}::{stage}::{producer}::{artifact_name}::v{version}"

        # Track in manifest; supersede previous version
        prev_key = f"{run_id}/{stage}/{artifact_name}"
        history = self._history.setdefault(prev_key, [])
        if prev_key in self._manifest:
            previous = dict(self._manifest[prev_key])
            previous["status"] = "superseded"
            if history and history[-1].get("version") == previous["version"]:
                history[-1] = previous
            else:
                history.append(previous)

        entry = {
            "artifact_id": artifact_id,
            "path": str(path),
            "checksum": checksum,
            "schema": schema_name,
            "producer": producer,
            "stage": stage,
            "version": version,
            "status": "current",
            "metadata": metadata or {},
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }
        self._manifest[prev_key] = entry
        history.append(dict(entry))

        # Also write a stable symlink (no version suffix) pointing to latest
        stable_path = stage_dir / artifact_name
        if stable_path.exists() or stable_path.is_symlink():
            if stable_path.is_dir() and not stable_path.is_symlink():
                shutil.rmtree(stable_path)
            else:
                stable_path.unlink()
        stable_path.symlink_to(path.name)

        return path

    def register_file(self, run_id: str, stage: str, src_path: Path,
                      artifact_name: Optional[str] = None,
                      producer: str = "unknown") -> Path:
        """复制外部文件并按同一版本规则注册。"""
        src_path = Path(src_path).resolve()
        if not src_path.exists() or src_path.is_dir():
            raise ValueError(f"register_file expects an existing file: {src_path}")

        stage_dir = self._ensure_run_dir(run_id, stage)
        dest_name = artifact_name or src_path.name
        version = self._next_version(run_id, stage, dest_name)

        base, ext = (dest_name.rsplit(".", 1) + ["", ""])[:2]
        versioned_name = f"{base}.v{version}.{ext}" if ext else f"{dest_name}.v{version}"
        dest = stage_dir / versioned_name
        dest = self._ensure_inside_root(dest)
        shutil.copy2(src_path, dest)
        checksum = self._compute_checksum(dest)

        artifact_id = f"{run_id}::{stage}::{producer}::{dest_name}::v{version}"
        key = f"{run_id}/{stage}/{dest_name}"
        history = self._history.setdefault(key, [])
        if key in self._manifest:
            previous = dict(self._manifest[key])
            previous["status"] = "superseded"
            if history and history[-1].get("version") == previous["version"]:
                history[-1] = previous
            else:
                history.append(previous)

        entry = {
            "artifact_id": artifact_id,
            "path": str(dest),
            "checksum": checksum,
            "producer": producer,
            "stage": stage,
            "version": version,
            "status": "current",
            "source": str(src_path),
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }
        self._manifest[key] = entry
        history.append(dict(entry))

        stable_path = stage_dir / dest_name
        if stable_path.exists() or stable_path.is_symlink():
            if stable_path.is_dir() and not stable_path.is_symlink():
                shutil.rmtree(stable_path)
            else:
                stable_path.unlink()
        stable_path.symlink_to(dest.name)
        return dest

    # ---- query ----

    def get_path(self, run_id: str, stage: str, artifact_name: str) -> Optional[Path]:
        stage_dir = self.root / f"run-{run_id}" / stage
        # Try stable symlink first
        stable = stage_dir / artifact_name
        if stable.exists():
            return stable
        # Fallback: look in manifest
        key = f"{run_id}/{stage}/{artifact_name}"
        if key in self._manifest:
            return Path(self._manifest[key]["path"])
        return None

    def get_json(self, run_id: str, stage: str, artifact_name: str) -> Optional[Any]:
        path = self.get_path(run_id, stage, artifact_name)
        if path and path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return None

    def get_text(self, run_id: str, stage: str, artifact_name: str) -> Optional[str]:
        path = self.get_path(run_id, stage, artifact_name)
        if path and path.exists():
            return path.read_text(encoding="utf-8")
        return None

    def list_stage(self, run_id: str, stage: str) -> list[Path]:
        stage_dir = self.root / f"run-{run_id}" / stage
        if not stage_dir.exists():
            return []
        return sorted(p for p in stage_dir.iterdir() if not p.name.startswith("."))

    def verify_checksum(self, run_id: str, stage: str, artifact_name: str) -> dict:
        """验证一个产物的校验和。返回 {valid, recorded, actual}"""
        key = f"{run_id}/{stage}/{artifact_name}"
        entry = self._manifest.get(key)
        if not entry:
            return {"valid": False, "error": "Not in manifest"}
        path = Path(entry["path"])
        if not path.exists():
            return {"valid": False, "error": "File not on disk"}
        actual = self._compute_checksum(path)
        return {"valid": actual == entry["checksum"], "recorded": entry["checksum"], "actual": actual}

    def artifact_info(self, run_id: str, stage: str, artifact_name: str) -> Optional[dict]:
        key = f"{run_id}/{stage}/{artifact_name}"
        return self._manifest.get(key)

    def artifact_versions(self, run_id: str, stage: str, artifact_name: str) -> list[dict]:
        key = f"{run_id}/{stage}/{artifact_name}"
        return [dict(v) for v in self._history.get(key, [])]

    @property
    def manifest(self) -> dict:
        return dict(self._manifest)

    @property
    def version_index(self) -> dict:
        return dict(self._version_index)
