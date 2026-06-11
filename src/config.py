"""Application configuration — environment-driven, multi-environment support.

Configuration hierarchy:
1. Environment variables (highest priority)
2. .env file
3. Default values

Usage:
    from src.config import settings, get_model_config
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Dict, Optional

from dotenv import load_dotenv
from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings

load_dotenv()


# =============================================================================
# Environment Detection
# =============================================================================


class Environment(str, Enum):
    DEVELOPMENT = "development"
    STAGING = "staging"
    PRODUCTION = "production"


# =============================================================================
# Model Configuration
# =============================================================================


@dataclass(frozen=True)
class ModelConfig:
    provider: str  # "deepseek", "openai", "anthropic"
    model_name: str
    cost_per_1k_input: float
    cost_per_1k_output: float
    max_tokens: int = 4096
    temperature: float = 0.3
    base_url: Optional[str] = None  # For OpenAI-compatible endpoints


# =============================================================================
# Settings (Pydantic-based, auto-loads from env)
# =============================================================================


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # --- Environment ---
    env: Environment = Environment.DEVELOPMENT
    debug: bool = False

    # --- Master LLM (OpenAI / Codex) ---
    openai_api_key: str = ""
    openai_api_base: str = "https://api.openai.com/v1"
    master_model_name: str = "gpt-4o"

    # --- Worker LLM (DeepSeek) ---
    deepseek_api_key: str = ""
    deepseek_api_base: str = Field(
        default="https://api.deepseek.com/v1",
        validation_alias=AliasChoices("DEEPSEEK_API_BASE", "DEEPSEEK_BASE_URL"),
    )
    worker_model_name: str = "deepseek-coder"

    # --- Local Tooling ---
    codex_cli_path: str = "/usr/local/bin/codex"

    # --- Optional Providers ---
    anthropic_api_key: str = ""

    # --- Legacy Model Selection (kept for cost-tier fallback compatibility) ---
    default_model: str = "deepseek-chat"
    planning_model: str = "deepseek-reasoner"
    fast_model: str = "deepseek-chat"

    # --- Workflow Tuning ---
    confidence_threshold: float = 0.7
    max_retries: int = 3
    task_budget_usd: float = 5.0
    review_timeout_seconds: int = 3600

    # --- Quality Gates ---
    gate_format_required: bool = True
    gate_completeness_required: bool = True
    gate_security_required: bool = True

    # --- Server ---
    server_host: str = "0.0.0.0"
    server_port: int = 8000

    # --- Persistence ---
    checkpoint_db_path: str = str(
        Path(__file__).parent.parent / "data" / "checkpoints.sqlite"
    )

    # --- Observability ---
    langsmith_api_key: str = ""
    langsmith_project: str = "langgraph-hitl"
    langchain_tracing_v2: bool = False
    log_level: str = "INFO"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"
        extra = "ignore"

    @property
    def has_deepseek_key(self) -> bool:
        return bool(self.deepseek_api_key)

    @property
    def has_openai_key(self) -> bool:
        return bool(self.openai_api_key)

    @property
    def has_anthropic_key(self) -> bool:
        return bool(self.anthropic_api_key)

    @property
    def has_any_api_key(self) -> bool:
        return self.has_deepseek_key or self.has_openai_key or self.has_anthropic_key

    @property
    def is_demo_mode(self) -> bool:
        return not self.has_any_api_key

    @property
    def deepseek_base_url(self) -> str:
        """Backward-compatible alias for older code/docs."""
        return self.deepseek_api_base


# Singleton instance
settings = Settings()


# =============================================================================
# Model Tier Definitions
# =============================================================================

MODEL_TIERS: Dict[str, ModelConfig] = {
    "tier_1_fast": ModelConfig(
        provider="deepseek",
        model_name=settings.fast_model,
        cost_per_1k_input=0.00014,
        cost_per_1k_output=0.00028,
        temperature=0.2,
        base_url=settings.deepseek_api_base,
    ),
    "tier_2_standard": ModelConfig(
        provider="deepseek",
        model_name=settings.default_model,
        cost_per_1k_input=0.00014,
        cost_per_1k_output=0.00028,
        temperature=0.3,
        base_url=settings.deepseek_api_base,
    ),
    "tier_3_advanced": ModelConfig(
        provider="deepseek",
        model_name=settings.planning_model,
        cost_per_1k_input=0.00055,
        cost_per_1k_output=0.0022,
        temperature=0.2,
        max_tokens=8192,
        base_url=settings.deepseek_api_base,
    ),
}

# Risk → Model tier mapping
RISK_MODEL_MAP: Dict[str, str] = {
    "low": "tier_1_fast",
    "medium": "tier_2_standard",
    "high": "tier_2_standard",
    "critical": "tier_3_advanced",
}


# =============================================================================
# Helper Functions
# =============================================================================


def get_config() -> Settings:
    """Get the global settings instance."""
    return settings


def get_model_config(tier: str) -> ModelConfig:
    """Get model config for a given tier."""
    return MODEL_TIERS[tier]
