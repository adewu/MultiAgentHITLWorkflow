"""Programmatic demo — submit a task and handle HITL via API.

Usage:
    1. Start review server: python demo_server.py
    2. In another terminal: python demo_api.py

This shows how to integrate the workflow with an external review service.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

import httpx

from src.schemas import ReviewStatus, Task, TaskType, RiskLevel
from src.workflow.runner import WorkflowRunner


async def main():
    print("=" * 60)
    print("  Multi-Agent HITL — Programmatic API Demo")
    print("=" * 60)

    task = Task(
        id="api-task-001",
        type=TaskType.CODE_GENERATION,
        title="Implement rate limiter middleware",
        description="""Implement a token bucket rate limiter for a Python web API.
- Support per-user and global rate limits
- Use Redis for distributed state
- Return 429 with Retry-After header when limit exceeded
- Support configurable limits per endpoint""",
        risk_level=RiskLevel.HIGH,
        constraints=["Use aioredis", "Thread-safe implementation"],
    )

    runner = WorkflowRunner()

    print(f"\n📋 Task: {task.title}")
    print(f"   Risk: {task.risk_level.value} | Type: {task.type.value}")
    print("\n⏳ Executing workflow...")

    try:
        result = await runner.start_task(task)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        print("   Hint: Set OPENAI_API_KEY or ANTHROPIC_API_KEY in .env")
        return

    state = result["current_state"]

    print(f"\n📊 Agent: {state.get('execution_history', [{}])[-1].get('agent', '?')}")
    print(f"   Confidence: {state.get('confidence', 0):.0%}")
    print(f"   Cost: ${state.get('total_cost_usd', 0):.4f}")

    if result["paused_for_review"]:
        print("\n⚠️  PAUSED for human review.")
        print(f"   Trigger: {state.get('review_decision', {}).get('trigger_reason', '?')}")

        # Simulate review decision (in production, this comes from the review UI)
        print("\n🤖 Auto-approving for demo purposes...")
        result = await runner.resume_with_decision(
            task.id,
            ReviewStatus.APPROVED,
            "Looks good, approved via API.",
        )
        state = result["current_state"]
        print("✓ Workflow resumed and completed.")
    else:
        print("\n✓ Auto-approved — workflow completed without HITL.")

    # Print output preview
    output = state.get("agent_output", "")
    print(f"\n{'─' * 60}")
    print("📄 Output Preview:")
    print(f"{'─' * 60}")
    print(output[:1000])
    if len(output) > 1000:
        print(f"\n... ({len(output)} total chars)")

    print(f"\n{'─' * 60}")
    print(f"Final Status: {state.get('review_status', '?')}")
    print(f"Total Cost: ${state.get('total_cost_usd', 0):.4f}")
    print(f"Retries: {state.get('retry_count', 0)}")


if __name__ == "__main__":
    asyncio.run(main())
