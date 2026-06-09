"""Base Agent class with memory, skills, and tool-calling support."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import BaseTool

from src.schemas import AgentResult, Task


class BaseAgent(ABC):
    """Base class for all specialized agents.

    Supports:
    - System prompt with memory injection
    - Tool calling (skills + MCP tools)
    - Multi-turn tool execution loop
    """

    name: str = "base_agent"
    system_prompt: str = "You are a helpful AI assistant."
    max_tool_rounds: int = 5

    def __init__(self, llm: BaseChatModel, tools: Optional[List[BaseTool]] = None):
        self.llm = llm
        self.tools = tools or []
        if self.tools:
            self.llm_with_tools = self.llm.bind_tools(self.tools)
        else:
            self.llm_with_tools = self.llm

    async def run(
        self,
        task: Task,
        context: Optional[Dict[str, Any]] = None,
        memory_context: str = "",
        workspace_path: str = "",
    ) -> AgentResult:
        """Execute the agent on a task with memory and tool support."""
        start = time.perf_counter()
        context = context or {}

        system = self._build_system_prompt(memory_context, workspace_path)
        prompt = self.build_prompt(task, context)
        messages = [
            SystemMessage(content=system),
            HumanMessage(content=prompt),
        ]

        total_input_tokens = 0
        total_output_tokens = 0
        tools_called: List[str] = []

        if self.tools:
            # Tool-calling loop
            for _round in range(self.max_tool_rounds):
                response = await self.llm_with_tools.ainvoke(messages)
                usage = response.usage_metadata or {}
                total_input_tokens += usage.get("input_tokens", 0)
                total_output_tokens += usage.get("output_tokens", 0)

                if not response.tool_calls:
                    break

                messages.append(response)
                for tc in response.tool_calls:
                    tool_name = tc["name"]
                    tool_args = tc["args"]
                    tools_called.append(tool_name)

                    tool_result = await self._execute_tool(tool_name, tool_args)
                    messages.append(ToolMessage(content=tool_result, tool_call_id=tc["id"]))

            final_content = response.content if isinstance(response.content, str) else str(response.content)
        else:
            # Simple single-shot invocation
            response = await self.llm.ainvoke(messages)
            usage = response.usage_metadata or {}
            total_input_tokens = usage.get("input_tokens", 0)
            total_output_tokens = usage.get("output_tokens", 0)
            final_content = response.content

        latency_ms = (time.perf_counter() - start) * 1000
        confidence = self.assess_confidence(final_content, task)

        return AgentResult(
            agent_name=self.name,
            output=final_content,
            confidence=confidence,
            model_used=getattr(self.llm, "model_name", "unknown"),
            input_tokens=total_input_tokens,
            output_tokens=total_output_tokens,
            latency_ms=latency_ms,
            tools_called=tools_called,
        )

    def _build_system_prompt(self, memory_context: str, workspace_path: str) -> str:
        """Compose the full system prompt with memory and workspace context."""
        parts = [self.system_prompt]

        if workspace_path:
            parts.append(f"\n\n## 工作目录\n当前项目的工作目录: {workspace_path}")

        if memory_context:
            parts.append(f"\n\n{memory_context}")

        if self.tools:
            tool_desc = "\n## 可用工具\n你可以调用以下工具来完成任务:\n"
            for t in self.tools:
                tool_desc += f"- **{t.name}**: {t.description.split(chr(10))[0]}\n"
            tool_desc += "\n在需要时使用工具获取信息或执行操作，然后基于结果给出最终答案。"
            parts.append(tool_desc)

        return "\n".join(parts)

    async def _execute_tool(self, tool_name: str, tool_args: Dict[str, Any]) -> str:
        """Execute a tool by name."""
        for tool in self.tools:
            if tool.name == tool_name:
                try:
                    if hasattr(tool, "coroutine") and tool.coroutine:
                        result = await tool.ainvoke(tool_args)
                    else:
                        result = tool.invoke(tool_args)
                    return str(result)
                except Exception as e:
                    return f"Tool error ({tool_name}): {e}"
        return f"Unknown tool: {tool_name}"

    @abstractmethod
    def build_prompt(self, task: Task, context: Dict[str, Any]) -> str:
        """Build the task-specific prompt."""
        ...

    def assess_confidence(self, output: str, task: Task) -> float:
        """Heuristic confidence assessment based on output characteristics."""
        score = 0.8

        if len(output) < 50:
            score -= 0.2
        if "I'm not sure" in output or "I cannot" in output:
            score -= 0.3
        if "TODO" in output or "FIXME" in output:
            score -= 0.15
        if task.risk_level.value in ("high", "critical"):
            score -= 0.1

        return max(0.0, min(1.0, score))
