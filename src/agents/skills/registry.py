"""Skill registry — maps agent roles to their available tools."""

from __future__ import annotations

from typing import Any, Dict, List

from langchain_core.tools import BaseTool

from src.agents.skills.file_tools import read_file, write_file, list_directory, search_in_files
from src.agents.skills.shell_tools import run_command, run_python
from src.agents.skills.web_tools import fetch_url, search_documentation


AGENT_SKILLS: Dict[str, List[BaseTool]] = {
    "ProductAgent": [
        read_file,
        list_directory,
        search_in_files,
        fetch_url,
        search_documentation,
    ],
    "CoderAgent": [
        read_file,
        write_file,
        list_directory,
        search_in_files,
        run_command,
        run_python,
        fetch_url,
    ],
    "ReviewerAgent": [
        read_file,
        list_directory,
        search_in_files,
        run_command,
    ],
    "TesterAgent": [
        read_file,
        write_file,
        list_directory,
        run_command,
        run_python,
    ],
}


def get_skills_for_agent(agent_role: str) -> List[BaseTool]:
    """Get the list of tools available to a specific agent role."""
    return AGENT_SKILLS.get(agent_role, [])


def get_skill_descriptions(agent_role: str) -> str:
    """Get a formatted description of available skills for an agent."""
    skills = get_skills_for_agent(agent_role)
    if not skills:
        return "(no tools available)"

    lines = ["Available tools:"]
    for tool in skills:
        lines.append(f"  - {tool.name}: {tool.description.split(chr(10))[0]}")
    return "\n".join(lines)
