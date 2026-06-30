"""
State Machine Runner — 根据 states.yaml 和 transitions.yaml 驱动流水线状态。

职责：
1. 加载状态/转移规则
2. 根据当前状态和事件确定下一状态
3. 检测是否到达 Gate（需人工签核）
4. 处理失败/阻塞状态的转移
"""

import yaml
from pathlib import Path
from typing import Optional
from enum import Enum


class GateResult(Enum):
    APPROVED = "human_approved"
    REVISION = "human_revision_required"


class StateMachine:
    """有限状态机。"""

    def __init__(self, states_path: Path, transitions_path: Path, gates_path: Path):
        self.states = self._load_yaml(states_path).get("states", [])
        self.transitions = self._load_yaml(transitions_path).get("transitions", [])
        self.gates_config = self._load_yaml(gates_path).get("gates", [])

        # build lookup tables
        self._transitions_map: dict[tuple[str, str], str] = {}
        for t in self.transitions:
            key = (t["from"], t["event"])
            self._transitions_map[key] = t["to"]

        self._gates_map: dict[str, dict] = {g["id"]: g for g in self.gates_config}
        self._gate_states: set[str] = {g["position"] for g in self.gates_config}

    def current_state_allowed(self, state: str) -> bool:
        return state in self.states

    def is_gate_state(self, state: str) -> bool:
        """当前状态是否为 Gate（需人工签核）。"""
        return state.startswith("GATE_")

    def get_gate_config(self, gate_id: str) -> Optional[dict]:
        return self._gates_map.get(gate_id)

    def get_gate_by_position(self, state: str) -> Optional[dict]:
        for g in self.gates_config:
            if g["position"] == state:
                return g
        return None

    def next(self, current_state: str, event: str) -> Optional[str]:
        """给定当前状态和事件，返回下一状态。"""
        key = (current_state, event)
        if key in self._transitions_map:
            return self._transitions_map[key]

        return None

    def resolve_gate_transition(self, gate_state: str, gate_result: GateResult) -> Optional[str]:
        """根据 Gate 审签结果返回下一状态。"""
        event = gate_result.value  # "human_approved" or "human_revision_required"
        return self.next(gate_state, event)

    def is_blocking_qa_failure(self, qa_result: dict) -> bool:
        """判断 QA 结果是否阻塞流水线。"""
        return qa_result.get("blocking", False) or qa_result.get("status") == "fail"

    def distance_to_gate(self, state: str) -> int:
        """估算当前状态到下一个 Gate 的距离（skill 步数）"""
        if self.is_gate_state(state):
            return 0
        # BFS from current state to nearest GATE_*
        visited = {state}
        queue = [(state, 0)]
        while queue:
            s, d = queue.pop(0)
            for t in self.transitions:
                if t["from"] == s:
                    ns = t["to"]
                    if ns not in visited:
                        if ns.startswith("GATE_"):
                            return d + 1
                        visited.add(ns)
                        queue.append((ns, d + 1))
        return -1

    @staticmethod
    def _load_yaml(path: Path) -> dict:
        content = path.read_text(encoding="utf-8")
        return yaml.safe_load(content)

    @property
    def gate_ids(self) -> list[str]:
        return list(self._gates_map.keys())
