"""Agent Memory Manager — project-scoped memory for continuous workflows.

Each agent accumulates memories within a project context:
- decisions: key choices made during past tasks
- patterns: code patterns, architecture conventions established
- tech_stack: technologies, libraries, and frameworks chosen
- user_preference: user's preferences observed from HITL feedback
- lesson_learned: mistakes or insights from retries/rejections

Memory is automatically injected into agent prompts for continuity.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from src.persistence.store import (
    get_memories,
    get_project_task_history_summary,
    store_memory,
    list_tasks,
)


class AgentMemoryManager:
    """Manages memory retrieval and storage for a specific agent in a project."""

    def __init__(self, project_id: str, agent_role: str):
        self.project_id = project_id
        self.agent_role = agent_role

    def recall(self, limit: int = 15) -> str:
        """Build a memory context string for prompt injection."""
        memories = get_memories(self.project_id, self.agent_role, limit=limit)
        if not memories:
            return ""

        sections: Dict[str, List[str]] = {}
        for mem in memories:
            mt = mem["memory_type"]
            sections.setdefault(mt, []).append(mem["content"])

        lines = ["## 项目记忆 (来自历史任务)\n"]
        type_labels = {
            "decision": "关键决策",
            "pattern": "代码模式/约定",
            "tech_stack": "技术栈",
            "user_preference": "用户偏好",
            "lesson_learned": "经验教训",
            "code_structure": "代码结构",
            "convention": "项目约定",
        }

        for mt, items in sections.items():
            label = type_labels.get(mt, mt)
            lines.append(f"### {label}")
            for item in items[:5]:
                lines.append(f"- {item}")
            lines.append("")

        return "\n".join(lines)

    def recall_task_history(self, limit: int = 5) -> str:
        """Get a summary of recent tasks in this project."""
        return get_project_task_history_summary(self.project_id, limit=limit)

    def remember(self, memory_type: str, content: str, task_id: str = "", relevance: float = 1.0) -> str:
        """Store a new memory."""
        return store_memory(
            project_id=self.project_id,
            agent_role=self.agent_role,
            memory_type=memory_type,
            content=content,
            task_id=task_id,
            relevance_score=relevance,
        )

    def remember_decision(self, decision: str, task_id: str = "") -> str:
        return self.remember("decision", decision, task_id)

    def remember_pattern(self, pattern: str, task_id: str = "") -> str:
        return self.remember("pattern", pattern, task_id)

    def remember_tech_stack(self, tech: str, task_id: str = "") -> str:
        return self.remember("tech_stack", tech, task_id)

    def remember_user_preference(self, pref: str, task_id: str = "") -> str:
        return self.remember("user_preference", pref, task_id)

    def remember_lesson(self, lesson: str, task_id: str = "") -> str:
        return self.remember("lesson_learned", lesson, task_id)


def extract_and_store_memories(project_id: str, agent_role: str, task_id: str, output: str, feedback: str = "") -> None:
    """Post-task hook: extract key memories from agent output and HITL feedback.

    Called after a task phase completes to build up the knowledge base.
    """
    mgr = AgentMemoryManager(project_id, agent_role)

    if agent_role == "ProductAgent":
        if "技术栈" in output or "tech stack" in output.lower():
            for line in output.split("\n"):
                if any(kw in line.lower() for kw in ["react", "vue", "python", "node", "html", "css", "typescript"]):
                    mgr.remember_tech_stack(line.strip()[:200], task_id)
                    break

    if agent_role == "CoderAgent":
        if "```" in output:
            structure_hint = f"Task '{task_id}' produced code output with implementation"
            mgr.remember("code_structure", structure_hint, task_id, relevance=0.7)

    if feedback:
        mgr.remember_user_preference(f"用户反馈: {feedback[:300]}", task_id)
