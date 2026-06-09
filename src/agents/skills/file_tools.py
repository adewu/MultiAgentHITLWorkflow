"""File system tools for agents — read, write, list project files."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from langchain_core.tools import tool


@tool
def read_file(file_path: str) -> str:
    """Read the contents of a file. Returns the file content or an error message.

    Args:
        file_path: Absolute or relative path to the file to read.
    """
    path = Path(file_path).expanduser()
    if not path.exists():
        return f"Error: File not found: {file_path}"
    if not path.is_file():
        return f"Error: Not a file: {file_path}"
    try:
        content = path.read_text(encoding="utf-8")
        if len(content) > 50000:
            return content[:50000] + f"\n\n... [truncated, total {len(content)} chars]"
        return content
    except Exception as e:
        return f"Error reading file: {e}"


@tool
def write_file(file_path: str, content: str) -> str:
    """Write content to a file. Creates parent directories if needed.

    Args:
        file_path: Absolute or relative path to write to.
        content: The content to write to the file.
    """
    path = Path(file_path).expanduser()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Successfully wrote {len(content)} chars to {file_path}"
    except Exception as e:
        return f"Error writing file: {e}"


@tool
def list_directory(directory_path: str, pattern: str = "*") -> str:
    """List files in a directory with optional glob pattern.

    Args:
        directory_path: Path to the directory to list.
        pattern: Glob pattern to filter files (default: '*' for all).
    """
    path = Path(directory_path).expanduser()
    if not path.exists():
        return f"Error: Directory not found: {directory_path}"
    if not path.is_dir():
        return f"Error: Not a directory: {directory_path}"

    try:
        entries = sorted(path.glob(pattern))
        result_lines = []
        for entry in entries[:100]:
            rel = entry.relative_to(path)
            indicator = "/" if entry.is_dir() else ""
            size = entry.stat().st_size if entry.is_file() else 0
            result_lines.append(f"{'  ' if entry.is_file() else ''}{rel}{indicator}  ({size} bytes)" if entry.is_file() else f"  {rel}/")
        if len(entries) > 100:
            result_lines.append(f"... and {len(entries) - 100} more entries")
        return "\n".join(result_lines) if result_lines else "(empty directory)"
    except Exception as e:
        return f"Error listing directory: {e}"


@tool
def search_in_files(directory_path: str, search_term: str, file_pattern: str = "*.py") -> str:
    """Search for a term in files within a directory.

    Args:
        directory_path: Directory to search in.
        search_term: Text to search for.
        file_pattern: Glob pattern for files to search (default: '*.py').
    """
    path = Path(directory_path).expanduser()
    if not path.exists():
        return f"Error: Directory not found: {directory_path}"

    results = []
    try:
        for file in sorted(path.rglob(file_pattern)):
            if not file.is_file():
                continue
            try:
                content = file.read_text(encoding="utf-8")
                for i, line in enumerate(content.split("\n"), 1):
                    if search_term.lower() in line.lower():
                        results.append(f"{file}:{i}: {line.strip()}")
            except (UnicodeDecodeError, PermissionError):
                continue

        if not results:
            return f"No matches found for '{search_term}' in {directory_path}"
        if len(results) > 50:
            return "\n".join(results[:50]) + f"\n... ({len(results)} total matches)"
        return "\n".join(results)
    except Exception as e:
        return f"Error searching: {e}"
