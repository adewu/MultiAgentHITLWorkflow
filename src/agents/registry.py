"""Agent Registry — maps task types to agent configurations."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List

from src.schemas import RiskLevel, TaskType


@dataclass
class AgentConfig:
    name: str
    agent_class: str
    model_tier: str
    tools: List[str] = field(default_factory=list)
    max_steps: int = 15
    risk_level: RiskLevel = RiskLevel.MEDIUM


# Default agent registry
_REGISTRY: dict[TaskType, AgentConfig] = {
    TaskType.PRODUCT_SPEC: AgentConfig(
        name="ProductAgent",
        agent_class="src.agents.product.ProductAgent",
        model_tier="tier_2_standard",
        tools=["search_docs", "generate_spec"],
        max_steps=15,
        risk_level=RiskLevel.MEDIUM,
    ),
    TaskType.CODE_GENERATION: AgentConfig(
        name="CoderAgent",
        agent_class="src.agents.coder.CoderAgent",
        model_tier="tier_2_standard",
        tools=["read_file", "write_file", "search_code", "run_tests"],
        max_steps=30,
        risk_level=RiskLevel.HIGH,
    ),
    TaskType.CODE_REVIEW: AgentConfig(
        name="ReviewerAgent",
        agent_class="src.agents.reviewer.ReviewerAgent",
        model_tier="tier_2_standard",
        tools=["read_file", "search_code", "lint"],
        max_steps=10,
        risk_level=RiskLevel.MEDIUM,
    ),
    TaskType.TESTING: AgentConfig(
        name="TesterAgent",
        agent_class="src.agents.tester.TesterAgent",
        model_tier="tier_1_fast",
        tools=["read_file", "write_file", "run_tests"],
        max_steps=20,
        risk_level=RiskLevel.MEDIUM,
    ),
    TaskType.BUG_FIX: AgentConfig(
        name="CoderAgent",
        agent_class="src.agents.coder.CoderAgent",
        model_tier="tier_2_standard",
        tools=["read_file", "write_file", "search_code", "run_tests"],
        max_steps=25,
        risk_level=RiskLevel.HIGH,
    ),
}


class AgentRegistry:
    """Central registry for agent configurations."""

    def __init__(self):
        self._registry = dict(_REGISTRY)

    def get_config(self, task_type: TaskType) -> AgentConfig:
        if task_type not in self._registry:
            raise ValueError(f"No agent registered for task type: {task_type}")
        return self._registry[task_type]

    def register(self, task_type: TaskType, config: AgentConfig):
        self._registry[task_type] = config

    def list_agents(self) -> Dict[TaskType, AgentConfig]:
        return dict(self._registry)
