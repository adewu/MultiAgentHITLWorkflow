# LangGraph HITL — Multi-Agent Workflow with Human-in-the-Loop

基于 [LangGraph](https://github.com/langchain-ai/langgraph) 构建的多 Agent 协作系统。

支持 **持久化项目管理**、**Agent 记忆**、**工具调用(Skills)**、**MCP 集成**、三重 HITL 审核门禁。

---

## 核心特性

| 特性 | 说明 |
|------|------|
| **项目制工作流** | 一个项目 = 一个工作流上下文，支持持续迭代 |
| **持久化存储** | SQLite 存储项目/任务/历史，重启不丢数据 |
| **Agent 记忆** | 项目级知识积累，Agent 越用越"了解"你的项目 |
| **工具调用 (Skills)** | Agent 可读写文件、执行命令、搜索代码、访问网络 |
| **MCP 集成** | 通过 MCP 协议接入外部工具服务器 |
| **多 Agent 协作** | Product → Coder → Reviewer → Tester |
| **三重 HITL 审核** | 任务指派、开发计划、最终产出三个人工检查点 |
| **成本感知路由** | 根据风险自动选模型，预算耗尽自动降级 |
| **质量门禁** | 格式/完整性/安全性/一致性/风险五层自动检查 |
| **Web 控制台** | 项目管理 + 实时可视化 + 在线审核 |
| **Demo 模式** | 无 API Key 时自动模拟，可体验全流程 |

---

## 架构

```
┌────────────────────────────────────────────────────────────────┐
│                 Web Console (localhost:8000)                      │
│   项目管理 │ 任务历史 │ 工作流图 │ HITL 审核 │ 实时日志         │
└────────────────────────────┬───────────────────────────────────┘
                             │ WebSocket / REST API
┌────────────────────────────▼───────────────────────────────────┐
│                      FastAPI Server                               │
│   Projects CRUD │ Tasks │ Reviews │ Persistence (SQLite)          │
└────────────────────────────┬───────────────────────────────────┘
                             │
┌────────────────────────────▼───────────────────────────────────┐
│                  LangGraph Workflow Engine                        │
│                                                                  │
│  product_analyze ──→ [HITL 1] ──→ plan_generation ──→ [HITL 2]  │
│       ──→ code_execution ──→ quality_gate ──→ [HITL 3] ──→ done │
│                                                                  │
│  Memory Injection │ Tool Calling │ MCP Integration                │
└────────────────────────────┬───────────────────────────────────┘
                             │
┌────────────────────────────▼───────────────────────────────────┐
│  Model Router   │  Skills (7 tools)  │  MCP Client  │  Memory   │
│  (DeepSeek)     │  read/write/exec   │  外部服务器  │  (SQLite) │
└────────────────────────────────────────────────────────────────┘
```

---

## 快速开始

### 1. 环境准备

```bash
cd /Users/ethan.wu/Documents/LangGraph-demo
python3 -m venv .venv && source .venv/bin/activate
make install
```

### 2. 配置 DeepSeek API

```bash
cp .env.example .env
# 编辑 .env，填入 DEEPSEEK_API_KEY
```

> 不配置 Key 则自动进入 Demo 模式。

### 3. 启动

```bash
make serve
```

打开 http://localhost:8000 → 创建项目 → 提交任务 → 审核 → 查看结果。

---

## Agent 能力

| Agent | 角色 | 工具 |
|-------|------|------|
| **ProductAgent** | 需求分析 + 任务分配 | read_file, list_directory, search_in_files, fetch_url |
| **CoderAgent** | 计划 + 编码 | read_file, **write_file**, list_directory, search_in_files, **run_command**, run_python, fetch_url |
| **ReviewerAgent** | 代码审查 | read_file, list_directory, search_in_files, run_command |
| **TesterAgent** | 测试生成 | read_file, write_file, list_directory, run_command, run_python |

配置 Workspace Path 后，Agent 可**直接操作你的项目文件**。

---

## 文档

| 文档 | 内容 |
|------|------|
| [使用说明](docs/USAGE.md) | 完整操作指南 |
| [实现步骤](docs/IMPLEMENTATION.md) | 所有实现阶段的详细记录 |
| [设计文档](docs/SDD-Multi-Agent-HITL.md) | 系统架构设计 (SDD) |

---

## 项目结构

```
LangGraph-demo/
├── pyproject.toml              # 项目元数据
├── Makefile                    # 开发命令集 (make serve/test/lint)
├── requirements.txt            # 依赖锁定
├── Dockerfile                  # 容器化
├── .env.example                # 环境变量模板
├── .mcp.json.example           # MCP 服务器配置模板
│
├── src/
│   ├── config.py               # 配置中心 (pydantic-settings)
│   ├── schemas.py              # 数据模型 (Pydantic + TypedDict)
│   ├── logging_config.py       # 结构化日志
│   │
│   ├── agents/
│   │   ├── base.py             # Agent 基类 (记忆 + 工具调用)
│   │   ├── product.py          # 产品 Agent
│   │   ├── coder.py            # 开发 Agent
│   │   ├── reviewer.py         # 审核 Agent
│   │   ├── tester.py           # 测试 Agent
│   │   ├── memory.py           # 记忆管理器
│   │   └── skills/
│   │       ├── registry.py     # 技能注册表
│   │       ├── file_tools.py   # 文件操作工具
│   │       ├── shell_tools.py  # 命令执行工具
│   │       ├── web_tools.py    # 网络访问工具
│   │       └── mcp_client.py   # MCP 协议客户端
│   │
│   ├── workflow/
│   │   ├── graph.py            # LangGraph 工作流 (记忆 + 工具)
│   │   └── runner.py           # 工作流执行器
│   │
│   ├── persistence/
│   │   └── store.py            # SQLite 持久化层
│   │
│   ├── quality/
│   │   └── gates.py            # 五层质量门禁
│   │
│   ├── review/
│   │   └── server.py           # FastAPI Web 控制台
│   │
│   └── router/
│       └── model_router.py     # 成本感知模型路由
│
├── tests/                      # 端到端测试
├── docs/                       # 文档
│   ├── USAGE.md                # 使用说明
│   ├── IMPLEMENTATION.md       # 实现步骤
│   └── SDD-Multi-Agent-HITL.md # 系统设计文档
│
├── data/                       # 运行时数据 (SQLite)
└── output/                     # Agent 生成的项目文件
```

---

## 开发

```bash
make test          # 运行测试
make lint          # 代码检查
make format        # 格式化
make typecheck     # 类型检查
make docker-build  # Docker 构建
```

---

## License

MIT
