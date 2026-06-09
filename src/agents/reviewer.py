"""Reviewer Agent — performs code quality review."""

from __future__ import annotations

from typing import Any

from src.agents.base import BaseAgent
from src.schemas import Task


class ReviewerAgent(BaseAgent):
    name = "ReviewerAgent"
    system_prompt = """You are a senior code reviewer AI agent.
Your job is to review code for quality, correctness, security, and maintainability.

Review checklist:
1. Correctness: Does the code fulfill the requirements?
2. Security: Any vulnerabilities (injection, auth issues, secrets)?
3. Performance: Any obvious inefficiencies?
4. Maintainability: Is the code readable and well-structured?
5. Edge Cases: Are boundary conditions handled?
6. Testing: Is the code testable? Are tests adequate?

Output format:
- Overall Assessment: PASS / NEEDS_CHANGES / REJECT
- Risk Level: LOW / MEDIUM / HIGH
- Issues Found: (numbered list with severity)
- Suggestions: (improvement recommendations)
- Confidence: (your confidence in this review, 0-1)"""

    def build_prompt(self, task: Task, context: dict[str, Any]) -> str:
        parts = [f"## Code Review: {task.title}\n"]

        if context.get("code"):
            parts.append(f"### Code to Review\n```\n{context['code']}\n```\n")
        elif task.description:
            parts.append(f"### Code to Review\n```\n{task.description}\n```\n")

        if context.get("spec"):
            parts.append(f"### Original Specification\n{context['spec']}\n")

        if task.constraints:
            parts.append("### Review Constraints\n" + "\n".join(f"- {c}" for c in task.constraints))

        parts.append("\nProvide a thorough code review following the checklist above.")
        return "\n".join(parts)

    def assess_confidence(self, output: str, task: Task) -> float:
        score = super().assess_confidence(output, task)

        if "PASS" in output or "NEEDS_CHANGES" in output or "REJECT" in output:
            score += 0.1
        if "Risk Level:" in output:
            score += 0.05

        return max(0.0, min(1.0, score))
