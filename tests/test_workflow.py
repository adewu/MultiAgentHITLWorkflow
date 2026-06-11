"""End-to-end workflow tests using a mock LLM (no API key required)."""

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.schemas import Task, TaskType, RiskLevel, ReviewStatus, WorkflowState
from src.quality.gates import QualityGatePipeline
from src.workflow.graph import build_workflow


def make_mock_llm(response_text: str = "def authenticate(token):\n    return verify_jwt(token)"):
    """Create a mock LLM that returns a fixed response."""
    mock = MagicMock()
    mock_response = MagicMock()
    mock_response.content = response_text
    mock_response.usage_metadata = {"input_tokens": 500, "output_tokens": 200}
    mock.ainvoke = AsyncMock(return_value=mock_response)
    mock.model_name = "mock-model"
    return mock


def test_quality_gates():
    """Test the quality gate pipeline."""
    pipeline = QualityGatePipeline()

    # Good output
    good_output = """
def authenticate(request):
    token = request.headers.get("Authorization")
    if not token:
        raise HTTPException(status_code=401)
    payload = verify_jwt(token)
    return payload
"""
    report = pipeline.evaluate(good_output, {"task_description": "Implement authenticate function"})
    assert report.passed, f"Expected pass, got: {[g.gate_name for g in report.gates if g.status.value == 'failed']}"
    print(f"✓ Good output: passed={report.passed}, score={report.overall_score:.0%}")

    # Output with security issue
    bad_output = 'api_key = "sk-1234567890abcdefghij"\neval(user_input)'
    report = pipeline.evaluate(bad_output, {"task_description": "test"})
    assert not report.passed
    print(f"✓ Bad output (security): passed={report.passed}, score={report.overall_score:.0%}")

    # Too short output
    report = pipeline.evaluate("ok", {"task_description": "test"})
    assert not report.passed
    print(f"✓ Short output: passed={report.passed}")

    print("\n✅ Quality gate tests passed!")


def test_workflow_compilation():
    """Test that workflow compiles and has correct structure."""
    workflow = build_workflow()
    nodes = list(workflow.get_graph().nodes.keys())

    expected_nodes = [
        "product_analyze", "review_assignment", "product_retry",
        "plan_generation", "review_plan", "plan_retry",
        "code_execution", "quality_gate", "review_output", "code_retry",
        "deliver", "escalate",
    ]
    for node in expected_nodes:
        assert node in nodes, f"Missing node: {node}"

    print(f"✓ Workflow nodes ({len(nodes)}): {nodes}")
    print("✅ Workflow compilation test passed!")


def test_workflow_multi_hitl():
    """Test the multi-stage workflow pauses at each HITL checkpoint."""

    async def _run():
        mock_llm = make_mock_llm(
            "## Spec\n1. Feature: hello world\n## Task Assignment\n1. CoderAgent: implement function"
        )

        with patch("src.workflow.graph.ModelRouter") as MockRouter:
            mock_router_instance = MagicMock()
            mock_router_instance.spent = 0.0
            mock_router_instance.get_model_by_agent.return_value = mock_llm
            mock_router_instance.select_tier.return_value = "tier_1_fast"
            mock_router_instance.record_usage.return_value = 0.001
            MockRouter.return_value = mock_router_instance

            workflow = build_workflow()
            task = Task(
                id="test-multi-001",
                type=TaskType.CODE_GENERATION,
                title="Implement auth middleware",
                description="Build JWT auth middleware for FastAPI",
                risk_level=RiskLevel.LOW,
            )

            config = {"configurable": {"thread_id": "test-multi-001"}}
            initial_state = {
                "task": task.model_dump(mode="json"),
                "retry_count": 0,
                "execution_history": [],
                "total_cost_usd": 0.0,
            }

            # --- Checkpoint 1: review_assignment ---
            result = await workflow.ainvoke(initial_state, config)
            snapshot = workflow.get_state(config)
            assert "review_assignment" in snapshot.next, f"Expected pause at review_assignment, got: {snapshot.next}"
            print(f"  ✓ Checkpoint 1: Paused at review_assignment")

            # Resume: approve assignment
            workflow.update_state(config, {"review_status": ReviewStatus.APPROVED.value})
            result = await workflow.ainvoke(None, config)

            # --- Checkpoint 2: review_plan ---
            snapshot = workflow.get_state(config)
            assert "review_plan" in snapshot.next, f"Expected pause at review_plan, got: {snapshot.next}"
            print(f"  ✓ Checkpoint 2: Paused at review_plan")

            # Resume: approve plan
            workflow.update_state(config, {"review_status": ReviewStatus.APPROVED.value})
            result = await workflow.ainvoke(None, config)

            # --- Should auto-deliver (low risk + high confidence) ---
            snapshot = workflow.get_state(config)
            is_paused = bool(snapshot.next)
            print(f"  ✓ Checkpoint 3: Paused={is_paused} (auto-deliver for low risk)")
            print(f"    Phase: {result.get('phase', 'N/A')}")

            print("✅ Multi-HITL workflow test passed!")

    asyncio.run(_run())


def test_workflow_critical_all_checkpoints():
    """Test critical task triggers all 3 HITL checkpoints."""

    async def _run():
        mock_llm = make_mock_llm("I'm not sure about this. TODO: verify the implementation")

        with patch("src.workflow.graph.ModelRouter") as MockRouter:
            mock_router_instance = MagicMock()
            mock_router_instance.spent = 0.0
            mock_router_instance.get_model_by_agent.return_value = mock_llm
            mock_router_instance.select_tier.return_value = "tier_2_standard"
            mock_router_instance.record_usage.return_value = 0.01
            MockRouter.return_value = mock_router_instance

            workflow = build_workflow()
            task = Task(
                id="test-critical-001",
                type=TaskType.CODE_GENERATION,
                title="Critical payment handler",
                description="Handle production payment processing",
                risk_level=RiskLevel.CRITICAL,
            )

            config = {"configurable": {"thread_id": "test-critical-001"}}
            initial_state = {
                "task": task.model_dump(mode="json"),
                "retry_count": 0,
                "execution_history": [],
                "total_cost_usd": 0.0,
            }

            # Checkpoint 1: review_assignment
            result = await workflow.ainvoke(initial_state, config)
            snapshot = workflow.get_state(config)
            assert "review_assignment" in snapshot.next
            print(f"  ✓ Checkpoint 1: review_assignment")

            workflow.update_state(config, {"review_status": ReviewStatus.APPROVED.value})
            result = await workflow.ainvoke(None, config)

            # Checkpoint 2: review_plan
            snapshot = workflow.get_state(config)
            assert "review_plan" in snapshot.next
            print(f"  ✓ Checkpoint 2: review_plan")

            workflow.update_state(config, {"review_status": ReviewStatus.APPROVED.value})
            result = await workflow.ainvoke(None, config)

            # Checkpoint 3: review_output (critical = always triggers)
            snapshot = workflow.get_state(config)
            assert "review_output" in snapshot.next, f"Expected review_output, got: {snapshot.next}"
            print(f"  ✓ Checkpoint 3: review_output (critical risk → always review)")

            # Approve final output
            workflow.update_state(config, {"review_status": ReviewStatus.APPROVED.value})
            result = await workflow.ainvoke(None, config)

            snapshot = workflow.get_state(config)
            assert not snapshot.next, "Should be completed after all approvals"
            print(f"  ✓ Workflow completed: phase={result.get('phase')}")
            print("✅ Critical task all-checkpoints test passed!")

    asyncio.run(_run())


if __name__ == "__main__":
    print("=" * 60)
    print("  Running Multi-Agent HITL Workflow Tests")
    print("=" * 60)
    print()

    print("--- Test: Quality Gates ---")
    test_quality_gates()
    print()

    print("--- Test: Workflow Compilation ---")
    test_workflow_compilation()
    print()

    print("--- Test: Multi-HITL Checkpoints (Low Risk) ---")
    test_workflow_multi_hitl()
    print()

    print("--- Test: Critical Task All Checkpoints ---")
    test_workflow_critical_all_checkpoints()
    print()

    print("=" * 60)
    print("  🎉 ALL TESTS PASSED!")
    print("=" * 60)
