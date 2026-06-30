"""
Logging System — 统一日志基础设施。

每个 skill 通过 logger 产生 5 类标准日志：
  input_manifest.json  — 记录输入的 artifact 路径和 hash
  output_manifest.json — 记录输出的 artifact 路径和 hash
  validation_result.json — schema 校验结果
  decision_log.md — 关键决策的理由
  failure_trace.md — 失败时的错误堆栈

用法:
  from data.skill_logger import SkillLogger
  logger = SkillLogger("S01", run_id, stage="stage-1", artifacts_dir=...)
  logger.log_input("project_brief.json", {...})
  logger.log_decision("review_type 选择为 narrative，因为...")
  logger.log_output("scope_map.md", str)
  logger.log_failure("research_direction too short")
  logger.finish()
"""

import hashlib
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))


class SkillLogger:
    """每个 skill 实例化一个 logger。"""

    def __init__(
        self,
        skill_id: str,
        run_id: str,
        stage: str = "stage-1",
        artifacts_dir: Optional[Path] = None,
    ):
        self.skill_id = skill_id
        self.run_id = run_id
        self.stage = stage

        if artifacts_dir is None:
            artifacts_dir = PROJECT_ROOT / "artifacts"
        self.log_dir = Path(artifacts_dir) / f"run-{run_id}" / "logs" / skill_id
        self.log_dir.mkdir(parents=True, exist_ok=True)

        self._inputs: dict[str, dict] = {}
        self._outputs: dict[str, dict] = {}
        self._decisions: list[str] = []
        self._started_at = datetime.now(timezone.utc).isoformat()
        self._finished_at: Optional[str] = None
        self._success: Optional[bool] = None

    # ---- record ----

    def log_input(self, name: str, data: Any, source_path: Optional[Path] = None):
        """记录一个输入 artifact。"""
        h = self._hash(data)
        self._inputs[name] = {
            "name": name,
            "hash": h,
            "source_path": str(source_path) if source_path else None,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }

    def log_output(self, name: str, data: Any, schema_name: Optional[str] = None,
                   validation_passed: Optional[bool] = None):
        """记录一个输出 artifact。"""
        h = self._hash(data)
        self._outputs[name] = {
            "name": name,
            "hash": h,
            "schema": schema_name,
            "validation_passed": validation_passed,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }

    def log_decision(self, reason: str):
        """记录一个关键决策及其理由。"""
        ts = datetime.now(timezone.utc).isoformat()
        self._decisions.append(f"[{ts}] {reason}")

    def log_failure(self, message: str, exc: Optional[Exception] = None):
        """记录失败信息。"""
        trace = traceback.format_exc() if exc else ""
        failure_md = f"# Failure Trace: {self.skill_id}\n\n"
        failure_md += f"**Time**: {datetime.now(timezone.utc).isoformat()}\n"
        failure_md += f"**Message**: {message}\n\n"
        if trace:
            failure_md += f"```\n{trace}\n```\n"
        (self.log_dir / "failure_trace.md").write_text(failure_md, encoding="utf-8")
        self._success = False

    def log_validation(self, schema_name: str, artifact_name: str, passed: bool, errors: list[str]):
        """记录 schema 校验结果。"""
        result = {
            "schema": schema_name,
            "artifact": artifact_name,
            "passed": passed,
            "errors": errors,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        (self.log_dir / "validation_result.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
        )
        return result

    # ---- finish ----

    def finish(self, success: bool = True):
        """写所有日志到磁盘。"""
        self._finished_at = datetime.now(timezone.utc).isoformat()
        self._success = success

        # input_manifest.json
        (self.log_dir / "input_manifest.json").write_text(
            json.dumps({
                "skill_id": self.skill_id,
                "run_id": self.run_id,
                "stage": self.stage,
                "inputs": list(self._inputs.values()),
                "started_at": self._started_at,
            }, indent=2, ensure_ascii=False), encoding="utf-8")

        # output_manifest.json
        (self.log_dir / "output_manifest.json").write_text(
            json.dumps({
                "skill_id": self.skill_id,
                "run_id": self.run_id,
                "stage": self.stage,
                "outputs": list(self._outputs.values()),
                "success": success,
                "finished_at": self._finished_at,
            }, indent=2, ensure_ascii=False), encoding="utf-8")

        # decision_log.md
        if self._decisions:
            lines = [f"# Decision Log: {self.skill_id}", ""]
            for i, d in enumerate(self._decisions, 1):
                lines.append(f"{i}. {d}")
            (self.log_dir / "decision_log.md").write_text("\n".join(lines), encoding="utf-8")

        # status.json (summary)
        (self.log_dir / "status.json").write_text(json.dumps({
            "skill_id": self.skill_id,
            "success": success,
            "input_count": len(self._inputs),
            "output_count": len(self._outputs),
            "decision_count": len(self._decisions),
            "started_at": self._started_at,
            "finished_at": self._finished_at,
        }, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---- helpers ----

    @staticmethod
    def _hash(data: Any) -> str:
        if isinstance(data, (str, int, float, bool)):
            payload = str(data).encode()
        elif isinstance(data, bytes):
            payload = data
        elif isinstance(data, Path):
            payload = data.read_bytes() if data.exists() else str(data).encode()
        else:
            payload = json.dumps(data, sort_keys=True, ensure_ascii=False).encode()
        return hashlib.md5(payload).hexdigest()[:12]

    @property
    def success(self) -> Optional[bool]:
        return self._success


def create_logger(skill_id: str, run_id: str, stage: str = "stage-1",
                  artifacts_dir: Optional[Path] = None) -> SkillLogger:
    return SkillLogger(skill_id, run_id, stage, artifacts_dir)
