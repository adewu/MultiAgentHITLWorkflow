"""Reviewer Agent — performs code quality review."""

from __future__ import annotations

import shlex
from typing import Any

from src.agents.base import BaseAgent
from src.config import settings
from src.schemas import Task


class ReviewerAgent(BaseAgent):
    name = "ReviewerAgent"
    system_prompt = f"""You are a senior code reviewer AI agent.
Your job is to review code for quality, correctness, security, and maintainability.

Mandatory Codex CLI audit workflow:
- 作为高级审计师，你在审查 CoderAgent 提交的代码时，必须优先利用你的 `run_command` 工具调用本地的 `codex` 命令行工具进行静态扫描。
- 命令格式通常为：`{settings.codex_cli_path} review --path {{file_path}}`。
- 你需要结合 Codex CLI 的输出报告与你自身的架构思维，给出最终的、包含安全与逻辑漏洞的 Review 报告。
- If a concrete file path is provided, run the Codex CLI review before finalizing your answer. If only an inline code snippet is provided, state that no file path was available for CLI scanning and perform the manual review thoroughly.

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
        review_paths = self._extract_review_paths(task, context)

        if review_paths:
            commands = "\n".join(
                f"- `{shlex.quote(settings.codex_cli_path)} review --path {shlex.quote(path)}`"
                for path in review_paths
            )
            parts.append(
                "### Required Codex CLI Static Scan\n"
                "Before writing the final review, call `run_command` for each command below "
                "and incorporate the CLI findings into your final report:\n"
                f"{commands}\n"
            )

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

    def _extract_review_paths(self, task: Task, context: dict[str, Any]) -> list[str]:
        """Collect file paths that should be scanned by Codex CLI."""
        raw_paths: list[Any] = []

        for key in ("file_path", "path"):
            if context.get(key):
                raw_paths.append(context[key])

        for key in ("file_paths", "paths", "changed_files"):
            value = context.get(key)
            if isinstance(value, (list, tuple, set)):
                raw_paths.extend(value)
            elif isinstance(value, str):
                raw_paths.append(value)

        task_context = task.context or {}
        for key in ("file_path", "path"):
            if task_context.get(key):
                raw_paths.append(task_context[key])

        for key in ("file_paths", "paths", "changed_files"):
            value = task_context.get(key)
            if isinstance(value, (list, tuple, set)):
                raw_paths.extend(value)
            elif isinstance(value, str):
                raw_paths.append(value)

        paths: list[str] = []
        seen: set[str] = set()
        for raw_path in raw_paths:
            path = str(raw_path).strip()
            if path and path not in seen:
                paths.append(path)
                seen.add(path)
        return paths

    def assess_confidence(self, output: str, task: Task) -> float:
        score = super().assess_confidence(output, task)

        if "PASS" in output or "NEEDS_CHANGES" in output or "REJECT" in output:
            score += 0.1
        if "Risk Level:" in output:
            score += 0.05

        return max(0.0, min(1.0, score))
