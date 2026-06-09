"""MCP (Model Context Protocol) client integration for agents.

Allows agents to connect to external MCP tool servers and use their
capabilities as part of the workflow.

Configuration in .env:
    MCP_SERVERS='[{"name":"filesystem","command":"npx","args":["-y","@modelcontextprotocol/server-filesystem","/path"]}]'

Or via project-level config stored in the project workspace.
"""

from __future__ import annotations

import asyncio
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from langchain_core.tools import StructuredTool


@dataclass
class MCPServerConfig:
    """Configuration for an MCP server."""
    name: str
    command: str
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    workspace_path: str = ""


@dataclass
class MCPTool:
    """A tool exposed by an MCP server."""
    name: str
    description: str
    input_schema: Dict[str, Any]
    server_name: str


class MCPClientManager:
    """Manages connections to MCP servers and exposes their tools.

    This is a simplified stdio-based MCP client that communicates with
    MCP servers via JSON-RPC over stdin/stdout.
    """

    def __init__(self):
        self._servers: Dict[str, MCPServerConfig] = {}
        self._processes: Dict[str, subprocess.Popen] = {}
        self._tools: Dict[str, List[MCPTool]] = {}
        self._request_id = 0

    def register_server(self, config: MCPServerConfig):
        """Register an MCP server configuration."""
        self._servers[config.name] = config

    async def connect(self, server_name: str) -> List[MCPTool]:
        """Connect to an MCP server and discover its tools."""
        if server_name not in self._servers:
            raise ValueError(f"Unknown MCP server: {server_name}")

        config = self._servers[server_name]
        cmd = [config.command] + config.args

        env = {**dict(__import__("os").environ), **config.env}
        if config.workspace_path:
            env["MCP_WORKSPACE"] = config.workspace_path

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                env=env,
            )
            self._processes[server_name] = proc

            await self._send_initialize(server_name)
            tools = await self._list_tools(server_name)
            self._tools[server_name] = tools
            return tools

        except Exception as e:
            raise RuntimeError(f"Failed to connect to MCP server '{server_name}': {e}")

    async def call_tool(self, server_name: str, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Call a tool on a connected MCP server."""
        if server_name not in self._processes:
            raise RuntimeError(f"Not connected to MCP server: {server_name}")

        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": "tools/call",
            "params": {
                "name": tool_name,
                "arguments": arguments,
            },
        }

        proc = self._processes[server_name]
        proc.stdin.write((json.dumps(request) + "\n").encode())
        await proc.stdin.drain()

        response_line = await proc.stdout.readline()
        response = json.loads(response_line.decode())

        if "error" in response:
            return f"MCP Error: {response['error'].get('message', 'Unknown error')}"

        result = response.get("result", {})
        content = result.get("content", [])
        text_parts = [c.get("text", "") for c in content if c.get("type") == "text"]
        return "\n".join(text_parts) or json.dumps(result)

    async def disconnect(self, server_name: str):
        """Disconnect from an MCP server."""
        if server_name in self._processes:
            proc = self._processes[server_name]
            proc.terminate()
            await proc.wait()
            del self._processes[server_name]

    async def disconnect_all(self):
        """Disconnect from all MCP servers."""
        for name in list(self._processes.keys()):
            await self.disconnect(name)

    def get_langchain_tools(self, server_name: str) -> List[StructuredTool]:
        """Convert MCP tools to LangChain StructuredTool instances."""
        mcp_tools = self._tools.get(server_name, [])
        lc_tools = []

        for mcp_tool in mcp_tools:
            tool = self._mcp_to_langchain(mcp_tool, server_name)
            if tool:
                lc_tools.append(tool)

        return lc_tools

    def _mcp_to_langchain(self, mcp_tool: MCPTool, server_name: str) -> Optional[StructuredTool]:
        """Convert a single MCP tool to a LangChain tool."""
        manager = self

        async def _call_mcp(**kwargs) -> str:
            return await manager.call_tool(server_name, mcp_tool.name, kwargs)

        def _call_mcp_sync(**kwargs) -> str:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                import concurrent.futures
                with concurrent.futures.ThreadPoolExecutor() as pool:
                    return pool.submit(asyncio.run, manager.call_tool(server_name, mcp_tool.name, kwargs)).result()
            return asyncio.run(manager.call_tool(server_name, mcp_tool.name, kwargs))

        return StructuredTool.from_function(
            func=_call_mcp_sync,
            coroutine=_call_mcp,
            name=f"mcp_{server_name}_{mcp_tool.name}",
            description=mcp_tool.description,
        )

    async def _send_initialize(self, server_name: str):
        """Send the initialize handshake to an MCP server."""
        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": "initialize",
            "params": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "clientInfo": {"name": "langgraph-hitl", "version": "1.0.0"},
            },
        }
        proc = self._processes[server_name]
        proc.stdin.write((json.dumps(request) + "\n").encode())
        await proc.stdin.drain()
        await proc.stdout.readline()  # read response

        # Send initialized notification
        notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
        proc.stdin.write((json.dumps(notification) + "\n").encode())
        await proc.stdin.drain()

    async def _list_tools(self, server_name: str) -> List[MCPTool]:
        """Request the tool list from an MCP server."""
        self._request_id += 1
        request = {
            "jsonrpc": "2.0",
            "id": self._request_id,
            "method": "tools/list",
            "params": {},
        }
        proc = self._processes[server_name]
        proc.stdin.write((json.dumps(request) + "\n").encode())
        await proc.stdin.drain()

        response_line = await proc.stdout.readline()
        response = json.loads(response_line.decode())

        tools = []
        for t in response.get("result", {}).get("tools", []):
            tools.append(MCPTool(
                name=t["name"],
                description=t.get("description", ""),
                input_schema=t.get("inputSchema", {}),
                server_name=server_name,
            ))
        return tools


def load_mcp_config_from_project(workspace_path: str) -> List[MCPServerConfig]:
    """Load MCP server configurations from a project's .mcp.json file."""
    config_path = Path(workspace_path) / ".mcp.json"
    if not config_path.exists():
        return []

    try:
        data = json.loads(config_path.read_text())
        servers = []
        for server_data in data.get("servers", []):
            servers.append(MCPServerConfig(
                name=server_data["name"],
                command=server_data["command"],
                args=server_data.get("args", []),
                env=server_data.get("env", {}),
                workspace_path=workspace_path,
            ))
        return servers
    except Exception:
        return []


# Global MCP client manager
mcp_manager = MCPClientManager()
