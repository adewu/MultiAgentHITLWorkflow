"""LangGraph workflow — Multi-Agent HITL orchestration with memory, skills, and MCP.

Workflow stages:
1. Product Agent: 理解需求，生成结构化 Spec 和任务分配 (with memory + read tools)
2. [HITL] review_assignment: 人工审核任务指派
3. Coder Agent (plan): 生成开发计划 (with memory + file/shell tools)
4. [HITL] review_plan: 人工审核开发计划
5. Coder Agent (execute): 按审核通过的计划执行开发 (with full tool access)
6. Quality Gate: 自动质量门禁
7. [HITL] review_output: 低置信度/高风险时人工审核最终产出
8. Memory extraction: 从结果中提取记忆
9. Deliver / Escalate
"""

from __future__ import annotations

import uuid
from typing import Any, Dict, List, Literal, Optional

from langgraph.graph import END, StateGraph
from langgraph.checkpoint.memory import MemorySaver

from src.agents.base import BaseAgent
from src.agents.coder import CoderAgent
from src.agents.product import ProductAgent
from src.agents.memory import AgentMemoryManager, extract_and_store_memories
from src.agents.skills.registry import get_skills_for_agent
from src.config import settings
from src.quality.gates import QualityGatePipeline
from src.router.model_router import ModelRouter
from src.schemas import (
    AgentResult,
    QualityReport,
    ReviewStatus,
    RiskLevel,
    Task,
    TaskType,
    WorkflowState,
)


# =============================================================================
# Phase 1: Product Agent — 理解需求、生成 Spec、拟定任务分配
# =============================================================================


async def product_analyze(state: WorkflowState) -> WorkflowState:
    """Product Agent analyzes requirements and proposes task assignment."""
    task_data = state["task"]
    task = Task(**task_data)
    project_id = state.get("project_id", "")
    workspace_path = state.get("workspace_path", "")

    router = ModelRouter(budget_usd=settings.task_budget_usd)
    router.spent = state.get("total_cost_usd", 0.0)

    llm = router.get_llm(RiskLevel(task.risk_level))

    # Load skills for ProductAgent
    tools = get_skills_for_agent("ProductAgent") if workspace_path else []
    agent = ProductAgent(llm=llm, tools=tools)

    # Build memory context
    memory_context = ""
    if project_id:
        mem_mgr = AgentMemoryManager(project_id, "ProductAgent")
        memory_context = mem_mgr.recall() + "\n" + mem_mgr.recall_task_history()

    context = {
        "task_description": task.description,
        "constraints": task.constraints,
        "output_instruction": (
            "Besides the spec, also propose:\n"
            "1. Which development tasks to assign (numbered list)\n"
            "2. Suggested developer agent type for each task\n"
            "3. Priority and dependencies between tasks\n"
            "4. Risk assessment per task"
        ),
    }

    if state.get("review_feedback"):
        context["review_feedback"] = state["review_feedback"]

    result: AgentResult = await agent.run(task, context, memory_context=memory_context, workspace_path=workspace_path)

    tier = router.select_tier(RiskLevel(task.risk_level))
    cost = router.record_usage(result.input_tokens, result.output_tokens, tier)

    history = state.get("execution_history", [])
    history.append({
        "phase": "product_analyze",
        "agent": result.agent_name,
        "model": result.model_used,
        "confidence": result.confidence,
        "cost_usd": cost,
        "tools_called": result.tools_called,
    })

    return {
        "agent_type": "ProductAgent",
        "agent_output": result.output,
        "confidence": result.confidence,
        "phase": "assignment_review",
        "execution_history": history,
        "total_cost_usd": state.get("total_cost_usd", 0.0) + cost,
        "context_bundle": {
            "spec": result.output,
            "task_description": task.description,
            "constraints": task.constraints,
            "risk_level": task.risk_level.value,
        },
    }


# =============================================================================
# HITL Checkpoint 1: 审核任务指派
# =============================================================================


def review_assignment(state: WorkflowState) -> WorkflowState:
    """HITL: Human reviews the task assignment from Product Agent to Dev Agent."""
    current_status = state.get("review_status", "")

    if current_status in (
        ReviewStatus.APPROVED.value,
        ReviewStatus.REJECTED.value,
        ReviewStatus.MODIFIED.value,
    ):
        return {"phase": "plan_generation", "review_status": ""}

    task_data = state["task"]
    return {
        "review_status": ReviewStatus.PENDING.value,
        "review_decision": {
            "task_id": task_data.get("id", "unknown"),
            "task_title": task_data.get("title", ""),
            "checkpoint": "review_assignment",
            "checkpoint_label": "任务指派审核：产品 Agent → 开发 Agent",
            "description": "请审核产品 Agent 的需求理解和任务分配方案是否合理",
            "agent_output_preview": state.get("agent_output", "")[:1000],
            "confidence": state.get("confidence", 0.0),
            "trigger_reason": "task_handoff_product_to_dev",
        },
    }


def after_assignment_review(state: WorkflowState) -> Literal["plan_generation", "product_retry", "escalate"]:
    status = state.get("review_status", "")
    if status == ReviewStatus.APPROVED.value or state.get("phase") == "plan_generation":
        return "plan_generation"
    if status in (ReviewStatus.REJECTED.value, ReviewStatus.MODIFIED.value):
        retry_count = state.get("retry_count", 0)
        if retry_count < settings.max_retries:
            return "product_retry"
        return "escalate"
    return "plan_generation"


def product_retry(state: WorkflowState) -> WorkflowState:
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "review_feedback": state.get("review_feedback", "请根据反馈修改任务分配方案"),
        "review_status": "",
    }


# =============================================================================
# Phase 2: Coder Agent — 生成开发计划
# =============================================================================


async def plan_generation(state: WorkflowState) -> WorkflowState:
    """Coder Agent generates a development plan based on approved spec."""
    task_data = state["task"]
    task = Task(**task_data)
    project_id = state.get("project_id", "")
    workspace_path = state.get("workspace_path", "")

    router = ModelRouter(budget_usd=settings.task_budget_usd)
    router.spent = state.get("total_cost_usd", 0.0)

    llm = router.get_llm(RiskLevel(task.risk_level))
    tools = get_skills_for_agent("CoderAgent") if workspace_path else []
    agent = CoderAgent(llm=llm, tools=tools)

    memory_context = ""
    if project_id:
        mem_mgr = AgentMemoryManager(project_id, "CoderAgent")
        memory_context = mem_mgr.recall() + "\n" + mem_mgr.recall_task_history()

    context = state.get("context_bundle", {})
    context["output_instruction"] = (
        "Do NOT write the implementation yet. Instead, generate a DEVELOPMENT PLAN:\n"
        "1. Architecture approach and key design decisions\n"
        "2. File structure and modules to create/modify\n"
        "3. Step-by-step implementation order\n"
        "4. Key interfaces and data models\n"
        "5. Testing strategy\n"
        "6. Risks and mitigation\n\n"
        "This plan will be reviewed before implementation begins.\n"
        "If you have access to the project workspace, use tools to inspect existing code structure."
    )

    if state.get("review_feedback"):
        context["review_feedback"] = state["review_feedback"]

    result: AgentResult = await agent.run(task, context, memory_context=memory_context, workspace_path=workspace_path)

    tier = router.select_tier(RiskLevel(task.risk_level))
    cost = router.record_usage(result.input_tokens, result.output_tokens, tier)

    history = state.get("execution_history", [])
    history.append({
        "phase": "plan_generation",
        "agent": result.agent_name,
        "model": result.model_used,
        "confidence": result.confidence,
        "cost_usd": cost,
        "tools_called": result.tools_called,
    })

    return {
        "agent_type": "CoderAgent",
        "agent_output": result.output,
        "confidence": result.confidence,
        "phase": "plan_review",
        "execution_history": history,
        "total_cost_usd": state.get("total_cost_usd", 0.0) + cost,
    }


# =============================================================================
# HITL Checkpoint 2: 审核开发计划
# =============================================================================


def review_plan(state: WorkflowState) -> WorkflowState:
    """HITL: Human reviews the development plan before execution begins."""
    current_status = state.get("review_status", "")

    if current_status in (
        ReviewStatus.APPROVED.value,
        ReviewStatus.REJECTED.value,
        ReviewStatus.MODIFIED.value,
    ):
        return {"phase": "code_execution", "review_status": ""}

    task_data = state["task"]
    return {
        "review_status": ReviewStatus.PENDING.value,
        "review_decision": {
            "task_id": task_data.get("id", "unknown"),
            "task_title": task_data.get("title", ""),
            "checkpoint": "review_plan",
            "checkpoint_label": "开发计划审核：确认后开始编码",
            "description": "请审核开发 Agent 的实现计划，确认后将开始实际编码",
            "agent_output_preview": state.get("agent_output", "")[:1500],
            "confidence": state.get("confidence", 0.0),
            "trigger_reason": "dev_plan_before_execution",
        },
    }


def after_plan_review(state: WorkflowState) -> Literal["code_execution", "plan_retry", "escalate"]:
    status = state.get("review_status", "")
    if status == ReviewStatus.APPROVED.value or state.get("phase") == "code_execution":
        return "code_execution"
    if status in (ReviewStatus.REJECTED.value, ReviewStatus.MODIFIED.value):
        retry_count = state.get("retry_count", 0)
        if retry_count < settings.max_retries:
            return "plan_retry"
        return "escalate"
    return "code_execution"


def plan_retry(state: WorkflowState) -> WorkflowState:
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "review_feedback": state.get("review_feedback", "请根据反馈修改开发计划"),
        "review_status": "",
    }


# =============================================================================
# Phase 3: Coder Agent — 按计划执行开发 (full tool access)
# =============================================================================


async def code_execution(state: WorkflowState) -> WorkflowState:
    """Coder Agent executes the approved development plan with full tool access."""
    task_data = state["task"]
    task = Task(**task_data)
    project_id = state.get("project_id", "")
    workspace_path = state.get("workspace_path", "")

    router = ModelRouter(budget_usd=settings.task_budget_usd)
    router.spent = state.get("total_cost_usd", 0.0)

    llm = router.get_llm(RiskLevel(task.risk_level))
    tools = get_skills_for_agent("CoderAgent") if workspace_path else []
    agent = CoderAgent(llm=llm, tools=tools)

    memory_context = ""
    if project_id:
        mem_mgr = AgentMemoryManager(project_id, "CoderAgent")
        memory_context = mem_mgr.recall()

    context = state.get("context_bundle", {})
    context["approved_plan"] = state.get("agent_output", "")
    context["output_instruction"] = (
        "Now implement the code according to the APPROVED development plan above.\n"
        "Generate the full implementation with proper error handling.\n"
        "If you have workspace access, use write_file to create the actual files."
    )

    if state.get("review_feedback"):
        context["review_feedback"] = state["review_feedback"]

    result: AgentResult = await agent.run(task, context, memory_context=memory_context, workspace_path=workspace_path)

    tier = router.select_tier(RiskLevel(task.risk_level))
    cost = router.record_usage(result.input_tokens, result.output_tokens, tier)

    # Post-task memory extraction
    if project_id:
        extract_and_store_memories(project_id, "CoderAgent", task.id, result.output)

    history = state.get("execution_history", [])
    history.append({
        "phase": "code_execution",
        "agent": result.agent_name,
        "model": result.model_used,
        "confidence": result.confidence,
        "cost_usd": cost,
        "tools_called": result.tools_called,
    })

    return {
        "agent_output": result.output,
        "confidence": result.confidence,
        "phase": "quality_check",
        "execution_history": history,
        "total_cost_usd": state.get("total_cost_usd", 0.0) + cost,
    }


# =============================================================================
# Phase 4: Quality Gate + Conditional HITL
# =============================================================================


def quality_gate(state: WorkflowState) -> WorkflowState:
    """Run automated quality checks on the final code output."""
    pipeline = QualityGatePipeline()
    report = pipeline.evaluate(
        output=state["agent_output"],
        task_context=state.get("context_bundle", {}),
    )
    return {
        "quality_report": report.model_dump(),
        "quality_passed": report.passed,
    }


def should_review_output(state: WorkflowState) -> Literal["review_output", "deliver"]:
    """Decide whether final output needs HITL review."""
    task_data = state["task"]
    risk = task_data.get("risk_level", "medium")

    if risk == "critical":
        return "review_output"
    if not state.get("quality_passed", True):
        return "review_output"
    if state.get("confidence", 1.0) < settings.confidence_threshold:
        return "review_output"
    if risk == "high" and state.get("confidence", 1.0) < 0.85:
        return "review_output"
    return "deliver"


# =============================================================================
# HITL Checkpoint 3: 审核最终产出
# =============================================================================


def review_output(state: WorkflowState) -> WorkflowState:
    """HITL: Human reviews final output when confidence is low or risk is high."""
    current_status = state.get("review_status", "")

    if current_status in (
        ReviewStatus.APPROVED.value,
        ReviewStatus.REJECTED.value,
        ReviewStatus.MODIFIED.value,
    ):
        return {}

    task_data = state["task"]
    confidence = state.get("confidence", 0.0)
    quality_passed = state.get("quality_passed", True)

    trigger_reason = "final_review"
    if not quality_passed:
        trigger_reason = "quality_gate_failed"
    elif confidence < settings.confidence_threshold:
        trigger_reason = "low_confidence"
    elif task_data.get("risk_level") in ("high", "critical"):
        trigger_reason = "high_risk_task"

    return {
        "review_status": ReviewStatus.PENDING.value,
        "review_decision": {
            "task_id": task_data.get("id", "unknown"),
            "task_title": task_data.get("title", ""),
            "checkpoint": "review_output",
            "checkpoint_label": "最终产出审核：代码实现质量检查",
            "description": "请审核开发 Agent 的最终代码实现",
            "agent_output_preview": state.get("agent_output", "")[:1500],
            "confidence": confidence,
            "trigger_reason": trigger_reason,
            "quality_report_summary": state.get("quality_report", {}),
        },
    }


def after_output_review(state: WorkflowState) -> Literal["deliver", "code_retry", "escalate"]:
    review_status = state.get("review_status", "pending")
    if review_status == ReviewStatus.APPROVED.value:
        return "deliver"
    if review_status in (ReviewStatus.REJECTED.value, ReviewStatus.MODIFIED.value):
        retry_count = state.get("retry_count", 0)
        if retry_count < settings.max_retries:
            return "code_retry"
        return "escalate"
    return "deliver"


def code_retry(state: WorkflowState) -> WorkflowState:
    return {
        "retry_count": state.get("retry_count", 0) + 1,
        "review_feedback": state.get("review_feedback", "请根据反馈修改代码实现"),
        "review_status": "",
    }


# =============================================================================
# Terminal Nodes
# =============================================================================


def deliver(state: WorkflowState) -> WorkflowState:
    """Final delivery — package results and extract memories."""
    project_id = state.get("project_id", "")
    if project_id:
        task_data = state.get("task", {})
        extract_and_store_memories(
            project_id, "ProductAgent", task_data.get("id", ""),
            state.get("agent_output", ""),
            state.get("review_feedback", ""),
        )
    return {
        "phase": "completed",
        "review_status": state.get("review_status") or ReviewStatus.APPROVED.value,
        "error": None,
    }


def escalate(state: WorkflowState) -> WorkflowState:
    return {
        "phase": "escalated",
        "error": f"Max retries ({settings.max_retries}) reached. Manual intervention required.",
        "review_status": "escalated",
    }


# =============================================================================
# Graph Construction
# =============================================================================


def build_workflow(checkpointer=None) -> Any:
    """Build the complete Multi-Agent HITL workflow with memory and tools.

    Graph topology:
        product_analyze → [HITL: review_assignment] → plan_generation
            → [HITL: review_plan] → code_execution → quality_gate
            → [conditional HITL: review_output] → deliver
    """
    graph = StateGraph(WorkflowState)

    graph.add_node("product_analyze", product_analyze)
    graph.add_node("review_assignment", review_assignment)
    graph.add_node("product_retry", product_retry)
    graph.add_node("plan_generation", plan_generation)
    graph.add_node("review_plan", review_plan)
    graph.add_node("plan_retry", plan_retry)
    graph.add_node("code_execution", code_execution)
    graph.add_node("quality_gate", quality_gate)
    graph.add_node("review_output", review_output)
    graph.add_node("code_retry", code_retry)
    graph.add_node("deliver", deliver)
    graph.add_node("escalate", escalate)

    graph.set_entry_point("product_analyze")
    graph.add_edge("product_analyze", "review_assignment")
    graph.add_conditional_edges("review_assignment", after_assignment_review, {
        "plan_generation": "plan_generation",
        "product_retry": "product_retry",
        "escalate": "escalate",
    })
    graph.add_edge("product_retry", "product_analyze")
    graph.add_edge("plan_generation", "review_plan")
    graph.add_conditional_edges("review_plan", after_plan_review, {
        "code_execution": "code_execution",
        "plan_retry": "plan_retry",
        "escalate": "escalate",
    })
    graph.add_edge("plan_retry", "plan_generation")
    graph.add_edge("code_execution", "quality_gate")
    graph.add_conditional_edges("quality_gate", should_review_output, {
        "review_output": "review_output",
        "deliver": "deliver",
    })
    graph.add_conditional_edges("review_output", after_output_review, {
        "deliver": "deliver",
        "code_retry": "code_retry",
        "escalate": "escalate",
    })
    graph.add_edge("code_retry", "code_execution")
    graph.add_edge("deliver", END)
    graph.add_edge("escalate", END)

    if checkpointer is None:
        checkpointer = MemorySaver()

    compiled = graph.compile(
        checkpointer=checkpointer,
        interrupt_before=["review_assignment", "review_plan", "review_output"],
    )

    return compiled
