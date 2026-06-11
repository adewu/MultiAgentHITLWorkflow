# SDD: Multi-Agent HITL 系统设计文档

> Software Design Document  
> Version: 1.0  
> Date: 2026-06-08  
> Status: Implemented

---

## 1. 概述

### 1.1 系统目标

构建以 LangGraph 为核心的多 Agent 协作流水线，在关键决策点插入 Human-in-the-Loop (HITL) 审核，实现"AI 生产 + 人工把关"的研发自动化流程。

### 1.2 核心原则

- **透明可控**：每个 Agent 执行步骤和审核节点均可追踪
- **分阶段审核**：不是"做完再审"，而是在关键交接点提前审核
- **可回退**：任何审核节点都支持拒绝→重试→升级的回退链
- **职责匹配**：按 Agent 角色选择 Master / Worker 模型，架构与审计任务优先高能力模型，编码与测试任务优先高性价比模型
- **成本可控**：保留风险等级成本路由作为兜底，预算耗尽自动降级

---

## 2. 系统架构

### 2.1 技术栈

| 层级 | 技术选型 | 职责 |
|------|---------|------|
| 工作流引擎 | LangGraph (StateGraph + Checkpointer) | 有向图状态机、HITL 中断/恢复 |
| Agent 框架 | LangChain Core + 自研 Agent 基类 | Agent 执行、工具调用 |
| 模型层 | OpenAI/Codex Master + DeepSeek Worker | 按 Agent 角色分配 LLM 推理 |
| 审核服务 | FastAPI + WebSocket | 实时审核面板 |
| 持久化 | SQLite (开发) / PostgreSQL (生产) | Checkpoint 存储 |
| 可观测性 | LangSmith / OpenTelemetry | 全链路追踪 |

### 2.2 架构图

```
┌─────────────────────────────────────────────────────────────────┐
│                    LangGraph Workflow Engine                       │
│                                                                   │
│  ┌──────────┐   ┌─────────────┐   ┌──────────┐                  │
│  │ Product  │──→│ HITL: 任务  │──→│ Coder    │                  │
│  │ Analyze  │   │ 指派审核    │   │ Plan Gen │                  │
│  └──────────┘   └─────────────┘   └──────────┘                  │
│       ↑ retry         │                  │                        │
│       └───────────────┘                  ↓                        │
│                              ┌─────────────────┐                  │
│                              │ HITL: 开发计划  │                  │
│                              │ 审核            │                  │
│                              └─────────────────┘                  │
│                                      │                            │
│                          ┌───────────┘                            │
│                          ↓                                        │
│                   ┌──────────┐   ┌──────────┐                    │
│                   │ Code     │──→│ Quality  │                    │
│                   │ Execute  │   │ Gate     │                    │
│                   └──────────┘   └──────────┘                    │
│                        ↑ retry        │                           │
│                        │         ┌────┴────┐                      │
│                        │    Low Risk   High Risk / Low Conf       │
│                        │         │         │                      │
│                        │         ↓         ↓                      │
│                        │   ┌─────────┐  ┌─────────────┐          │
│                        │   │ Deliver │  │ HITL: 最终  │          │
│                        │   └─────────┘  │ 产出审核    │          │
│                        │                └─────────────┘          │
│                        └────────────────────┘                     │
└─────────────────────────────────────────────────────────────────┘
```

---

## 3. 工作流设计

### 3.1 多阶段 Pipeline

系统将一个完整的开发任务分解为 3 个阶段，每个阶段有独立的 HITL 审核点：

| 阶段 | Agent | 产出 | HITL 审核点 | 触发条件 |
|------|-------|------|------------|---------|
| Phase 1 | ProductAgent | 需求 Spec + 任务分配方案 | `review_assignment` | **始终触发** |
| Phase 2 | CoderAgent (plan) | 开发计划 | `review_plan` | **始终触发** |
| Phase 3 | CoderAgent (execute) | 代码实现 | `review_output` | 条件触发 |

### 3.2 HITL 触发规则

#### Checkpoint 1: `review_assignment`（任务指派审核）

- **触发条件**：始终触发（产品→开发的交接是关键决策点）
- **审核内容**：
  - 产品 Agent 的需求理解是否准确
  - 任务分解是否合理
  - Agent 指派是否匹配
  - 优先级和依赖关系是否正确
- **审核人**：产品经理 / 技术负责人

#### Checkpoint 2: `review_plan`（开发计划审核）

- **触发条件**：始终触发（编码前确认方向正确）
- **审核内容**：
  - 架构设计是否合理
  - 实现步骤是否完整
  - 技术选型是否恰当
  - 风险评估是否充分
- **审核人**：Tech Lead / 架构师

#### Checkpoint 3: `review_output`（最终产出审核）

- **触发条件**：动态判断
  - `risk_level == critical`：始终触发
  - `quality_gate.passed == false`：始终触发
  - `confidence < 0.7`：低置信度触发
  - `risk == high && confidence < 0.85`：高风险中等置信度触发
- **审核内容**：
  - 代码正确性和完整性
  - 安全问题
  - 质量门禁报告
- **审核人**：Code Reviewer / 安全工程师

### 3.3 回退与重试策略

每个 HITL 节点支持 3 种审核结果：

| 结果 | 行为 | 说明 |
|------|------|------|
| `approved` | 继续下一阶段 | 审核通过，工作流前进 |
| `modified` | 带反馈重试当前阶段 | 审核人的修改建议注入 Agent 上下文 |
| `rejected` | 带反馈重试或升级 | 重试次数 < max_retries 则重试，否则 escalate |

重试上限：3 次（可配置）。超出后工作流进入 `escalate` 状态，需人工完全接管。

---

## 4. 数据模型

### 4.1 WorkflowState（LangGraph 状态）

```python
class WorkflowState(TypedDict, total=False):
    task: dict              # 原始任务描述
    agent_type: str         # 当前执行的 Agent 类型
    agent_output: str       # Agent 产出
    confidence: float       # 置信度 (0-1)
    phase: str              # 当前阶段标识
    quality_report: dict    # 质量门禁报告
    quality_passed: bool    # 门禁是否通过
    review_status: str      # 审核状态 (pending/approved/rejected/modified)
    review_feedback: str    # 人工反馈内容
    review_decision: dict   # 审核请求详情（供前端展示）
    context_bundle: dict    # Agent 执行上下文
    execution_history: list # 执行历史记录
    retry_count: int        # 当前重试次数
    total_cost_usd: float   # 累计成本
    error: Optional[str]    # 错误信息
```

### 4.2 Task（任务定义）

```python
class Task(BaseModel):
    id: str
    type: TaskType          # product_spec / code_generation / code_review / testing / bug_fix
    title: str
    description: str
    risk_level: RiskLevel   # low / medium / high / critical
    context: Dict[str, Any]
    constraints: List[str]
```

### 4.3 ReviewDecision（审核决策）

```python
class ReviewDecision(BaseModel):
    status: ReviewStatus    # approved / rejected / modified
    reviewer_id: str
    reason: str
    modifications: Optional[Dict[str, Any]]
    timestamp: datetime
```

---

## 5. Agent 设计

### 5.1 Agent Registry

| Agent | 职责 | 模型通道 | 默认模型 | 风险等级 |
|-------|------|----------|---------|---------|
| ProductAgent | 需求理解、Spec 生成、任务分配 | Master | `gpt-4o` | medium |
| CoderAgent | 开发计划制定、代码实现 | Worker | `deepseek-coder` | high |
| ReviewerAgent | 代码审查、质量评估、Codex CLI 静态扫描联动 | Master | `gpt-4o` | medium |
| TesterAgent | 测试用例生成 | Worker | `deepseek-coder` | medium |

### 5.2 Agent 基类设计

所有 Agent 继承自 `BaseAgent`，提供：
- 统一的 `run(task, context)` 接口
- 启发式置信度评估 (`assess_confidence`)
- 自动 token 统计和成本记录

### 5.3 主从双驱模型路由

```
Agent 角色 → 模型通道：
  ProductAgent  → master_llm (OpenAI/Codex)
  ReviewerAgent → master_llm (OpenAI/Codex)
  CoderAgent    → worker_llm (DeepSeek)
  TesterAgent   → worker_llm (DeepSeek)
```

配置项：

```env
OPENAI_API_KEY=sk-your-openai-key
OPENAI_API_BASE=https://api.openai.com/v1
MASTER_MODEL_NAME=gpt-4o

DEEPSEEK_API_KEY=sk-your-deepseek-key
DEEPSEEK_API_BASE=https://api.deepseek.com/v1
WORKER_MODEL_NAME=deepseek-coder

CODEX_CLI_PATH=/usr/local/bin/codex
```

`ModelRouter.get_model_by_agent(agent_name)` 是主入口。未知 Agent 或旧接口调用仍可走风险等级成本路由：

```
风险等级 → 兜底模型：
  low      → tier_1_fast (FAST_MODEL)
  medium   → tier_2_standard (DEFAULT_MODEL)
  high     → tier_2_standard (DEFAULT_MODEL)
  critical → tier_3_advanced (PLANNING_MODEL)

预算降级：
  remaining < $1.0 → 降级到 tier_1
  remaining < $0.3 → 强制 tier_1
```

### 5.4 ReviewerAgent 与 Codex CLI 联动

ReviewerAgent 拥有 `run_command` 工具。审查 CoderAgent 产出时，如果上下文包含具体文件路径，系统提示词会要求它优先执行：

```bash
${CODEX_CLI_PATH} review --path ${file_path}
```

最终 Review 报告必须合并 Codex CLI 静态扫描结果与 ReviewerAgent 自身对安全漏洞、逻辑漏洞、架构一致性和可维护性的判断。

---

## 6. 质量门禁

### 6.1 5 层自动化检查

| Gate | 检查内容 | 阻断性 |
|------|---------|--------|
| format_check | 输出长度、格式有效性 | 阻断 |
| completeness | 关键词覆盖率 ≥ 30% | 非阻断 |
| security_scan | 硬编码密钥、eval、XSS、SQL 注入 | 阻断 |
| consistency | 代码块闭合、括号平衡 | 非阻断 |
| risk_patterns | 危险操作（DROP TABLE、rm -rf、生产访问） | 非阻断 |

### 6.2 门禁与 HITL 联动

- 阻断性 gate 失败 → 强制触发 `review_output`
- 非阻断性 gate 失败 → 降低置信度，可能触发 HITL

---

## 7. 审核服务

### 7.1 接口设计

| 端点 | 方法 | 说明 |
|------|------|------|
| `/` | GET | Web 审核面板 UI |
| `/api/reviews/pending` | GET | 获取待审核列表 |
| `/api/reviews/{task_id}` | GET | 获取审核详情 |
| `/api/reviews/{task_id}/decide` | POST | 提交审核决策 |
| `/api/decisions/{task_id}` | GET | 获取已完成的决策 |
| `/ws` | WebSocket | 实时推送审核事件 |

### 7.2 审核面板

内嵌 Web UI 提供：
- 待审核任务列表（实时更新）
- Agent 产出预览
- 置信度和触发原因展示
- 一键 Approve / Request Changes / Reject
- 反馈文本输入

---

## 8. 可观测性

### 8.1 追踪数据

每次 Agent 执行记录：
- `phase`: 所属阶段
- `agent`: Agent 类型
- `model`: 使用的模型
- `confidence`: 置信度
- `cost_usd`: 本次成本
- `tokens`: 消耗 token 数

### 8.2 关键指标

| 指标 | 计算方式 | 目标 |
|------|---------|------|
| 首次通过率 | 全部 3 个 checkpoint 一次通过 / 总任务 | > 60% |
| 平均重试次数 | 总重试数 / 总任务数 | < 1.5 |
| 单任务成本 | 累计 token 成本 | < $2 |
| HITL 响应时间 | 从暂停到人工决策的时间 | < 30 min |
| 端到端完成时间 | 任务提交到交付 | - |

---

## 9. 部署与运行

### 9.1 开发环境

```bash
# 安装
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # 配置 API Key

# CLI 交互模式
python3 demo_cli.py

# Web 审核面板
python3 demo_server.py  # → http://localhost:8000

# 编程式调用
python3 demo_api.py

# 测试（无需 API Key）
python3 tests/test_workflow.py
```

### 9.2 生产部署建议

| 组件 | 开发 | 生产 |
|------|------|------|
| Checkpoint 存储 | MemorySaver / SQLite | PostgreSQL |
| 审核服务 | 单进程 FastAPI | Gunicorn + Nginx |
| 消息队列 | 内存 | Redis / RabbitMQ |
| 可观测性 | print / 本地 LangSmith | LangSmith Cloud / Datadog |
| 模型调用 | 直连 API | API Gateway + 限流 |

---

## 10. 文件结构

```
MultiAgentHITLWorkflow/
├── docs/
│   └── SDD-Multi-Agent-HITL.md     ← 本文档
├── src/
│   ├── schemas.py                   # 数据模型定义
│   ├── config.py                    # 系统配置、Master/Worker 模型与本地 Codex CLI 路径
│   ├── agents/
│   │   ├── base.py                  # Agent 基类
│   │   ├── registry.py              # Agent 注册表
│   │   ├── product.py               # 产品 Agent
│   │   ├── coder.py                 # 代码 Agent
│   │   ├── reviewer.py              # 审核 Agent
│   │   └── tester.py                # 测试 Agent
│   ├── workflow/
│   │   ├── graph.py                 # LangGraph 工作流定义（3 个 HITL 节点）
│   │   └── runner.py                # 工作流执行管理器
│   ├── quality/
│   │   └── gates.py                 # 5 层质量门禁
│   ├── review/
│   │   └── server.py                # FastAPI 审核服务 + Web UI
│   └── router/
│       └── model_router.py          # 主从双驱模型路由 + 成本降级兜底
├── tests/
│   └── test_workflow.py             # 端到端测试
├── demo_cli.py                      # 交互式 CLI
├── demo_server.py                   # 审核服务启动
├── demo_api.py                      # 编程式 API 演示
├── requirements.txt
└── .env.example
```

---

## 11. 演进计划

### Phase 1 (当前): MVP

- [x] 3 阶段工作流 + 3 个 HITL 节点
- [x] 4 类专业 Agent
- [x] 质量门禁 5 层检查
- [x] CLI + Web 审核面板
- [x] 主从双驱模型路由
- [x] 成本感知模型路由兜底
- [x] ReviewerAgent 联动 Codex CLI 静态扫描
- [x] 端到端测试覆盖

### Phase 2: 增强

- [ ] PostgreSQL 持久化（跨进程恢复）
- [ ] LangSmith 全链路追踪集成
- [ ] 审核超时自动升级
- [ ] 多审核人工作流（审批链）
- [ ] 审核数据回流到 Eval 评估集

### Phase 3: 规模化

- [ ] 多租户支持
- [ ] 审核人员权限分组
- [ ] 自适应阈值（基于历史审核数据）
- [ ] 与 CI/CD 集成（自动提交 PR）
- [ ] A/B 模型评测
