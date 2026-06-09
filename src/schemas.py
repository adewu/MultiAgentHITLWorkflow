"""Core data models for the Multi-Agent HITL system."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


# --- Enums ---


class TaskType(str, Enum):
    PRODUCT_SPEC = "product_spec"
    CODE_GENERATION = "code_generation"
    CODE_REVIEW = "code_review"
    TESTING = "testing"
    BUG_FIX = "bug_fix"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ReviewStatus(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    MODIFIED = "modified"


class GateStatus(str, Enum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


# --- Task Models ---


class Task(BaseModel):
    id: str
    type: TaskType
    title: str
    description: str
    risk_level: RiskLevel = RiskLevel.MEDIUM
    context: Dict[str, Any] = Field(default_factory=dict)
    constraints: List[str] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=datetime.now)


# --- Agent Models ---


class AgentResult(BaseModel):
    agent_name: str
    output: str
    confidence: float = Field(ge=0.0, le=1.0)
    model_used: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    tools_called: List[str] = Field(default_factory=list)
    metadata: Dict[str, Any] = Field(default_factory=dict)


# --- Quality Gate Models ---


class GateResult(BaseModel):
    gate_name: str
    status: GateStatus
    message: str = ""
    details: Dict[str, Any] = Field(default_factory=dict)


class QualityReport(BaseModel):
    passed: bool
    gates: List[GateResult] = Field(default_factory=list)
    failed_gate: Optional[str] = None
    overall_score: float = 0.0


# --- Review Models ---


class ReviewRequest(BaseModel):
    task_id: str
    task_title: str
    agent_output: str
    confidence: float
    trigger_reason: str
    quality_report: Optional[QualityReport] = None
    context_summary: str = ""
    suggested_action: str = ""
    created_at: datetime = Field(default_factory=datetime.now)


class ReviewDecision(BaseModel):
    status: ReviewStatus
    reviewer_id: str = "human"
    reason: str = ""
    modifications: Optional[Dict[str, Any]] = None
    timestamp: datetime = Field(default_factory=datetime.now)


# --- Workflow State (LangGraph TypedDict) ---

from typing import TypedDict


class WorkflowState(TypedDict, total=False):
    """LangGraph workflow state — all fields optional for partial updates."""

    task: dict
    project_id: str
    workspace_path: str
    agent_type: str
    agent_output: str
    confidence: float
    phase: str
    quality_report: dict
    quality_passed: bool
    review_status: str
    review_feedback: str
    review_decision: dict
    context_bundle: dict
    execution_history: list
    retry_count: int
    total_cost_usd: float
    error: Optional[str]
