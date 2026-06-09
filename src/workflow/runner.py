"""Workflow runner — high-level API to execute tasks through the HITL pipeline."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Dict, List, Optional

from langgraph.checkpoint.memory import MemorySaver

from src.review.server import (
    clear_decision,
    get_review_decision,
    submit_review_request,
)
from src.schemas import ReviewStatus, Task, WorkflowState
from src.workflow.graph import build_workflow


class WorkflowRunner:
    """Manages workflow execution with HITL pause/resume lifecycle."""

    def __init__(self, checkpointer=None):
        self.checkpointer = checkpointer or MemorySaver()
        self.workflow = build_workflow(self.checkpointer)
        self._active_threads: Dict[str, dict] = {}

    async def start_task(self, task: Task) -> Dict[str, Any]:
        """Start a new task through the workflow. Returns immediately if HITL pause."""
        thread_id = f"task-{task.id}-{uuid.uuid4().hex[:8]}"
        config = {"configurable": {"thread_id": thread_id}}

        initial_state: WorkflowState = {
            "task": task.model_dump(mode="json"),
            "retry_count": 0,
            "execution_history": [],
            "total_cost_usd": 0.0,
        }

        result = await self.workflow.ainvoke(initial_state, config)

        # Check if workflow is paused at HITL node
        snapshot = self.workflow.get_state(config)
        is_paused = bool(snapshot.next)

        status_info = {
            "thread_id": thread_id,
            "task_id": task.id,
            "paused_for_review": is_paused,
            "current_state": result,
        }

        if is_paused:
            # Submit review request to the review service
            review_data = result.get("review_decision", {})
            review_data["task_id"] = task.id
            review_data["task_title"] = task.title
            review_data["agent_output"] = result.get("agent_output", "")
            review_data["confidence"] = result.get("confidence", 0.0)
            submit_review_request(review_data)

        self._active_threads[task.id] = status_info
        return status_info

    async def resume_with_decision(
        self,
        task_id: str,
        status: ReviewStatus,
        feedback: str = "",
    ) -> Dict[str, Any]:
        """Resume a paused workflow with a human review decision."""
        if task_id not in self._active_threads:
            raise ValueError(f"No active thread for task: {task_id}")

        thread_info = self._active_threads[task_id]
        thread_id = thread_info["thread_id"]
        config = {"configurable": {"thread_id": thread_id}}

        # Inject review decision into state, then resume
        self.workflow.update_state(config, {
            "review_status": status.value,
            "review_feedback": feedback,
        })
        result = await self.workflow.ainvoke(None, config)

        # Check if paused again (e.g., after retry)
        snapshot = self.workflow.get_state(config)
        is_paused = bool(snapshot.next)

        if is_paused:
            review_data = result.get("review_decision", {})
            review_data["task_id"] = task_id
            submit_review_request(review_data)

        thread_info["paused_for_review"] = is_paused
        thread_info["current_state"] = result
        return thread_info

    def get_status(self, task_id: str) -> Optional[Dict[str, Any]]:
        return self._active_threads.get(task_id)

    def list_active(self) -> List[Dict[str, Any]]:
        return [
            {"task_id": tid, "paused": info["paused_for_review"]}
            for tid, info in self._active_threads.items()
        ]
