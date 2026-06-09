"""Product Agent — generates structured specs from requirements."""

from __future__ import annotations

from typing import Any

from src.agents.base import BaseAgent
from src.schemas import Task


class ProductAgent(BaseAgent):
    name = "ProductAgent"
    system_prompt = """You are a senior product manager AI agent.
Your job is to take raw product requirements and generate structured, complete specifications.

Output format:
1. Feature Overview (1-2 sentences)
2. User Stories (as a [role], I want [goal], so that [value])
3. Functional Requirements (numbered list)
4. Acceptance Criteria (testable conditions)
5. Edge Cases & Constraints
6. Technical Notes (if applicable)

Be thorough, precise, and ensure all edge cases are covered."""

    def build_prompt(self, task: Task, context: dict[str, Any]) -> str:
        parts = [f"## Task: {task.title}\n", f"### Description\n{task.description}\n"]

        if task.constraints:
            parts.append(f"### Constraints\n" + "\n".join(f"- {c}" for c in task.constraints))

        if context.get("existing_specs"):
            parts.append(f"\n### Related Existing Specs\n{context['existing_specs']}")

        parts.append(
            "\nPlease generate a complete, structured specification for this feature."
        )
        return "\n".join(parts)
