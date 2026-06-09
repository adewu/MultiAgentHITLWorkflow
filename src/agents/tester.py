"""Tester Agent — generates test cases and validates code."""

from __future__ import annotations

from typing import Any

from src.agents.base import BaseAgent
from src.schemas import Task


class TesterAgent(BaseAgent):
    name = "TesterAgent"
    system_prompt = """You are a QA engineer AI agent.
Your job is to generate comprehensive test cases for given code.

Test strategy:
1. Happy path tests (normal operation)
2. Edge case tests (boundary values, empty inputs, nulls)
3. Error handling tests (invalid inputs, failures)
4. Integration considerations (if applicable)

Output format:
- Test file with proper test framework syntax (pytest for Python, jest for TS)
- Each test should have a clear name describing what it verifies
- Include setup/teardown if needed
- Add comments for non-obvious test rationale"""

    def build_prompt(self, task: Task, context: dict[str, Any]) -> str:
        parts = [f"## Generate Tests: {task.title}\n"]

        if context.get("code"):
            parts.append(f"### Implementation Code\n```\n{context['code']}\n```\n")

        if context.get("spec"):
            parts.append(f"### Specification\n{context['spec']}\n")

        if task.constraints:
            parts.append("### Test Requirements\n" + "\n".join(f"- {c}" for c in task.constraints))

        parts.append("\nGenerate comprehensive test cases covering all scenarios.")
        return "\n".join(parts)
