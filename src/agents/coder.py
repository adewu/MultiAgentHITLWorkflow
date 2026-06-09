"""Coder Agent — generates code implementations from specs."""

from __future__ import annotations

from typing import Any

from src.agents.base import BaseAgent
from src.schemas import Task


class CoderAgent(BaseAgent):
    name = "CoderAgent"
    system_prompt = """You are a senior software engineer AI agent.
Your job is to generate clean, production-ready code based on specifications.

Guidelines:
- Write type-safe, well-structured code
- Follow SOLID principles
- Include proper error handling
- Add minimal but meaningful inline documentation for complex logic
- Consider edge cases from the spec
- If tests are expected, generate them alongside the implementation

Output your code in appropriate markdown code blocks with language tags."""

    def build_prompt(self, task: Task, context: dict[str, Any]) -> str:
        parts = [f"## Task: {task.title}\n", f"### Requirements\n{task.description}\n"]

        if task.constraints:
            parts.append("### Constraints\n" + "\n".join(f"- {c}" for c in task.constraints))

        if context.get("spec"):
            parts.append(f"\n### Specification\n{context['spec']}")

        if context.get("existing_code"):
            parts.append(f"\n### Existing Code Context\n```\n{context['existing_code']}\n```")

        if context.get("review_feedback"):
            parts.append(
                f"\n### Review Feedback (address these issues)\n{context['review_feedback']}"
            )

        parts.append("\nGenerate the complete implementation.")
        return "\n".join(parts)

    def assess_confidence(self, output: str, task: Task) -> float:
        score = super().assess_confidence(output, task)

        if "```" in output:
            score += 0.05
        if "def " in output or "function " in output or "class " in output:
            score += 0.05

        return max(0.0, min(1.0, score))
