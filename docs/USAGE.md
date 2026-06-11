# 使用说明

> 完整的系统使用指南，覆盖安装、配置、日常使用和进阶操作。

---

## 1. 安装

### 前置要求

- Python 3.9+
- pip / make
- OpenAI API Key（Master 模型，可选）
- DeepSeek API Key（Worker 模型，可选）
- Codex CLI（ReviewerAgent 静态扫描，可选；未安装时 ReviewerAgent 会在报告中说明工具不可用）

### 安装步骤

```bash
cd /Users/ethan.wu/Documents/MultiAgentHITLWorkflow

# 创建虚拟环境（如尚未创建）
python3 -m venv .venv
source .venv/bin/activate

# 安装依赖
make install
# 或
.venv/bin/pip install -r requirements.txt
```

### 配置 API Key

```bash
cp .env.example .env
# 编辑 .env，填入你的 OpenAI / DeepSeek API Key
```

`.env` 关键配置项：

```env
# Master 模型：ProductAgent / ReviewerAgent
OPENAI_API_KEY=sk-your-openai-key
OPENAI_API_BASE=https://api.openai.com/v1
MASTER_MODEL_NAME=gpt-4o

# Worker 模型：CoderAgent / TesterAgent
DEEPSEEK_API_KEY=sk-your-deepseek-key
DEEPSEEK_API_BASE=https://api.deepseek.com/v1
WORKER_MODEL_NAME=deepseek-coder

# ReviewerAgent 调用本地 Codex CLI 静态扫描
CODEX_CLI_PATH=/usr/local/bin/codex

# 可选 — 旧成本分层兜底模型
DEFAULT_MODEL=deepseek-chat
PLANNING_MODEL=deepseek-reasoner
FAST_MODEL=deepseek-chat

# 可选 — 工作流参数
CONFIDENCE_THRESHOLD=0.7
MAX_RETRIES=3
TASK_BUDGET_USD=5.0
```

---

## 2. 启动服务

```bash
make serve
```

或手动启动：

```bash
.venv/bin/python -m uvicorn src.review.server:app --host 0.0.0.0 --port 8000 --reload
```

访问 http://localhost:8000 打开 Web 控制台。

### 端口被占用？

```bash
/usr/sbin/lsof -ti:8000 | xargs kill -9
make serve
```

---

## 3. 基本操作流程

### 3.1 创建项目

1. 点击左侧边栏 **"+ 新建项目"**
2. 填写项目名称和描述
3. **Workspace Path**（关键）：填入你的项目文件系统路径
   - 填入后，Agent 将能直接读写该目录中的文件
   - 不填则 Agent 只输出文本，不操作文件系统

```
项目名称: 健身计时器
描述: 网页版组间休息计时器
Workspace Path: /Users/ethan.wu/projects/gym-timer
```

### 3.2 提交任务

在项目页面的"提交新任务"表单中：

| 字段 | 说明 | 示例 |
|------|------|------|
| 任务标题 | 简洁描述做什么 | "实现倒计时组件" |
| 任务描述 | 详细需求 | "单 HTML 文件，暗色主题…" |
| 类型 | code_generation / bug_fix / testing | code_generation |
| 风险 | low / medium / high / critical | low |

### 3.3 HITL 审核

任务提交后会依次经过：

1. **HITL 1 — 任务指派审核**
   - 产品 Agent 输出需求 Spec 和任务分配方案
   - 你审核是否合理，可选：通过 / 修改 / 拒绝

2. **HITL 2 — 开发计划审核**
   - 开发 Agent 输出架构设计和实现步骤
   - 你确认计划可行后点"通过"，Agent 开始编码

3. **HITL 3 — 最终产出审核**（条件触发）
   - 仅在以下情况触发：置信度低 / 质量门禁失败 / 高风险任务
   - 低风险 + 高置信度任务会自动交付

每个审核节点都支持**输入反馈**，Agent 会根据反馈重试。最多重试 3 次后升级处理。

### 3.4 查看任务历史

在项目页面下方的"任务历史"区域：
- 显示所有已完成/进行中/失败的任务
- 点击任务查看详细执行日志和产出
- 显示每个任务的成本和置信度

---

## 4. 进阶使用

### 4.1 持续迭代模式

同一项目中多次提交任务，Agent 会**自动积累记忆**：

```
任务 1: "搭建基础框架" → Agent 记住了项目用 React + TypeScript
任务 2: "添加用户认证" → Agent 自动参考已有代码结构
任务 3: "添加暗色模式" → Agent 遵循之前建立的 CSS 约定
```

记忆类型包括：技术栈选择、代码模式、用户偏好（来自你的 HITL 反馈）、经验教训。

### 4.2 Agent 工具调用

当 Workspace Path 配置后，Agent 拥有文件操作能力：

| 工具 | Agent | 功能 |
|------|-------|------|
| `read_file` | 全部 | 读取项目文件 |
| `write_file` | Coder, Tester | 创建/修改文件 |
| `list_directory` | 全部 | 浏览目录结构 |
| `search_in_files` | 全部 | 搜索代码内容 |
| `run_command` | Coder, Reviewer, Tester | 执行 shell 命令 |
| `run_python` | Coder, Tester | 运行 Python 验证 |
| `fetch_url` | Product, Coder | 获取网页/API 内容 |

Agent 在执行过程中会自主决定是否需要使用工具。

ReviewerAgent 在有具体 `file_path` / `changed_files` 上下文时，会优先通过 `run_command` 调用本地 Codex CLI：

```bash
${CODEX_CLI_PATH} review --path /path/to/file
```

最终 Review 报告会结合 Codex CLI 输出和 ReviewerAgent 自身的架构、安全、逻辑审查判断。

### 4.3 MCP 外部工具集成

在你的项目 workspace 目录下创建 `.mcp.json`：

```json
{
  "servers": [
    {
      "name": "filesystem",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/project"],
      "env": {}
    },
    {
      "name": "github",
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-github"],
      "env": {"GITHUB_PERSONAL_ACCESS_TOKEN": "ghp_xxx"}
    }
  ]
}
```

Agent 将自动发现并使用 MCP 服务器提供的工具。

### 4.4 API 编程访问

除 Web UI 外，所有功能都可通过 REST API 访问：

```bash
# 创建项目
curl -X POST http://localhost:8000/api/projects \
  -H "Content-Type: application/json" \
  -d '{"name":"我的项目","description":"描述","workspace_path":"/path"}'

# 提交任务
curl -X POST http://localhost:8000/api/tasks \
  -H "Content-Type: application/json" \
  -d '{"project_id":"proj-xxx","title":"任务","description":"详细描述","task_type":"code_generation","risk_level":"low"}'

# 查看项目任务历史
curl http://localhost:8000/api/projects/proj-xxx

# 查看待审核
curl http://localhost:8000/api/reviews/pending

# 提交审核决策
curl -X POST http://localhost:8000/api/reviews/decide \
  -H "Content-Type: application/json" \
  -d '{"task_id":"task-xxx","status":"approved","feedback":"方案合理"}'
```

---

## 5. 模型配置

### 主从双驱路由

`ModelRouter.get_model_by_agent()` 优先按 Agent 角色分配模型：

| Agent | 模型通道 | 默认模型 | 配置项 |
|-------|----------|----------|--------|
| ProductAgent | Master | `gpt-4o` | `OPENAI_API_KEY`, `OPENAI_API_BASE`, `MASTER_MODEL_NAME` |
| ReviewerAgent | Master | `gpt-4o` | `OPENAI_API_KEY`, `OPENAI_API_BASE`, `MASTER_MODEL_NAME` |
| CoderAgent | Worker | `deepseek-coder` | `DEEPSEEK_API_KEY`, `DEEPSEEK_API_BASE`, `WORKER_MODEL_NAME` |
| TesterAgent | Worker | `deepseek-coder` | `DEEPSEEK_API_KEY`, `DEEPSEEK_API_BASE`, `WORKER_MODEL_NAME` |

### 成本分层兜底

旧的 `get_llm(risk_level)` 成本感知路由仍保留，用于未知 Agent 或兼容旧调用：

| 任务风险 | 兜底模型 | 说明 |
|---------|---------|------|
| low | `FAST_MODEL` (`deepseek-chat`) | 快速、低成本 |
| medium | `DEFAULT_MODEL` (`deepseek-chat`) | 标准推理 |
| high | `DEFAULT_MODEL` (`deepseek-chat`) | 标准推理 |
| critical | `PLANNING_MODEL` (`deepseek-reasoner`) | 深度推理 |

当剩余预算过低时，兜底路由会降级到 `tier_1_fast`。

### 自定义模型与 CLI 路径

通过 `.env` 覆盖：

```env
MASTER_MODEL_NAME=gpt-4o
WORKER_MODEL_NAME=deepseek-coder
OPENAI_API_BASE=https://api.openai.com/v1
DEEPSEEK_API_BASE=https://api.deepseek.com/v1
CODEX_CLI_PATH=/usr/local/bin/codex
```

`DEEPSEEK_BASE_URL` 作为旧变量名仍兼容，但推荐使用 `DEEPSEEK_API_BASE`。

---

## 6. 数据管理

### 数据存储位置

```
data/workflow.sqlite    — 项目、任务、记忆、日志
data/checkpoints.sqlite — LangGraph 工作流检查点
```

### 备份

```bash
cp data/workflow.sqlite data/workflow.sqlite.bak
```

### 重置

```bash
rm -f data/workflow.sqlite
# 下次启动时自动重建空数据库
```

---

## 7. 故障排查

### 端口被占用

```bash
/usr/sbin/lsof -ti:8000 | xargs kill -9
```

### ModuleNotFoundError

确保使用 venv 中的 Python：

```bash
.venv/bin/python demo_server.py
# 或
make serve
```

### API Key / Base URL 错误

检查 `.env` 文件中的 `OPENAI_API_KEY`、`DEEPSEEK_API_KEY` 是否正确，以及：

- `OPENAI_API_BASE=https://api.openai.com/v1`
- `DEEPSEEK_API_BASE=https://api.deepseek.com/v1`

验证连通性：

```bash
.venv/bin/python -c "
from src.config import settings
print(f'Has OpenAI key: {settings.has_openai_key}')
print(f'Has DeepSeek key: {settings.has_deepseek_key}')
print(f'Demo mode: {settings.is_demo_mode}')
"
```

### Codex CLI 扫描失败

ReviewerAgent 会从 `CODEX_CLI_PATH` 读取本地 Codex CLI 路径。确认路径存在：

```bash
which codex
codex --help
```

如果你的安装路径不是 `/usr/local/bin/codex`，请在 `.env` 中覆盖 `CODEX_CLI_PATH`。

### Agent 工具调用失败

确保 Workspace Path 指向一个存在的目录，且进程有读写权限。

---

## 8. 开发者指南

### 运行测试

```bash
make test          # 运行所有测试
make test-cov      # 测试 + 覆盖率报告
```

### 代码质量

```bash
make lint          # ruff 检查
make format        # ruff 格式化
make typecheck     # mypy 类型检查
```

### 添加新 Agent

1. 在 `src/agents/` 下创建新文件
2. 继承 `BaseAgent`，实现 `build_prompt()`
3. 在 `src/agents/skills/registry.py` 中注册工具列表
4. 在 `src/workflow/graph.py` 中添加工作流节点

### 添加新 Skill/工具

1. 在 `src/agents/skills/` 下创建工具文件
2. 使用 `@tool` 装饰器定义函数
3. 在 `registry.py` 的 `AGENT_SKILLS` 中分配给相应 Agent

---

## 9. 部署

### Docker

```bash
make docker-build   # 构建镜像
make docker-run     # 运行容器
```

### 生产环境

```bash
ENV=production .venv/bin/uvicorn src.review.server:app \
    --host 0.0.0.0 --port 8000 --workers 4
```

生产建议：
- 设置 `ENV=production` 启用 JSON 日志格式
- 使用 Nginx/Caddy 反向代理 + HTTPS
- 将 SQLite 替换为 PostgreSQL（大规模场景）
- 启用 LangSmith 追踪：`LANGCHAIN_TRACING_V2=true`
