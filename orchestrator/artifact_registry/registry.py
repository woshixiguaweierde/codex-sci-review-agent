"""
Artifact Registry — 管理跨 skill 产物的版本化存储、查询和校验。

职责：
1. 注册每个 skill 的输出产物（按 run_id + stage 组织）
2. 提供消费者 skill 查询上游产物的接口
3. 强制 schema 校验（写入前校验、读取时可选校验）
4. 防止覆盖已有产物（version incrementally）
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Any

import jsonschema


class ArtifactRegistry:
    """中央产物注册表。"""

    def __init__(self, artifacts_root: Path, schemas_dir: Path):
        self.root = Path(artifacts_root)
        self.schemas_dir = Path(schemas_dir)
        self._manifest: dict[str, dict] = {}

    # --- run / stage path helpers ---

    def _ensure_run_dir(self, run_id: str, stage: str) -> Path:
        d = self.root / f"run-{run_id}" / stage
        d.mkdir(parents=True, exist_ok=True)
        return d

    # --- register ---

    def register(
        self,
        run_id: str,
        stage: str,
        artifact_name: str,
        content: Any,
        schema_name: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> Path:
        """注册一个产物，可选 schema 校验。写入前检查是否已存在。"""
        stage_dir = self._ensure_run_dir(run_id, stage)
        path = self._resolve_path(stage_dir, artifact_name)

        if path.exists():
            # version incrementally — never overwrite
            base = path.stem
            ext = path.suffix
            counter = 1
            while path.exists():
                path = stage_dir / f"{base}.v{counter}{ext}"
                counter += 1

        # schema validation before write
        if schema_name:
            schema = self._load_schema(schema_name)
            jsonschema.validate(content, schema)

        # write
        if artifact_name.endswith(".json"):
            path.write_text(json.dumps(content, ensure_ascii=False, indent=2), encoding="utf-8")
        elif isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_text(str(content), encoding="utf-8")

        # track
        self._manifest[f"{run_id}/{stage}/{artifact_name}"] = {
            "path": str(path),
            "schema": schema_name,
            "metadata": metadata or {},
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }

        return path

    def register_file(self, run_id: str, stage: str, src_path: Path, artifact_name: Optional[str] = None) -> Path:
        """复制一个文件到 artifact 目录并注册。"""
        stage_dir = self._ensure_run_dir(run_id, stage)
        dest_name = artifact_name or src_path.name
        dest = stage_dir / dest_name
        if dest.exists():
            base, ext = dest.stem, dest.suffix
            counter = 1
            while dest.exists():
                dest = stage_dir / f"{base}.v{counter}{ext}"
                counter += 1
        shutil.copy2(src_path, dest)
        self._manifest[f"{run_id}/{stage}/{dest_name}"] = {
            "path": str(dest),
            "source": str(src_path),
            "registered_at": datetime.now(timezone.utc).isoformat(),
        }
        return dest

    # --- query ---

    def get_path(self, run_id: str, stage: str, artifact_name: str) -> Optional[Path]:
        """获取产物路径。"""
        key = f"{run_id}/{stage}/{artifact_name}"
        if key in self._manifest:
            return Path(self._manifest[key]["path"])
        # fallback: try direct lookup
        stage_dir = self.root / f"run-{run_id}" / stage
        path = self._resolve_path(stage_dir, artifact_name)
        return path if path.exists() else None

    def list_stage(self, run_id: str, stage: str) -> list[Path]:
        """列出某阶段所有产物路径。"""
        stage_dir = self.root / f"run-{run_id}" / stage
        if not stage_dir.exists():
            return []
        return sorted(stage_dir.iterdir())

    def get_json(self, run_id: str, stage: str, artifact_name: str) -> Optional[Any]:
        """读取 JSON 产物。"""
        path = self.get_path(run_id, stage, artifact_name)
        if path and path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
        return None

    def get_text(self, run_id: str, stage: str, artifact_name: str) -> Optional[str]:
        """读取文本产物。"""
        path = self.get_path(run_id, stage, artifact_name)
        if path and path.exists():
            return path.read_text(encoding="utf-8")
        return None

    # --- schema ---

    def _load_schema(self, name: str) -> dict:
        schema_path = self.schemas_dir / name
        if not schema_path.exists():
            raise FileNotFoundError(f"Schema not found: {schema_path}")
        return json.loads(schema_path.read_text(encoding="utf-8"))

    def validate_existing(self, run_id: str, stage: str, artifact_name: str, schema_name: str) -> dict:
        """对已有产物做 schema 校验，返回 {'valid': bool, 'errors': [...]}"""
        content = self.get_json(run_id, stage, artifact_name)
        if content is None:
            return {"valid": False, "errors": ["Artifact not found"]}
        try:
            schema = self._load_schema(schema_name)
            jsonschema.validate(content, schema)
            return {"valid": True, "errors": []}
        except jsonschema.ValidationError as e:
            return {"valid": False, "errors": [str(e)]}

    # --- helpers ---

    @staticmethod
    def _resolve_path(stage_dir: Path, name: str) -> Path:
        # handle glob patterns like study_cards/*.json
        if "*" in name or "?" in name:
            return stage_dir / name  # caller handles glob
        return stage_dir / name

    @property
    def manifest(self) -> dict:
        return dict(self._manifest)
