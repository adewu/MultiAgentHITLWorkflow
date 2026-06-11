# 实现步骤记录

> 本文档完整记录了 Multi-Agent HITL Workflow 系统从初始 demo 到正式项目的所有实现步骤。

---

## 阶段一：基础 Demo 实现

### 1.1 技术选型

经过 Microsoft Agent Framework (MAF) 与 LangGraph 的详细横评，最终选择 **LangGraph** 作为核心框架：

| 维度 | LangGraph | MAF |
|------|-----------|-----|
| HITL 支持 | 原生 `interrupt_before` | 需要自建中间件 |
| 状态管理 | 内置 Checkpointer | 需要额外实现 |
| 模型灵活性 | 支持任意 LLM | 倾向 Azure OpenAI |
| 可视化 | Mermaid 内置导出 | 需第三方工具 |
| 社区生态 | LangChain 生态丰富 | 企业级但封闭 |

### 1.2 工作流设计

设计了三重 HITL 审核的多 Agent 流水线：

```
产品Agent → [HITL 1: 任务指派审核] → 开发Agent(计划) → [HITL 2: 计划审核]
    → 开发Agent(编码) → 质量门禁 → [HITL 3: 条件触发] → 交付
```

### 1.3 初始目录结构

```
MultiAgentHITLWorkflow/
├── src/
│   ├── agents/         # Agent 基类 + 四个专业 Agent
│   ├── workflow/       # LangGraph 图定义
│   ├── quality/        # 五层质量门禁
│   ├── router/         # 主从双驱模型路由 + 成本兜底
│   └── review/         # HITL 审核服务
├── tests/              # 端到端测试
└── docs/               # 设计文档
```

---

## 阶段二：Web 控制台

### 2.1 需求

将命令行 HITL 交互改为 Web 界面，支持：
- 任务提交表单
- 工作流可视化 (Mermaid)
- 实时执行日志 (WebSocket)
- HITL 审核面板

### 2.2 实现方案

使用 **FastAPI** 构建全功能 Web 应用：

```python
# src/review/server.py
app = FastAPI(title="Multi-Agent HITL Workflow Console")

@app.post("/api/tasks")           # 提交任务
@app.get("/api/reviews/pending")  # 查看待审核
@app.post("/api/reviews/decide")  # 提交审核决策
@app.websocket("/ws")             # 实时推送
```

### 2.3 Mermaid 渲染问题解决

LangGraph 导出的 Mermaid 图含 HTML 标签导致前端解析失败。解决方案：
1. 自定义简化版 Mermaid 图定义（`/api/workflow/mermaid`）
2. 前端使用 `mermaid.render()` 生成 SVG 后注入 DOM

---

## 阶段三：项目正式化

### 3.1 配置管理 (pydantic-settings)

```python
# src/config.py
class Settings(BaseSettings):
    openai_api_key: str = ""
    openai_api_base: str = "https://api.openai.com/v1"
    master_model_name: str = "gpt-4o"
    deepseek_api_key: str = ""
    deepseek_api_base: str = "https://api.deepseek.com/v1"
    worker_model_name: str = "deepseek-coder"
    codex_cli_path: str = "/usr/local/bin/codex"
    default_model: str = "deepseek-chat"
    confidence_threshold: float = 0.7
    max_retries: int = 3
    ...
```

通过 `.env` 文件或环境变量自动加载，支持多环境切换。

### 3.2 Master-Worker 模型路由

```python
# src/router/model_router.py
class ModelRouter:
    def __init__(self, budget_usd: float = 0.0):
        self.master_llm = self._create_master_llm()
        self.worker_llm = self._create_worker_llm()

    def get_model_by_agent(self, agent_name: str) -> BaseChatModel:
        if agent_name.lower() in {"productagent", "revieweragent"}:
            return self.master_llm
        if agent_name.lower() in {"coderagent", "testeragent"}:
            return self.worker_llm
        return self.get_llm(RiskLevel.MEDIUM)
```

ProductAgent 与 ReviewerAgent 使用 OpenAI/Codex Master 模型；CoderAgent 与 TesterAgent 使用 DeepSeek Worker 模型。DeepSeek 通过 OpenAI 兼容 API 格式接入 `langchain_openai.ChatOpenAI`。旧的风险等级成本路由仍保留为兜底路径，并在预算不足时降级到低成本 tier。

### 3.3 ReviewerAgent + Codex CLI 审核

```python
# src/agents/reviewer.py
system_prompt = f"""
Mandatory Codex CLI audit workflow:
- 优先利用 run_command 调用本地 codex 命令行工具进行静态扫描。
- 命令格式通常为：`{settings.codex_cli_path} review --path {{file_path}}`。
- 结合 Codex CLI 输出和自身架构思维给出最终 Review 报告。
"""
```

当上下文提供 `file_path`、`file_paths` 或 `changed_files` 时，ReviewerAgent 会在 prompt 中生成必须执行的 Codex CLI 静态扫描命令，并要求最终报告合并 CLI 输出、安全漏洞、逻辑漏洞与架构审查结论。

### 3.4 Demo 模式

无 API Key 时自动启用 `_DemoLLM`，返回上下文感知的模拟响应，确保工作流可完整测试。若只缺少 Master 或 Worker 其中一侧的 Key，对应角色单独降级到 Demo LLM。

### 3.5 工程化文件

| 文件 | 用途 |
|------|------|
| `pyproject.toml` | 现代 Python 项目管理 |
| `Makefile` | 统一开发命令 |
| `Dockerfile` | 容器化部署 |
| `.gitignore` | Git 忽略规则 |
| `src/logging_config.py` | structlog 结构化日志 |

---

## 阶段四：项目制工作流

### 4.1 概念模型

将系统从"全局任务列表"改为"项目制"：

```
项目 (Project)
  ├── workspace_path: 关联的文件系统目录
  ├── task_1: 第一个任务 + 结果
  ├── task_2: 第二个任务 + 结果
  └── memories: 积累的项目知识
```

### 4.2 UI 改造

- **左侧边栏**：项目列表 + 状态指示
- **右侧主区**：项目详情 → 任务提交 + 历史列表 + 工作流全景图
- **任务详情**：阶段进度条 + HITL 审核面板 + 执行日志

---

## 阶段五：持久化 + 记忆 + Skills + MCP

### 5.1 持久化层 (SQLite)

```python
# src/persistence/store.py
# 四张核心表：
#   projects      — 项目元数据
#   tasks         — 任务记录 + 结果
#   agent_memory  — Agent 记忆条目
#   task_logs     — 执行日志
```

数据存储在 `data/workflow.sqlite`，服务重启不丢失数据。

### 5.2 Agent 记忆系统

```python
# src/agents/memory.py
class AgentMemoryManager:
    def recall(self) -> str:           # 提取项目记忆注入 prompt
    def recall_task_history(self) -> str:  # 获取最近任务摘要
    def remember(self, type, content):     # 存储新记忆
```

记忆类型：
| 类型 | 含义 | 示例 |
|------|------|------|
| `decision` | 关键决策 | "选择 React 而非 Vue" |
| `pattern` | 代码模式 | "使用 Context API 管理状态" |
| `tech_stack` | 技术栈 | "项目使用 TypeScript + Tailwind" |
| `user_preference` | 用户偏好 | "用户偏好暗色主题" |
| `lesson_learned` | 经验教训 | "上次因缺少错误处理被拒" |
| `code_structure` | 代码结构 | "src/components/ 下放 UI 组件" |

记忆在每次 Agent 调用时自动注入 system prompt，实现**项目内的持续学习**。

### 5.3 Agent Skills (工具调用)

```python
# src/agents/skills/registry.py
AGENT_SKILLS = {
    "ProductAgent": [read_file, list_directory, search_in_files, fetch_url],
    "CoderAgent":   [read_file, write_file, list_directory, search_in_files,
                     run_command, run_python, fetch_url],
    "ReviewerAgent":[read_file, list_directory, search_in_files, run_command],
    "TesterAgent":  [read_file, write_file, list_directory, run_command, run_python],
}
```

Agent 支持多轮工具调用（最多 5 轮），在执行过程中可以：
- **读取项目现有代码** (read_file)
- **写入新文件到 workspace** (write_file)
- **执行 shell 命令** (run_command)
- **运行 Python 代码验证** (run_python)
- **浏览目录结构** (list_directory)
- **搜索代码** (search_in_files)
- **获取网页内容** (fetch_url)

### 5.4 MCP 集成

```python
# src/agents/skills/mcp_client.py
class MCPClientManager:
    async def connect(server_name) -> List[MCPTool]
    async def call_tool(server_name, tool_name, arguments) -> str
    def get_langchain_tools(server_name) -> List[StructuredTool]
```

支持通过项目目录下的 `.mcp.json` 配置外部 MCP 服务器：

```json
{
  "servers": [
    {"name": "filesystem", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path"]}
  ]
}
```

### 5.5 BaseAgent 改造

```python
# src/agents/base.py
class BaseAgent:
    async def run(self, task, context, memory_context="", workspace_path=""):
        # 1. 组装 system prompt (角色 + 记忆 + 工具描述)
        # 2. 构建用户 prompt (任务 + 上下文)
        # 3. 多轮工具调用循环
        # 4. 返回最终结果
```

---

## 阶段六：验证结果

### 6.1 Master-Worker 正式流程验证

提交"健身组间休息计时器"任务，三重 HITL 全链路走通：
- ✅ HITL 1 (任务指派审核) → 通过
- ✅ HITL 2 (开发计划审核) → 通过
- ✅ 质量门禁自动通过（低风险 + 高置信度）
- ✅ 总成本 ~$0.003，置信度 90%

### 6.2 工具调用验证

CoderAgent 在实际执行中**主动使用了工具**：
1. `list_directory` — 检查 workspace 目录结构
2. `read_file` — 查看已有文件
3. `write_file` — 将生成的 HTML 写入 `output/gym-timer/index.html`
4. `run_command` — 验证文件创建成功
5. `run_python` — 验证 HTML 结构有效

最终产出：一个 18KB 的完整单页健身计时器。

### 6.3 持久化验证

- ✅ 服务器重启后项目数据完好
- ✅ 任务历史和执行日志持久保存
- ✅ Agent 记忆跨任务保留

---

## 当前系统能力总结

| 能力 | 状态 | 说明 |
|------|------|------|
| 多 Agent 协作 | ✅ | Product → Coder (plan → execute) |
| 三重 HITL | ✅ | 任务指派 / 计划 / 产出 |
| Web 控制台 | ✅ | 项目制 UI + 实时推送 |
| 持久化 | ✅ | SQLite，重启不丢数据 |
| Agent 记忆 | ✅ | 项目级知识积累 |
| 工具调用 | ✅ | 文件/命令/搜索/网络 7 种工具 |
| MCP 集成 | ✅ | 可接入外部 MCP 服务器 |
| Master-Worker 模型路由 | ✅ | Product/Reviewer 走 OpenAI/Codex，Coder/Tester 走 DeepSeek |
| Codex CLI 审核联动 | ✅ | ReviewerAgent 通过 run_command 调用本地 Codex CLI 静态扫描 |
| Demo 模式 | ✅ | 无 Key 可测试全流程 |
| 成本控制 | ✅ | 保留三级模型 + 预算管理作为兜底 |
| 质量门禁 | ✅ | 五层自动检查 |
| Docker 部署 | ✅ | 一键容器化 |
