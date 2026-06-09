"""Interactive CLI demo — run a task through the Multi-Agent HITL workflow.

Usage:
    python demo_cli.py

This demo:
1. Creates a sample task
2. Runs it through the LangGraph workflow
3. When the workflow pauses for HITL, prompts the user in terminal
4. Resumes with the user's decision
5. Shows final results
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

# Ensure src is importable
sys.path.insert(0, str(Path(__file__).parent))

from rich.console import Console
from rich.panel import Panel
from rich.prompt import Prompt
from rich.table import Table
from rich import box

from src.schemas import ReviewStatus, Task, TaskType, RiskLevel
from src.workflow.runner import WorkflowRunner

console = Console()


SAMPLE_TASKS = [
    Task(
        id="task-001",
        type=TaskType.CODE_GENERATION,
        title="Implement user authentication middleware",
        description="""Implement a JWT-based authentication middleware for a FastAPI application.
Requirements:
- Validate JWT tokens from Authorization header
- Extract user_id and roles from token payload
- Return 401 for invalid/expired tokens
- Support role-based access control decorators""",
        risk_level=RiskLevel.HIGH,
        constraints=["Must use python-jose for JWT", "Must handle token refresh"],
    ),
    Task(
        id="task-002",
        type=TaskType.PRODUCT_SPEC,
        title="Design notification system spec",
        description="""Design a multi-channel notification system supporting email, push, and in-app notifications.
Users should be able to configure notification preferences per channel.""",
        risk_level=RiskLevel.MEDIUM,
    ),
    Task(
        id="task-003",
        type=TaskType.CODE_REVIEW,
        title="Review payment processing module",
        description="""Review the following payment processing code for security and correctness:

def process_payment(user_id, amount, card_token):
    charge = stripe.Charge.create(amount=int(amount*100), currency='usd', source=card_token)
    db.execute(f"INSERT INTO payments (user_id, amount, stripe_id) VALUES ({user_id}, {amount}, '{charge.id}')")
    send_email(user_id, f"Payment of ${amount} processed")
    return {"status": "success", "charge_id": charge.id}""",
        risk_level=RiskLevel.CRITICAL,
        constraints=["Check for SQL injection", "Verify error handling", "Check PCI compliance"],
    ),
]


async def run_demo():
    console.print(Panel(
        "[bold cyan]Multi-Agent HITL Workflow Demo[/bold cyan]\n"
        "LangGraph + Quality Gates + Human Review",
        box=box.DOUBLE,
    ))

    # Task selection
    console.print("\n[bold]Available sample tasks:[/bold]")
    table = Table(box=box.SIMPLE)
    table.add_column("#", style="dim")
    table.add_column("Title")
    table.add_column("Type")
    table.add_column("Risk", style="red")

    for i, task in enumerate(SAMPLE_TASKS, 1):
        table.add_row(str(i), task.title, task.type.value, task.risk_level.value)

    console.print(table)

    choice = Prompt.ask("\nSelect task", choices=["1", "2", "3"], default="1")
    task = SAMPLE_TASKS[int(choice) - 1]

    console.print(f"\n[bold green]Starting task:[/bold green] {task.title}")
    console.print(f"  Type: {task.type.value} | Risk: {task.risk_level.value}")
    console.print(f"  Description: {task.description[:100]}...")

    # Run workflow
    runner = WorkflowRunner()

    console.print("\n[yellow]⏳ Executing workflow...[/yellow]")
    console.print("  → Route task → Execute agent → Quality gate check...")

    try:
        result = await runner.start_task(task)
    except Exception as e:
        console.print(f"\n[red]Error during execution:[/red] {e}")
        console.print("[dim]Hint: Make sure OPENAI_API_KEY or ANTHROPIC_API_KEY is set in .env[/dim]")
        return

    state = result["current_state"]

    # Show execution info
    console.print("\n[bold]Execution Summary:[/bold]")
    history = state.get("execution_history", [])
    if history:
        for step in history:
            console.print(
                f"  Agent: {step.get('agent', '?')} | "
                f"Model: {step.get('model', '?')} | "
                f"Confidence: {step.get('confidence', 0):.0%} | "
                f"Cost: ${step.get('cost_usd', 0):.4f}"
            )

    # Show quality report
    qr = state.get("quality_report", {})
    if qr:
        gates = qr.get("gates", [])
        console.print(f"\n[bold]Quality Gates:[/bold] (Score: {qr.get('overall_score', 0):.0%})")
        for gate in gates:
            icon = "✓" if gate["status"] == "passed" else "✗"
            color = "green" if gate["status"] == "passed" else "red"
            console.print(f"  [{color}]{icon} {gate['gate_name']}[/{color}]: {gate['message']}")

    # HITL review
    if result["paused_for_review"]:
        console.print(Panel(
            "[bold yellow]⚠️  WORKFLOW PAUSED — Human Review Required[/bold yellow]\n\n"
            f"Trigger: {state.get('review_decision', {}).get('trigger_reason', 'unknown')}\n"
            f"Confidence: {state.get('confidence', 0):.0%}",
            border_style="yellow",
        ))

        # Show agent output preview
        output = state.get("agent_output", "")
        preview = output[:800] + ("..." if len(output) > 800 else "")
        console.print(Panel(preview, title="Agent Output Preview", border_style="dim"))

        # Get human decision
        console.print("\n[bold]Your decision:[/bold]")
        console.print("  [green]1[/green] - Approve (continue to delivery)")
        console.print("  [yellow]2[/yellow] - Request changes (retry with feedback)")
        console.print("  [red]3[/red] - Reject (retry or escalate)")

        decision = Prompt.ask("Decision", choices=["1", "2", "3"], default="1")

        status_map = {
            "1": ReviewStatus.APPROVED,
            "2": ReviewStatus.MODIFIED,
            "3": ReviewStatus.REJECTED,
        }
        status = status_map[decision]
        feedback = ""
        if decision in ("2", "3"):
            feedback = Prompt.ask("Feedback for the agent")

        console.print(f"\n[yellow]⏳ Resuming workflow with decision: {status.value}...[/yellow]")
        result = await runner.resume_with_decision(task.id, status, feedback)
        state = result["current_state"]

        # Check if paused again (retry loop)
        if result["paused_for_review"]:
            console.print("[yellow]Workflow paused again for review after retry.[/yellow]")
        else:
            console.print("[green]✓ Workflow completed after review.[/green]")
    else:
        console.print("\n[green]✓ Auto-approved — no human review needed.[/green]")

    # Final output
    console.print(Panel(
        state.get("agent_output", "No output")[:1500],
        title="[bold]Final Deliverable[/bold]",
        border_style="green",
    ))

    # Cost summary
    console.print(f"\n[dim]Total cost: ${state.get('total_cost_usd', 0):.4f} | "
                  f"Retries: {state.get('retry_count', 0)} | "
                  f"Status: {state.get('review_status', 'unknown')}[/dim]")


def main():
    asyncio.run(run_demo())


if __name__ == "__main__":
    main()
