"""Cost-aware model router — selects model tier based on task risk and budget.

Supports:
- DeepSeek (primary, via OpenAI-compatible endpoint)
- OpenAI (fallback)
- Anthropic (optional)
- Demo mode (no API keys — simulated LLM for workflow testing)
"""

from __future__ import annotations

import logging
from typing import Any, Dict

from langchain_core.language_models import BaseChatModel

from src.config import MODEL_TIERS, RISK_MODEL_MAP, ModelConfig, settings
from src.schemas import RiskLevel

logger = logging.getLogger(__name__)


class ModelRouter:
    """Selects and instantiates the appropriate LLM based on risk and budget.

    Falls back to DemoLLM if no API keys are configured.
    """

    def __init__(self, budget_usd: float = 0.0):
        self.budget = budget_usd or settings.task_budget_usd
        self.spent = 0.0
        self.demo_mode = settings.is_demo_mode

        if self.demo_mode:
            logger.warning("No API keys configured — running in DEMO mode with simulated LLM")

    @property
    def remaining(self) -> float:
        return self.budget - self.spent

    def select_tier(self, risk_level: RiskLevel) -> str:
        """Select model tier based on risk, with budget-based degradation."""
        preferred = RISK_MODEL_MAP[risk_level.value]

        if self.remaining < 1.0 and preferred in ("tier_3_advanced", "tier_2_standard"):
            logger.info(f"Budget low (${self.remaining:.2f}), degrading to tier_1_fast")
            return "tier_1_fast"
        if self.remaining < 0.3:
            return "tier_1_fast"

        return preferred

    def get_llm(self, risk_level: RiskLevel) -> BaseChatModel:
        """Get an LLM instance for the given risk level."""
        if self.demo_mode:
            return _get_demo_llm()

        tier = self.select_tier(risk_level)
        config = MODEL_TIERS[tier]
        logger.debug(f"Selected {config.provider}/{config.model_name} (tier={tier})")
        return self._create_llm(config)

    def record_usage(self, input_tokens: int, output_tokens: int, tier: str) -> float:
        """Record token usage and update spent budget. Returns cost of this call."""
        config = MODEL_TIERS[tier]
        cost = (
            input_tokens / 1000 * config.cost_per_1k_input
            + output_tokens / 1000 * config.cost_per_1k_output
        )
        self.spent += cost
        return cost

    def _create_llm(self, config: ModelConfig) -> BaseChatModel:
        """Instantiate the appropriate LLM client."""
        if config.provider == "deepseek":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=config.model_name,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
                openai_api_key=settings.deepseek_api_key,
                openai_api_base=config.base_url or settings.deepseek_base_url,
            )

        elif config.provider == "openai":
            from langchain_openai import ChatOpenAI

            return ChatOpenAI(
                model=config.model_name,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
            )

        elif config.provider == "anthropic":
            from langchain_anthropic import ChatAnthropic

            return ChatAnthropic(
                model=config.model_name,
                temperature=config.temperature,
                max_tokens=config.max_tokens,
            )

        else:
            raise ValueError(f"Unknown provider: {config.provider}")

    def get_status(self) -> Dict[str, Any]:
        return {
            "budget_usd": self.budget,
            "spent_usd": round(self.spent, 4),
            "remaining_usd": round(self.remaining, 4),
            "utilization_pct": round(self.spent / self.budget * 100, 1) if self.budget else 0,
            "demo_mode": self.demo_mode,
        }


# =============================================================================
# Demo LLM — simulated responses for testing without API keys
# =============================================================================

_DEMO_RESPONSES = {
    "product": """## 需求分析报告

### 1. 需求理解
根据任务描述，核心需求如下：
- 功能目标：实现所描述的功能模块
- 用户价值：提升系统的可用性和开发效率
- 技术约束：需要符合现有架构规范

### 2. 任务分配方案
| 序号 | 任务 | 负责 Agent | 优先级 | 风险 |
|------|------|-----------|--------|------|
| 1 | 核心功能实现 | CoderAgent | P0 | 中 |
| 2 | 接口定义 & 数据模型 | CoderAgent | P0 | 低 |
| 3 | 单元测试编写 | TesterAgent | P1 | 低 |
| 4 | 集成测试 & 端到端验证 | TesterAgent | P2 | 中 |

### 3. 依赖关系
任务 2 → 任务 1 → 任务 3 → 任务 4

### 4. 风险评估
- 主要风险：接口兼容性、性能瓶颈
- 缓解措施：充分的集成测试、性能基准测试""",

    "plan": """## 开发计划

### 1. 架构设计
- 采用分层架构：Controller → Service → Repository
- 使用依赖注入确保可测试性
- 接口定义优先，确保松耦合

### 2. 文件结构
```
src/
├── models/         # 数据模型定义
├── services/       # 业务逻辑层
├── controllers/    # API 接口层
├── repositories/   # 数据访问层
└── utils/          # 工具函数
```

### 3. 实现步骤
1. 定义核心数据模型和接口
2. 实现 Repository 层（数据访问）
3. 实现 Service 层（业务逻辑）
4. 实现 Controller 层（API 暴露）
5. 编写单元测试
6. 集成测试和文档

### 4. 关键接口
```python
class IService(Protocol):
    async def create(self, data: CreateDTO) -> Entity: ...
    async def get(self, id: str) -> Optional[Entity]: ...
    async def update(self, id: str, data: UpdateDTO) -> Entity: ...
    async def delete(self, id: str) -> bool: ...
```

### 5. 测试策略
- 单元测试覆盖率目标 > 80%
- Mock 外部依赖
- 集成测试覆盖关键路径

### 6. 风险与缓解
| 风险 | 影响 | 缓解 |
|------|------|------|
| 性能问题 | 高 | 加入缓存层、索引优化 |
| 并发冲突 | 中 | 乐观锁机制 |""",

    "code": """## 实现代码

```python
from typing import Optional, List
from pydantic import BaseModel, Field
from datetime import datetime


class Entity(BaseModel):
    id: str
    name: str
    description: str = ""
    status: str = "active"
    created_at: datetime = Field(default_factory=datetime.now)
    updated_at: Optional[datetime] = None


class CreateDTO(BaseModel):
    name: str
    description: str = ""


class EntityService:
    def __init__(self, repository):
        self.repo = repository

    async def create(self, data: CreateDTO) -> Entity:
        entity = Entity(id=self._generate_id(), name=data.name, description=data.description)
        await self.repo.save(entity)
        return entity

    async def get(self, entity_id: str) -> Optional[Entity]:
        return await self.repo.find_by_id(entity_id)

    async def update(self, entity_id: str, data: dict) -> Entity:
        entity = await self.repo.find_by_id(entity_id)
        if not entity:
            raise ValueError(f"Entity {entity_id} not found")
        updated = entity.model_copy(update={**data, "updated_at": datetime.now()})
        await self.repo.save(updated)
        return updated

    async def delete(self, entity_id: str) -> bool:
        return await self.repo.delete(entity_id)

    def _generate_id(self) -> str:
        import uuid
        return str(uuid.uuid4())[:8]


import pytest

@pytest.mark.asyncio
async def test_create_entity():
    repo = MockRepository()
    service = EntityService(repo)
    entity = await service.create(CreateDTO(name="Test"))
    assert entity.name == "Test"
    assert entity.status == "active"
```

实现说明：
- 遵循分层架构，Service 层不直接依赖具体存储
- 使用 Pydantic 确保数据验证
- 包含基础单元测试""",
}


class _DemoLLM(BaseChatModel):
    """Simulated LLM for demo/testing — generates context-aware placeholder outputs."""

    model_name: str = "demo-llm-v1"

    class Config:
        arbitrary_types_allowed = True

    @property
    def _llm_type(self) -> str:
        return "demo"

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, ChatResult

        prompt = messages[-1].content if messages else ""
        response_text = self._pick_response(prompt)

        message = AIMessage(
            content=response_text,
            usage_metadata={"input_tokens": 500, "output_tokens": 800, "total_tokens": 1300},
        )
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        import asyncio
        await asyncio.sleep(0.3)
        return self._generate(messages, stop, run_manager, **kwargs)

    def _pick_response(self, prompt: str) -> str:
        prompt_lower = prompt.lower()
        if "development plan" in prompt_lower or "开发计划" in prompt or "DEVELOPMENT PLAN" in prompt:
            return _DEMO_RESPONSES["plan"]
        elif "implement" in prompt_lower or "approved development plan" in prompt_lower:
            return _DEMO_RESPONSES["code"]
        else:
            return _DEMO_RESPONSES["product"]


_demo_llm_instance = None


def _get_demo_llm() -> BaseChatModel:
    global _demo_llm_instance
    if _demo_llm_instance is None:
        _demo_llm_instance = _DemoLLM()
    return _demo_llm_instance
