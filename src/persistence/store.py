"""SQLite-based persistence for projects, tasks, and agent memory.

Provides durable storage so that projects survive server restarts and
agents can access historical context within a project.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from src.config import settings


DB_PATH = Path(settings.checkpoint_db_path).parent / "workflow.sqlite"


def _ensure_db_dir():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)


@contextmanager
def _get_conn():
    _ensure_db_dir()
    conn = sqlite3.connect(str(DB_PATH), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Create tables if not exist."""
    with _get_conn() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                workspace_path TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                meta TEXT DEFAULT '{}'
            );

            CREATE TABLE IF NOT EXISTS tasks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                task_type TEXT DEFAULT 'code_generation',
                risk_level TEXT DEFAULT 'medium',
                status TEXT DEFAULT 'pending',
                phase TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                completed_at TEXT,
                result_output TEXT,
                result_confidence REAL DEFAULT 0,
                result_cost REAL DEFAULT 0,
                execution_history TEXT DEFAULT '[]',
                error TEXT,
                meta TEXT DEFAULT '{}',
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS agent_memory (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                agent_role TEXT NOT NULL,
                memory_type TEXT NOT NULL,
                content TEXT NOT NULL,
                task_id TEXT,
                created_at TEXT NOT NULL,
                relevance_score REAL DEFAULT 1.0,
                FOREIGN KEY (project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS task_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                message TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                FOREIGN KEY (task_id) REFERENCES tasks(id)
            );

            CREATE INDEX IF NOT EXISTS idx_tasks_project ON tasks(project_id);
            CREATE INDEX IF NOT EXISTS idx_memory_project_agent ON agent_memory(project_id, agent_role);
            CREATE INDEX IF NOT EXISTS idx_logs_task ON task_logs(task_id);
        """)


# =============================================================================
# Project CRUD
# =============================================================================


def create_project(name: str, description: str = "", workspace_path: str = "") -> Dict[str, Any]:
    project_id = f"proj-{uuid.uuid4().hex[:8]}"
    now = datetime.now().isoformat()
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO projects (id, name, description, workspace_path, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (project_id, name, description, workspace_path, now, now),
        )
    return {"id": project_id, "name": name, "description": description, "workspace_path": workspace_path, "created_at": now}


def list_projects() -> List[Dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY updated_at DESC").fetchall()
    results = []
    for r in rows:
        project = dict(r)
        task_count = _count_tasks(project["id"])
        active_count = _count_active_tasks(project["id"])
        project["task_count"] = task_count
        project["active_count"] = active_count
        results.append(project)
    return results


def get_project(project_id: str) -> Optional[Dict[str, Any]]:
    with _get_conn() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id=?", (project_id,)).fetchone()
    return dict(row) if row else None


def update_project(project_id: str, **kwargs) -> None:
    allowed = {"name", "description", "workspace_path", "meta"}
    updates = {k: v for k, v in kwargs.items() if k in allowed}
    if not updates:
        return
    updates["updated_at"] = datetime.now().isoformat()
    set_clause = ", ".join(f"{k}=?" for k in updates)
    with _get_conn() as conn:
        conn.execute(f"UPDATE projects SET {set_clause} WHERE id=?", (*updates.values(), project_id))


def _count_tasks(project_id: str) -> int:
    with _get_conn() as conn:
        row = conn.execute("SELECT COUNT(*) as c FROM tasks WHERE project_id=?", (project_id,)).fetchone()
    return row["c"]


def _count_active_tasks(project_id: str) -> int:
    with _get_conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) as c FROM tasks WHERE project_id=? AND status IN ('running','waiting_review')",
            (project_id,),
        ).fetchone()
    return row["c"]


# =============================================================================
# Task CRUD
# =============================================================================


def create_task(project_id: str, title: str, description: str, task_type: str = "code_generation", risk_level: str = "medium") -> Dict[str, Any]:
    task_id = f"task-{uuid.uuid4().hex[:8]}"
    now = datetime.now().isoformat()
    with _get_conn() as conn:
        conn.execute(
            """INSERT INTO tasks (id, project_id, title, description, task_type, risk_level, status, phase, created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (task_id, project_id, title, description, task_type, risk_level, "running", "product_analyze", now),
        )
        conn.execute("UPDATE projects SET updated_at=? WHERE id=?", (now, project_id))
    return {"id": task_id, "project_id": project_id, "title": title, "description": description, "task_type": task_type, "risk_level": risk_level, "status": "running", "created_at": now}


def get_task(task_id: str) -> Optional[Dict[str, Any]]:
    with _get_conn() as conn:
        row = conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
    if not row:
        return None
    task = dict(row)
    task["execution_history"] = json.loads(task.get("execution_history") or "[]")
    return task


def list_tasks(project_id: str) -> List[Dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute("SELECT * FROM tasks WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()
    return [_parse_task_row(r) for r in rows]


def update_task(task_id: str, **kwargs) -> None:
    allowed = {"status", "phase", "result_output", "result_confidence", "result_cost", "execution_history", "error", "completed_at", "meta"}
    updates = {}
    for k, v in kwargs.items():
        if k not in allowed:
            continue
        if k == "execution_history" and isinstance(v, list):
            updates[k] = json.dumps(v)
        else:
            updates[k] = v
    if not updates:
        return
    set_clause = ", ".join(f"{k}=?" for k in updates)
    with _get_conn() as conn:
        conn.execute(f"UPDATE tasks SET {set_clause} WHERE id=?", (*updates.values(), task_id))


def _parse_task_row(row) -> Dict[str, Any]:
    task = dict(row)
    task["execution_history"] = json.loads(task.get("execution_history") or "[]")
    return task


# =============================================================================
# Task Logs
# =============================================================================


def add_task_log(task_id: str, event_type: str, message: str) -> None:
    with _get_conn() as conn:
        conn.execute(
            "INSERT INTO task_logs (task_id, event_type, message, timestamp) VALUES (?,?,?,?)",
            (task_id, event_type, message, datetime.now().isoformat()),
        )


def get_task_logs(task_id: str) -> List[Dict[str, Any]]:
    with _get_conn() as conn:
        rows = conn.execute("SELECT * FROM task_logs WHERE task_id=? ORDER BY timestamp", (task_id,)).fetchall()
    return [dict(r) for r in rows]


# =============================================================================
# Agent Memory
# =============================================================================


def store_memory(project_id: str, agent_role: str, memory_type: str, content: str, task_id: str = "", relevance_score: float = 1.0) -> str:
    """Store a memory entry for an agent within a project.

    memory_type examples: 'decision', 'pattern', 'convention', 'code_structure',
                          'lesson_learned', 'user_preference', 'tech_stack'
    """
    mem_id = f"mem-{uuid.uuid4().hex[:8]}"
    with _get_conn() as conn:
        conn.execute(
            """INSERT INTO agent_memory (id, project_id, agent_role, memory_type, content, task_id, created_at, relevance_score)
               VALUES (?,?,?,?,?,?,?,?)""",
            (mem_id, project_id, agent_role, memory_type, content, task_id, datetime.now().isoformat(), relevance_score),
        )
    return mem_id


def get_memories(project_id: str, agent_role: str, limit: int = 20, memory_type: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieve memories for an agent in a project, ordered by relevance and recency."""
    with _get_conn() as conn:
        if memory_type:
            rows = conn.execute(
                "SELECT * FROM agent_memory WHERE project_id=? AND agent_role=? AND memory_type=? ORDER BY relevance_score DESC, created_at DESC LIMIT ?",
                (project_id, agent_role, memory_type, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM agent_memory WHERE project_id=? AND agent_role=? ORDER BY relevance_score DESC, created_at DESC LIMIT ?",
                (project_id, agent_role, limit),
            ).fetchall()
    return [dict(r) for r in rows]


def get_all_project_memories(project_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    """Get all memories across all agents for a project."""
    with _get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM agent_memory WHERE project_id=? ORDER BY created_at DESC LIMIT ?",
            (project_id, limit),
        ).fetchall()
    return [dict(r) for r in rows]


def get_project_task_history_summary(project_id: str, limit: int = 10) -> str:
    """Generate a concise summary of recent tasks for context injection."""
    tasks = list_tasks(project_id)[:limit]
    if not tasks:
        return ""

    lines = ["## 项目历史任务摘要\n"]
    for t in tasks:
        status_icon = {"completed": "✓", "error": "✗", "running": "→"}.get(t["status"], "?")
        line = f"- [{status_icon}] {t['title']} ({t['status']})"
        if t.get("result_output"):
            preview = t["result_output"][:200].replace("\n", " ")
            line += f"\n  产出预览: {preview}..."
        lines.append(line)
    return "\n".join(lines)


# Initialize on import
init_db()
