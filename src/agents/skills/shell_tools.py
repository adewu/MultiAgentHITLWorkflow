"""Shell execution tools for agents — run commands in project workspace."""

from __future__ import annotations

import asyncio
import subprocess
from typing import Optional

from langchain_core.tools import tool


@tool
def run_command(command: str, working_directory: str = "", timeout_seconds: int = 30) -> str:
    """Execute a shell command and return its output.

    Args:
        command: The shell command to execute.
        working_directory: Directory to run the command in (optional).
        timeout_seconds: Maximum execution time in seconds (default: 30).
    """
    BLOCKED_COMMANDS = ["rm -rf /", "mkfs", "dd if=", "> /dev/"]
    for blocked in BLOCKED_COMMANDS:
        if blocked in command:
            return f"Error: Command blocked for safety: {command}"

    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            cwd=working_directory or None,
        )
        output = ""
        if result.stdout:
            output += result.stdout
        if result.stderr:
            output += f"\n[stderr]\n{result.stderr}"
        if result.returncode != 0:
            output += f"\n[exit code: {result.returncode}]"

        if len(output) > 10000:
            output = output[:10000] + f"\n... [truncated]"
        return output.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return f"Error: Command timed out after {timeout_seconds}s"
    except Exception as e:
        return f"Error executing command: {e}"


@tool
def run_python(code: str, working_directory: str = "") -> str:
    """Execute a Python code snippet and return the output.

    Args:
        code: Python code to execute.
        working_directory: Directory to run the code in (optional).
    """
    try:
        result = subprocess.run(
            ["python3", "-c", code],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=working_directory or None,
        )
        output = ""
        if result.stdout:
            output += result.stdout
        if result.stderr:
            output += f"\n[stderr]\n{result.stderr}"
        return output.strip() or "(no output)"
    except subprocess.TimeoutExpired:
        return "Error: Python execution timed out"
    except Exception as e:
        return f"Error: {e}"
