"""
Checkpoint Manager — 状态快照与断点续跑。

职责：
1. 在每个 skill 成功后保存当前项目状态快照
2. 在任何步骤失败后能从最近的 checkpoint 恢复
3. 管理 checkpoint 生命周期（保留最近 N 个）
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional


class CheckpointManager:
    """管理流水线的持久化检查点。"""

    MAX_CHECKPOINTS = 20

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._index_file = self.root / "checkpoint_index.json"
        self._index: list[dict] = self._load_index()

    def _load_index(self) -> list[dict]:
        if self._index_file.exists():
            return json.loads(self._index_file.read_text(encoding="utf-8"))
        return []

    def _save_index(self):
        self._index_file.write_text(json.dumps(self._index, indent=2, ensure_ascii=False), encoding="utf-8")

    def save(
        self,
        run_id: str,
        state: str,
        artifacts_root: Path,
        registry_manifest: dict,
        metadata: Optional[dict] = None,
    ) -> str:
        """保存一个 checkpoint。返回 checkpoint ID。"""
        ckpt_id = f"ckpt-{run_id}-{state}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}"
        ckpt_dir = self.root / ckpt_id
        ckpt_dir.mkdir(parents=True, exist_ok=True)

        # snapshot registry manifest
        (ckpt_dir / "registry_manifest.json").write_text(
            json.dumps(registry_manifest, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        # record metadata
        record = {
            "checkpoint_id": ckpt_id,
            "run_id": run_id,
            "state": state,
            "artifacts_root": str(artifacts_root),
            "metadata": metadata or {},
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        (ckpt_dir / "checkpoint.json").write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")

        # update index
        self._index.append(record)
        self._prune()
        self._save_index()
        return ckpt_id

    def latest(self, run_id: Optional[str] = None) -> Optional[dict]:
        """获取最近的 checkpoint。若指定 run_id 则过滤。"""
        candidates = self._index
        if run_id:
            candidates = [c for c in candidates if c["run_id"] == run_id]
        return candidates[-1] if candidates else None

    def get(self, checkpoint_id: str) -> Optional[dict]:
        """获取指定 checkpoint。"""
        ckpt_dir = self.root / checkpoint_id
        record_file = ckpt_dir / "checkpoint.json"
        if record_file.exists():
            return json.loads(record_file.read_text(encoding="utf-8"))
        for entry in self._index:
            if entry["checkpoint_id"] == checkpoint_id:
                return entry
        return None

    def restore_registry_manifest(self, checkpoint_id: str) -> Optional[dict]:
        """恢复 checkpoint 中的 registry manifest。"""
        ckpt_dir = self.root / checkpoint_id
        manifest_file = ckpt_dir / "registry_manifest.json"
        if manifest_file.exists():
            return json.loads(manifest_file.read_text(encoding="utf-8"))
        return None

    def list_run_checkpoints(self, run_id: str) -> list[dict]:
        return [c for c in self._index if c["run_id"] == run_id]

    def last_state(self, run_id: str) -> Optional[str]:
        """获取某个 run 最后保存的状态。"""
        ckpt = self.latest(run_id)
        return ckpt["state"] if ckpt else None

    def _prune(self):
        if len(self._index) > self.MAX_CHECKPOINTS:
            to_remove = self._index[:-self.MAX_CHECKPOINTS]
            for entry in to_remove:
                ckpt_dir = self.root / entry["checkpoint_id"]
                if ckpt_dir.exists():
                    shutil.rmtree(ckpt_dir)
            self._index = self._index[-self.MAX_CHECKPOINTS:]

    @property
    def index(self) -> list[dict]:
        return list(self._index)
