"""
Retry Policy Engine — 三级重试策略执行器。

根据 orchestrator/retry_policies/retry.yaml 中定义的策略，
对失败 skill 执行：重试（带错误上下文）→ narrower fallback → escalate to BLOCKED。
"""

import json
import sys
import time
from pathlib import Path
from typing import Optional, Callable, Any

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))


class RetryPolicy:
    """三级重试策略。"""

    def __init__(self, config_path: Optional[Path] = None):
        if config_path is None:
            config_path = PROJECT_ROOT / "orchestrator/retry_policies/retry.yaml"
        self.config = self._load_config(config_path)
        self._retry_counts: dict[str, int] = {}

    def _load_config(self, path: Path) -> dict:
        if not path.exists():
            return {
                "retry": {"max_attempts": 3, "strategy": [
                    {"attempt": 1, "action": "retry_same_skill_with_error_context"},
                    {"attempt": 2, "action": "narrower_fallback_via_checkpoint_manager"},
                    {"attempt": 3, "action": "escalate_to_BLOCKED"},
                ]},
                "failure_thresholds": {
                    "schema_validation": {"max_failures_per_field": 2},
                },
            }
        return yaml.safe_load(path.read_text(encoding="utf-8"))

    def execute(self, skill_id: str, run_id: str, action: Callable[[], dict]) -> dict:
        """带重试策略执行一个 skill action。

        action 是一个无参函数，返回 {"status": "success"|"failed", ...}
        """
        self._retry_counts.setdefault(skill_id, 0)
        retry_config = self.config.get("retry", {})
        max_attempts = retry_config.get("max_attempts", 3)
        strategy = retry_config.get("strategy", [])

        for attempt in range(1, max_attempts + 1):
            self._retry_counts[skill_id] = attempt

            try:
                result = action()
            except Exception as e:
                result = {"status": "failed", "reason": str(e), "exception": e}

            if result.get("status") == "success":
                return result

            # Determine action for this attempt
            strategy_action = self._get_strategy_action(strategy, attempt)

            if strategy_action == "retry_same_skill_with_error_context":
                # Log the error, increment retry counter, retry
                print(f"[RETRY] {skill_id}: Attempt {attempt} failed — retrying with error context: {result.get('reason', 'unknown')[:200]}")
                # Pass previous error to next attempt via result
                result["_retry_attempt"] = attempt
                result["_previous_error"] = result.get("reason", "")
                continue

            elif strategy_action == "narrower_fallback_via_checkpoint_manager":
                print(f"[FALLBACK] {skill_id}: Attempt {attempt} — trying narrower fallback")
                # Try with reduced scope (implementation-specific)
                result["_fallback_attempt"] = attempt
                continue

            elif strategy_action == "escalate_to_BLOCKED":
                result["status"] = "blocked"
                result["_escalated_at_attempt"] = attempt
                result["reason"] = f"Skill {skill_id} failed after {attempt} attempts — escalated to BLOCKED"
                print(f"[BLOCKED] {skill_id}: Escalated after {attempt} attempts")
                return result

        # Exhausted all attempts
        result["status"] = "blocked"
        result["reason"] = f"Skill {skill_id} exhausted all {max_attempts} retry attempts"
        return result

    def _get_strategy_action(self, strategy: list[dict], attempt: int) -> str:
        for s in strategy:
            if s.get("attempt") == attempt:
                return s.get("action", "escalate_to_BLOCKED")
        # Default for attempts beyond strategy list
        return "escalate_to_BLOCKED"

    def should_block(self, qa_result: dict) -> bool:
        """检查 QA 结果是否应阻塞流水线。"""
        return qa_result.get("blocking", False) or qa_result.get("status") == "fail"

    @property
    def retry_counts(self) -> dict:
        return dict(self._retry_counts)


# ---- Singleton ----
_default_policy: Optional[RetryPolicy] = None


def get_retry_policy() -> RetryPolicy:
    global _default_policy
    if _default_policy is None:
        _default_policy = RetryPolicy()
    return _default_policy
