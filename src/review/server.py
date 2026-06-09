"""Full-featured Web application for Multi-Agent HITL workflow.

Features:
- Project-based workflow: one project = one workflow context
- Persistent task history (SQLite) — survives server restarts
- Agent memory per project (accumulated knowledge)
- Workflow graph visualization (Mermaid.js)
- Real-time execution progress (WebSocket)
- HITL review panels for all 3 checkpoints
"""

from __future__ import annotations

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, WebSocket, WebSocketDisconnect, BackgroundTasks
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from src.schemas import ReviewDecision, ReviewStatus, Task, TaskType, RiskLevel
from src.persistence import store

app = FastAPI(title="Multi-Agent HITL Workflow Console", version="2.0.0")

# --- In-memory runtime state (not persisted — transient execution state) ---
_pending_reviews: Dict[str, Dict[str, Any]] = {}
_review_decisions: Dict[str, ReviewDecision] = {}
_execution_logs: Dict[str, List[Dict]] = {}
_connected_clients: List[WebSocket] = []


# --- Pydantic Models ---

class ProjectCreate(BaseModel):
    name: str
    description: str = ""
    workspace_path: str = ""


class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    description: Optional[str] = None
    workspace_path: Optional[str] = None


class TaskSubmission(BaseModel):
    project_id: str
    title: str
    description: str
    task_type: str = "code_generation"
    risk_level: str = "medium"
    constraints: List[str] = []


class ReviewSubmission(BaseModel):
    task_id: str
    status: str  # approved / rejected / modified
    feedback: str = ""
    reviewer_id: str = "human"


# --- REST API: Projects ---

@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return _FULL_UI_HTML


@app.post("/api/projects")
async def create_project(body: ProjectCreate):
    project = store.create_project(body.name, body.description, body.workspace_path)
    await _broadcast({"type": "project_created", "project": project})
    return project


@app.get("/api/projects")
async def list_projects():
    projects = store.list_projects()
    return {"projects": projects}


@app.get("/api/projects/{project_id}")
async def get_project(project_id: str):
    project = store.get_project(project_id)
    if not project:
        return {"error": "Project not found"}
    tasks = store.list_tasks(project_id)
    return {"project": project, "tasks": tasks}


@app.patch("/api/projects/{project_id}")
async def update_project(project_id: str, body: ProjectUpdate):
    project = store.get_project(project_id)
    if not project:
        return {"error": "Project not found"}
    updates = body.model_dump(exclude_none=True)
    if updates:
        store.update_project(project_id, **updates)
    updated = store.get_project(project_id)
    await _broadcast({"type": "project_updated", "project": updated})
    return updated


# --- REST API: Tasks ---

@app.post("/api/tasks")
async def submit_task(submission: TaskSubmission, background_tasks: BackgroundTasks):
    project = store.get_project(submission.project_id)
    if not project:
        return {"error": "Project not found"}

    task_record = store.create_task(
        project_id=submission.project_id,
        title=submission.title,
        description=submission.description,
        task_type=submission.task_type,
        risk_level=submission.risk_level,
    )
    task_id = task_record["id"]

    task = Task(
        id=task_id,
        type=TaskType(submission.task_type),
        title=submission.title,
        description=submission.description,
        risk_level=RiskLevel(submission.risk_level),
        constraints=submission.constraints,
    )

    _execution_logs[task_id] = []

    await _broadcast({
        "type": "task_created",
        "task_id": task_id,
        "project_id": submission.project_id,
        "title": task.title,
    })

    background_tasks.add_task(_run_workflow, task, submission.project_id, project.get("workspace_path", ""))
    return {"task_id": task_id, "status": "started"}


@app.get("/api/tasks")
async def list_tasks(project_id: Optional[str] = None):
    if project_id:
        tasks = store.list_tasks(project_id)
    else:
        tasks = []
    return {"tasks": tasks, "count": len(tasks)}


@app.get("/api/tasks/{task_id}")
async def get_task(task_id: str):
    task = store.get_task(task_id)
    if not task:
        return {"error": "Task not found"}
    logs = store.get_task_logs(task_id)
    normalized_logs = [
        {**log, "time": log.get("timestamp"), "type": log.get("event_type")}
        for log in logs
    ]
    runtime_logs = _execution_logs.get(task_id, [])
    all_logs = normalized_logs + runtime_logs
    return {
        "task": task,
        "logs": all_logs,
        "pending_review": _pending_reviews.get(task_id),
    }


# --- REST API: Reviews ---

@app.get("/api/reviews/pending")
async def list_pending():
    return {"reviews": list(_pending_reviews.values()), "count": len(_pending_reviews)}


@app.post("/api/reviews/decide")
async def submit_review(submission: ReviewSubmission):
    task_id = submission.task_id
    if task_id not in _pending_reviews:
        return {"error": "No pending review for this task"}

    decision = ReviewDecision(
        status=ReviewStatus(submission.status),
        reviewer_id=submission.reviewer_id,
        reason=submission.feedback,
    )
    _review_decisions[task_id] = decision
    del _pending_reviews[task_id]

    await _broadcast({
        "type": "review_decided",
        "task_id": task_id,
        "status": submission.status,
        "feedback": submission.feedback,
    })
    return {"status": "ok", "decision": decision.model_dump(mode="json")}


@app.get("/api/workflow/mermaid")
async def get_mermaid():
    """Return a clean Mermaid graph definition for the workflow."""
    mermaid_src = """graph TD
    START((开始)) --> PA[产品 Agent<br/>需求分析 & 任务分配]
    PA --> RA{{"⏸ HITL 1<br/>任务指派审核"}}
    RA -->|通过| PG[开发 Agent<br/>生成开发计划]
    RA -->|修改/拒绝| PR1[产品 Agent 重试]
    PR1 --> PA
    RA -->|超限| ESC[升级处理]
    PG --> RP{{"⏸ HITL 2<br/>开发计划审核"}}
    RP -->|通过| CE[开发 Agent<br/>按计划编码]
    RP -->|修改/拒绝| PR2[计划重试]
    PR2 --> PG
    RP -->|超限| ESC
    CE --> QG[/质量门禁检查/]
    QG -->|通过 & 高置信| DEL([✓ 交付])
    QG -->|失败 / 低置信 / 高风险| RO{{"⏸ HITL 3<br/>最终产出审核"}}
    RO -->|通过| DEL
    RO -->|修改/拒绝| CR[代码重试]
    CR --> CE
    RO -->|超限| ESC
    ESC --> END_((结束))
    DEL --> END_

    classDef hitl fill:#d29922,stroke:#333,color:#000,stroke-width:2px
    classDef agent fill:#1f6feb,stroke:#333,color:#fff
    classDef gate fill:#238636,stroke:#333,color:#fff
    classDef terminal fill:#8b949e,stroke:#333,color:#fff
    classDef retry fill:#6e40c9,stroke:#333,color:#fff

    class RA,RP,RO hitl
    class PA,PG,CE agent
    class QG gate
    class DEL,ESC,END_,START terminal
    class PR1,PR2,CR retry"""
    return {"mermaid": mermaid_src}


# --- WebSocket ---

@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    _connected_clients.append(ws)
    try:
        await ws.send_json({
            "type": "init",
            "projects": store.list_projects(),
            "tasks": [],
            "pending_reviews": list(_pending_reviews.values()),
        })
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        _connected_clients.remove(ws)


async def _broadcast(message: dict):
    disconnected = []
    for client in _connected_clients:
        try:
            await client.send_json(message)
        except Exception:
            disconnected.append(client)
    for c in disconnected:
        _connected_clients.remove(c)


# --- Workflow Execution Engine ---

async def _run_workflow(task: Task, project_id: str = "", workspace_path: str = ""):
    """Execute the full workflow, pausing at HITL checkpoints."""
    task_id = task.id

    try:
        from src.workflow.graph import build_workflow
        from langgraph.checkpoint.memory import MemorySaver

        checkpointer = MemorySaver()
        workflow = build_workflow(checkpointer)
        thread_id = f"thread-{task_id}"
        config = {"configurable": {"thread_id": thread_id}}

        initial_state = {
            "task": task.model_dump(mode="json"),
            "project_id": project_id,
            "workspace_path": workspace_path,
            "retry_count": 0,
            "execution_history": [],
            "total_cost_usd": 0.0,
        }

        await _log(task_id, "workflow_start", "工作流启动")

        result = await workflow.ainvoke(initial_state, config)
        snapshot = workflow.get_state(config)

        while snapshot.next:
            checkpoint_name = list(snapshot.next)[0]
            await _handle_checkpoint(task_id, checkpoint_name, result, workflow, config)

            decision = await _wait_for_decision(task_id)

            workflow.update_state(config, {
                "review_status": decision.status.value,
                "review_feedback": decision.reason,
            })

            await _log(task_id, "workflow_resume", f"审核完成: {decision.status.value}，工作流继续")
            store.update_task(task_id, status="running", phase=checkpoint_name + "_done")

            result = await workflow.ainvoke(None, config)
            snapshot = workflow.get_state(config)

        final_phase = result.get("phase", "completed")
        final_status = "completed" if final_phase == "completed" else "escalated"
        store.update_task(
            task_id,
            status=final_status,
            phase=final_phase,
            result_output=result.get("agent_output", ""),
            result_confidence=result.get("confidence", 0),
            result_cost=result.get("total_cost_usd", 0),
            execution_history=result.get("execution_history", []),
            completed_at=datetime.now().isoformat(),
        )

        await _log(task_id, "workflow_complete", f"工作流完成: {final_status}")
        await _broadcast({"type": "task_completed", "task_id": task_id, "status": final_status})

    except Exception as e:
        error_msg = f"{type(e).__name__}: {str(e)}"
        store.update_task(task_id, status="error", phase="failed", error=error_msg)
        await _log(task_id, "error", error_msg)
        await _broadcast({"type": "task_error", "task_id": task_id, "error": error_msg})


async def _handle_checkpoint(task_id: str, checkpoint: str, state: dict, workflow, config):
    labels = {
        "review_assignment": "任务指派审核：产品 Agent → 开发 Agent",
        "review_plan": "开发计划审核：确认后开始编码",
        "review_output": "最终产出审核：代码实现质量检查",
    }

    task_record = store.get_task(task_id)
    review_data = {
        "task_id": task_id,
        "task_title": task_record["title"] if task_record else "",
        "project_id": task_record["project_id"] if task_record else "",
        "checkpoint": checkpoint,
        "checkpoint_label": labels.get(checkpoint, checkpoint),
        "agent_output": state.get("agent_output", ""),
        "confidence": state.get("confidence", 0),
        "quality_report": state.get("quality_report"),
        "submitted_at": datetime.now().isoformat(),
    }

    _pending_reviews[task_id] = review_data
    store.update_task(task_id, status="waiting_review", phase=checkpoint)

    await _log(task_id, "hitl_pause", f"等待人工审核: {labels.get(checkpoint, checkpoint)}")
    await _broadcast({"type": "review_needed", "review": review_data})


async def _wait_for_decision(task_id: str) -> ReviewDecision:
    while task_id not in _review_decisions:
        await asyncio.sleep(0.5)
    decision = _review_decisions.pop(task_id)
    return decision


async def _log(task_id: str, event_type: str, message: str):
    timestamp = datetime.now().isoformat()
    entry = {"type": event_type, "message": message, "time": timestamp, "timestamp": timestamp}
    _execution_logs.setdefault(task_id, []).append(entry)
    store.add_task_log(task_id, event_type, message)
    await _broadcast({"type": "log", "task_id": task_id, "log": entry})


# --- External API helpers ---

def submit_review_request(review_data: Dict[str, Any]):
    task_id = review_data.get("task_id", "unknown")
    _pending_reviews[task_id] = review_data


def get_review_decision(task_id: str) -> Optional[ReviewDecision]:
    return _review_decisions.get(task_id)


def clear_decision(task_id: str):
    _review_decisions.pop(task_id, None)


# --- Full Web UI (Project-centric) ---

_FULL_UI_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Multi-Agent HITL Workflow Console</title>
    <script src="https://cdn.jsdelivr.net/npm/mermaid@11/dist/mermaid.min.js"></script>
    <style>
        :root {
            --bg: #0d1117; --surface: #161b22; --border: #30363d;
            --text: #e6edf3; --text-dim: #8b949e; --accent: #58a6ff;
            --green: #3fb950; --yellow: #d29922; --red: #f85149; --purple: #bc8cff;
        }
        * { margin:0; padding:0; box-sizing:border-box; }
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
               background: var(--bg); color: var(--text); min-height: 100vh; }
        .app { display: grid; grid-template-columns: 280px 1fr; grid-template-rows: 56px 1fr; height: 100vh; }
        .header { grid-column: 1/-1; background: var(--surface); border-bottom: 1px solid var(--border);
                   display: flex; align-items: center; padding: 0 20px; gap: 16px; }
        .header h1 { font-size: 16px; font-weight: 600; }
        .header .status { margin-left: auto; font-size: 13px; color: var(--text-dim); }
        .sidebar { background: var(--surface); border-right: 1px solid var(--border); overflow-y: auto; padding: 12px; }
        .main { overflow-y: auto; padding: 24px; }

        .card { background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 16px; margin-bottom: 12px; }
        .card h3 { font-size: 14px; margin-bottom: 8px; }
        .card .meta { font-size: 12px; color: var(--text-dim); }

        /* Sidebar projects */
        .sidebar-section { margin-bottom: 16px; }
        .sidebar-section-title { font-size: 11px; text-transform: uppercase; color: var(--text-dim); font-weight: 600; margin-bottom: 8px; letter-spacing: 0.5px; }
        .project-item { padding: 10px 12px; border-radius: 6px; cursor: pointer; margin-bottom: 4px; transition: .1s; }
        .project-item:hover { background: rgba(88,166,255,0.1); }
        .project-item.active { background: rgba(88,166,255,0.15); border-left: 3px solid var(--accent); }
        .project-item .name { font-size: 13px; font-weight: 500; }
        .project-item .info { font-size: 11px; color: var(--text-dim); margin-top: 2px; }
        .task-item { padding: 8px 12px; border-radius: 4px; cursor: pointer; margin-bottom: 2px; font-size: 12px; transition: .1s; }
        .task-item:hover { background: rgba(88,166,255,0.08); }
        .task-item.active { background: rgba(88,166,255,0.12); }

        .status-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 6px; }
        .dot-running { background: var(--accent); animation: pulse 1.5s infinite; }
        .dot-waiting_review { background: var(--yellow); animation: pulse 1.5s infinite; }
        .dot-completed { background: var(--green); }
        .dot-error { background: var(--red); }
        @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }

        /* Forms */
        .form-group { margin-bottom: 14px; }
        .form-group label { display: block; font-size: 12px; color: var(--text-dim); margin-bottom: 4px; font-weight: 500; }
        input, textarea, select { width: 100%; padding: 8px 12px; background: var(--bg); color: var(--text);
                                   border: 1px solid var(--border); border-radius: 6px; font-size: 13px; }
        textarea { min-height: 80px; resize: vertical; font-family: inherit; }

        .btn { padding: 8px 16px; border: none; border-radius: 6px; font-weight: 600; font-size: 13px; cursor: pointer; transition: .15s; }
        .btn-primary { background: var(--accent); color: #fff; }
        .btn-primary:hover { background: #79c0ff; }
        .btn-success { background: var(--green); color: #fff; }
        .btn-warning { background: var(--yellow); color: #000; }
        .btn-danger { background: var(--red); color: #fff; }
        .btn-sm { padding: 5px 10px; font-size: 12px; }
        .btn-group { display: flex; gap: 8px; margin-top: 12px; }

        /* Review panel */
        .review-panel { border: 2px solid var(--yellow); border-radius: 8px; padding: 20px; background: rgba(210,153,34,0.05); }
        .review-panel h2 { color: var(--yellow); font-size: 16px; margin-bottom: 12px; }
        .output-preview { background: var(--bg); border: 1px solid var(--border); border-radius: 6px;
                          padding: 12px; font-family: 'SF Mono', monospace; font-size: 12px;
                          white-space: pre-wrap; max-height: 400px; overflow-y: auto; margin: 12px 0; }
        .confidence-bar { height: 6px; border-radius: 3px; background: var(--border); margin: 8px 0; }
        .confidence-fill { height: 100%; border-radius: 3px; transition: width .3s; }

        /* Mermaid */
        .mermaid-container { background: #fff; border-radius: 8px; padding: 20px; }

        /* Task history */
        .history-item { display: flex; align-items: center; gap: 10px; padding: 10px 12px; border-bottom: 1px solid var(--border); }
        .history-item:last-child { border-bottom: none; }
        .history-item .title { font-size: 13px; font-weight: 500; flex: 1; }
        .history-item .time { font-size: 11px; color: var(--text-dim); }
        .history-item .badge { padding: 2px 8px; border-radius: 10px; font-size: 11px; font-weight: 600; }
        .badge-completed { background: rgba(63,185,80,0.2); color: var(--green); }
        .badge-running { background: rgba(88,166,255,0.2); color: var(--accent); }
        .badge-waiting_review { background: rgba(210,153,34,0.2); color: var(--yellow); }
        .badge-error { background: rgba(248,81,73,0.2); color: var(--red); }

        /* Log */
        .log-entry { padding: 5px 0; font-size: 12px; display: flex; gap: 8px; border-bottom: 1px solid rgba(48,54,61,0.5); }
        .log-entry .time { color: var(--text-dim); min-width: 70px; }
        .log-entry .type { color: var(--purple); min-width: 90px; font-weight: 500; }

        /* Phases */
        .phase-steps { display: flex; gap: 3px; margin: 14px 0; }
        .phase-step { flex: 1; padding: 6px 4px; text-align: center; border-radius: 4px; font-size: 10px; font-weight: 500; background: var(--surface); border: 1px solid var(--border); }
        .phase-step.active { border-color: var(--accent); color: var(--accent); }
        .phase-step.done { border-color: var(--green); color: var(--green); background: rgba(63,185,80,0.08); }
        .phase-step.waiting { border-color: var(--yellow); color: var(--yellow); animation: pulse 1.5s infinite; }

        .hidden { display: none !important; }
        .section-title { font-size: 18px; font-weight: 600; margin-bottom: 16px; }
        .empty-state { text-align: center; color: var(--text-dim); padding: 40px 20px; font-size: 13px; }

        .modal-overlay { position:fixed; inset:0; background:rgba(0,0,0,0.6); display:flex; align-items:center; justify-content:center; z-index:100; }
        .modal { background:var(--surface); border:1px solid var(--border); border-radius:12px; padding:24px; width:90%; max-width:420px; }
        .modal h2 { font-size:16px; margin-bottom:16px; }
    </style>
</head>
<body>
<div class="app">
    <header class="header">
        <h1>Multi-Agent HITL Workflow</h1>
        <span class="status" id="ws-status">● Connecting...</span>
    </header>

    <aside class="sidebar">
        <button class="btn btn-primary" style="width:100%;margin-bottom:12px" onclick="showCreateProject()">+ 新建项目</button>
        <div class="sidebar-section">
            <div class="sidebar-section-title">项目列表</div>
            <div id="project-list"></div>
        </div>
    </aside>

    <main class="main" id="main-content">
        <div class="empty-state" id="empty-state">
            <div style="font-size:40px;margin-bottom:12px">📋</div>
            <div>创建一个项目开始使用工作流</div>
            <div style="margin-top:4px;font-size:12px">每个项目对应一个独立的工作流上下文</div>
        </div>
    </main>
</div>

<!-- Create Project Modal -->
<div class="modal-overlay hidden" id="modal-create-project">
    <div class="modal">
        <h2>新建项目</h2>
        <div class="form-group"><label>项目名称</label><input id="proj-name" placeholder="例如：健身计时器"></div>
        <div class="form-group"><label>项目描述</label><textarea id="proj-desc" placeholder="描述项目目标..."></textarea></div>
        <div class="form-group">
            <label>Workspace Path <span style="color:var(--text-dim);font-weight:400">(可选，Agent 读写文件的目录)</span></label>
            <input id="proj-workspace" placeholder="例如：/Users/you/projects/gym-timer">
            <div style="font-size:11px;color:var(--text-dim);margin-top:4px">填写后 Agent 可使用 read_file / write_file 等工具直接操作该目录</div>
        </div>
        <div class="btn-group">
            <button class="btn btn-primary" onclick="createProject()">创建</button>
            <button class="btn" style="background:var(--border);color:var(--text)" onclick="hideModal('modal-create-project')">取消</button>
        </div>
    </div>
</div>

<script>
// --- State ---
let projects = {};
let tasks = {};
let pendingReviews = {};
let currentProjectId = null;
let currentTaskId = null;
let ws;

// --- WebSocket ---
function connectWS() {
    ws = new WebSocket(`ws://${location.host}/ws`);
    ws.onopen = () => { document.getElementById('ws-status').innerHTML = '<span style="color:var(--green)">● 已连接</span>'; };
    ws.onclose = () => { document.getElementById('ws-status').innerHTML = '<span style="color:var(--red)">● 断开</span>'; setTimeout(connectWS, 2000); };
    ws.onmessage = (e) => handleMessage(JSON.parse(e.data));
}

function handleMessage(msg) {
    switch(msg.type) {
        case 'init':
            msg.projects.forEach(p => { projects[p.id] = p; });
            msg.tasks.forEach(t => { tasks[t.task.id] = t; });
            msg.pending_reviews.forEach(r => { pendingReviews[r.task_id] = r; });
            renderSidebar();
            break;
        case 'project_created':
        case 'project_updated':
            projects[msg.project.id] = msg.project;
            renderSidebar();
            if (currentProjectId === msg.project.id) renderProjectView(msg.project.id);
            break;
        case 'task_created':
            fetchProjectTasks(msg.project_id);
            break;
        case 'log':
            if (!tasks[msg.task_id]) tasks[msg.task_id] = {task:{id:msg.task_id}};
            if (!tasks[msg.task_id]._logs) tasks[msg.task_id]._logs = [];
            tasks[msg.task_id]._logs.push(msg.log);
            if (currentTaskId === msg.task_id) renderTaskDetail(msg.task_id);
            break;
        case 'review_needed':
            pendingReviews[msg.review.task_id] = msg.review;
            if (tasks[msg.review.task_id]) { tasks[msg.review.task_id].status = 'waiting_review'; tasks[msg.review.task_id].phase = msg.review.checkpoint; }
            renderSidebar();
            if (currentTaskId === msg.review.task_id) renderTaskDetail(msg.review.task_id);
            else if (currentProjectId === msg.review.project_id) renderProjectView(currentProjectId);
            break;
        case 'review_decided':
            delete pendingReviews[msg.task_id];
            if (tasks[msg.task_id]) tasks[msg.task_id].status = 'running';
            renderSidebar();
            if (currentTaskId === msg.task_id) renderTaskDetail(msg.task_id);
            break;
        case 'task_completed':
        case 'task_error':
            fetchProjectTasks(currentProjectId);
            renderSidebar();
            break;
    }
}

// --- API ---
async function createProject() {
    const name = document.getElementById('proj-name').value.trim();
    const desc = document.getElementById('proj-desc').value.trim();
    const workspace = document.getElementById('proj-workspace').value.trim();
    if (!name) { alert('请填写项目名称'); return; }
    const res = await fetch('/api/projects', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({name, description:desc, workspace_path:workspace})});
    const proj = await res.json();
    projects[proj.id] = proj;
    hideModal('modal-create-project');
    document.getElementById('proj-name').value = '';
    document.getElementById('proj-desc').value = '';
    document.getElementById('proj-workspace').value = '';
    selectProject(proj.id);
    renderSidebar();
}

async function updateWorkspace(projectId) {
    const workspace = document.getElementById('proj-workspace-edit')?.value.trim() || '';
    const res = await fetch(`/api/projects/${projectId}`, {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({workspace_path:workspace})});
    const proj = await res.json();
    if (proj.error) { alert(proj.error); return; }
    projects[projectId] = proj;
    renderProjectView(projectId);
}

async function submitTask() {
    const body = {
        project_id: currentProjectId,
        title: document.getElementById('f-title').value,
        description: document.getElementById('f-desc').value,
        task_type: document.getElementById('f-type').value,
        risk_level: document.getElementById('f-risk').value,
    };
    if (!body.title || !body.description) { alert('请填写标题和描述'); return; }
    await fetch('/api/tasks', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
    document.getElementById('f-title').value = '';
    document.getElementById('f-desc').value = '';
    setTimeout(() => fetchProjectTasks(currentProjectId), 500);
}

async function submitReview(taskId, status) {
    const feedback = document.getElementById(`review-feedback-${taskId}`)?.value || '';
    await fetch('/api/reviews/decide', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({task_id:taskId, status, feedback})});
}

async function fetchProjectTasks(projectId) {
    if (!projectId) return;
    const res = await fetch(`/api/projects/${projectId}`);
    const data = await res.json();
    if (data.project) {
        projects[projectId] = {...data.project, _tasks: data.tasks};
        data.tasks.forEach(t => { tasks[t.id] = t; });
        if (currentProjectId === projectId) renderProjectView(projectId);
    }
    renderSidebar();
}

async function fetchTaskDetail(taskId) {
    const res = await fetch(`/api/tasks/${taskId}`);
    const data = await res.json();
    if (data.task) { tasks[taskId] = data.task; tasks[taskId]._logs = data.logs; if (data.pending_review) pendingReviews[taskId] = data.pending_review; }
    if (currentTaskId === taskId) renderTaskDetail(taskId);
}

// --- Rendering ---
function renderSidebar() {
    const list = document.getElementById('project-list');
    const entries = Object.values(projects).sort((a,b) => (b.created_at||'').localeCompare(a.created_at||''));
    if (entries.length === 0) { list.innerHTML = '<div style="color:var(--text-dim);font-size:12px;padding:12px">暂无项目</div>'; return; }
    list.innerHTML = entries.map(p => {
        const count = p.task_count ?? (p._tasks?.length) ?? (p.task_ids?.length) ?? 0;
        const active = p.active_count ?? 0;
        const isActive = currentProjectId === p.id;
        return `<div class="project-item ${isActive?'active':''}" onclick="selectProject('${p.id}')">
            <div class="name">${escapeHtml(p.name)}</div>
            <div class="info">${count} 任务${active > 0 ? ' · <span style=\"color:var(--yellow)\">'+active+' 进行中</span>' : ''}</div>
        </div>`;
    }).join('');
}

function selectProject(projectId) {
    currentProjectId = projectId;
    currentTaskId = null;
    fetchProjectTasks(projectId);
    renderSidebar();
    document.getElementById('empty-state')?.remove();
}

function renderProjectView(projectId) {
    const main = document.getElementById('main-content');
    const p = projects[projectId];
    if (!p) return;
    const taskList = (p._tasks || Object.values(tasks).filter(t => t.project_id === projectId))
        .sort((a,b) => (b.created_at||'').localeCompare(a.created_at||''));

    const ws = p.workspace_path || '';
    const wsStatus = ws
        ? `<span style="color:var(--green)">● 已配置</span> <code style="font-size:11px;background:var(--bg);padding:2px 6px;border-radius:4px">${escapeHtml(ws)}</code>`
        : `<span style="color:var(--yellow)">● 未配置</span> <span style="font-size:11px">Agent 将无法读写项目文件</span>`;

    let html = `<div style="display:flex;align-items:center;gap:12px;margin-bottom:12px">
        <div class="section-title" style="margin:0">${escapeHtml(p.name)}</div>
        <span style="font-size:12px;color:var(--text-dim)">${escapeHtml(p.description||'')}</span>
    </div>`;

    html += `<div class="card" style="margin-bottom:16px">
        <h3>工作目录 (Workspace Path)</h3>
        <div style="font-size:12px;margin:8px 0">${wsStatus}</div>
        <div style="display:flex;gap:8px;margin-top:8px">
            <input id="proj-workspace-edit" value="${escapeHtml(ws)}" placeholder="/path/to/your/project" style="flex:1">
            <button class="btn btn-sm btn-primary" onclick="updateWorkspace('${projectId}')">保存</button>
        </div>
    </div>`;

    // New task form
    html += `<div class="card">
        <h3>提交新任务</h3>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:10px">
            <div class="form-group"><label>任务标题</label><input id="f-title" placeholder="例如：实现计时器组件"></div>
            <div style="display:flex;gap:8px">
                <div class="form-group" style="flex:1"><label>类型</label><select id="f-type">
                    <option value="code_generation">代码生成</option><option value="bug_fix">Bug修复</option><option value="testing">测试</option></select></div>
                <div class="form-group" style="flex:1"><label>风险</label><select id="f-risk">
                    <option value="low">低</option><option value="medium" selected>中</option><option value="high">高</option><option value="critical">关键</option></select></div>
            </div>
        </div>
        <div class="form-group"><label>任务描述</label><textarea id="f-desc" placeholder="详细描述需求..."></textarea></div>
        <button class="btn btn-primary" onclick="submitTask()">提交任务</button>
    </div>`;

    // Task history
    html += `<div class="card"><h3>任务历史 (${taskList.length})</h3>`;
    if (taskList.length === 0) {
        html += '<div style="color:var(--text-dim);font-size:12px;padding:12px 0">暂无任务，提交第一个任务开始</div>';
    } else {
        html += '<div style="margin-top:10px">';
        for (const t of taskList) {
            const tid = t.id || t.task?.id || '';
            const title = t.title || t.task?.title || 'Untitled';
            const status = t.status || 'unknown';
            const time = t.created_at ? new Date(t.created_at).toLocaleString('zh-CN',{hour:'2-digit',minute:'2-digit',month:'short',day:'numeric'}) : '';
            const cost = t.result_cost ? `$${t.result_cost.toFixed(4)}` : (t.result?.total_cost ? `$${t.result.total_cost.toFixed(4)}` : '');
            html += `<div class="history-item" style="cursor:pointer" onclick="viewTask('${tid}')">
                <span class="status-dot dot-${status}"></span>
                <span class="title">${escapeHtml(title)}</span>
                ${cost ? '<span style="font-size:11px;color:var(--text-dim)">'+cost+'</span>' : ''}
                <span class="badge badge-${status}">${statusLabel(status)}</span>
                <span class="time">${time}</span>
            </div>`;
        }
        html += '</div>';
    }
    html += '</div>';

    // Workflow graph (collapsed)
    html += `<details class="card"><summary style="cursor:pointer;font-size:14px;font-weight:500">工作流全景图</summary>
        <div class="mermaid-container" style="margin-top:12px"><div class="mermaid" id="mermaid-graph"></div></div></details>`;

    main.innerHTML = html;

    // Render mermaid if details is opened
    document.querySelector('details')?.addEventListener('toggle', (e) => {
        if (e.target.open) loadMermaid();
    });
}

function viewTask(taskId) {
    currentTaskId = taskId;
    fetchTaskDetail(taskId);
}

function renderTaskDetail(taskId) {
    const main = document.getElementById('main-content');
    const t = tasks[taskId];
    if (!t) { main.innerHTML = '<div class="card">Task not found</div>'; return; }
    const task = t.task || t;
    const logs = t._logs || [];
    const review = pendingReviews[taskId];
    const phases = ['product_analyze','review_assignment','plan_generation','review_plan','code_execution','quality_gate','review_output','deliver'];

    let html = `<div style="display:flex;align-items:center;gap:12px;margin-bottom:16px">
        <button class="btn btn-sm" style="background:var(--border);color:var(--text)" onclick="renderProjectView('${t.project_id || currentProjectId}');currentTaskId=null">← 返回</button>
        <div class="section-title" style="margin:0">${escapeHtml(task.title || taskId)}</div>
    </div>`;

    // Phase progress
    html += '<div class="phase-steps">';
    for (const p of phases) {
        let cls = '';
        if (t.phase === p && t.status === 'waiting_review') cls = 'waiting';
        else if (t.phase === p) cls = 'active';
        else if (phases.indexOf(p) < phases.indexOf(t.phase||'')) cls = 'done';
        html += `<div class="phase-step ${cls}">${p.replace(/_/g,' ')}</div>`;
    }
    html += '</div>';

    // Review panel
    if (review && t.status === 'waiting_review') {
        const conf = review.confidence || 0;
        const confColor = conf >= 0.8 ? 'var(--green)' : conf >= 0.6 ? 'var(--yellow)' : 'var(--red)';
        html += `<div class="review-panel">
            <h2>⏸ 等待人工审核</h2>
            <div style="font-size:14px;margin-bottom:8px">📍 ${escapeHtml(review.checkpoint_label || review.checkpoint)}</div>
            <div style="font-size:13px;color:var(--text-dim)">置信度: <strong style="color:${confColor}">${(conf*100).toFixed(0)}%</strong></div>
            <div class="confidence-bar"><div class="confidence-fill" style="width:${conf*100}%;background:${confColor}"></div></div>
            <div class="output-preview">${escapeHtml(review.agent_output || '(no output)')}</div>
            <div class="form-group"><label>审核反馈</label><textarea id="review-feedback-${taskId}" placeholder="输入修改建议..."></textarea></div>
            <div class="btn-group">
                <button class="btn btn-success" onclick="submitReview('${taskId}','approved')">✓ 通过</button>
                <button class="btn btn-warning" onclick="submitReview('${taskId}','modified')">✎ 修改</button>
                <button class="btn btn-danger" onclick="submitReview('${taskId}','rejected')">✗ 拒绝</button>
            </div>
        </div>`;
    }

    // Result
    const hasResult = t.result || t.result_output;
    if (hasResult) {
        const output = t.result?.output || t.result_output || '';
        const confidence = t.result?.confidence || t.result_confidence || 0;
        const cost = t.result?.total_cost || t.result_cost || 0;
        html += `<div class="card"><h3>执行结果</h3>
            <div class="meta" style="margin-top:6px">成本: $${cost.toFixed(4)} | 置信度: ${(confidence*100).toFixed(0)}%</div>
            <div class="output-preview" style="margin-top:8px">${escapeHtml(output)}</div></div>`;
    }

    // Logs
    if (logs.length > 0) {
        html += `<div class="card"><h3>执行日志</h3><div style="margin-top:8px">`;
        for (const log of logs.slice(-20)) {
            const timestamp = log.time || log.timestamp || '';
            const time = timestamp ? new Date(timestamp).toLocaleTimeString() : '';
            const type = log.type || log.event_type || '';
            html += `<div class="log-entry"><span class="time">${time}</span><span class="type">${escapeHtml(type)}</span><span>${escapeHtml(log.message)}</span></div>`;
        }
        html += '</div></div>';
    }

    main.innerHTML = html;
}

function loadMermaid() {
    fetch('/api/workflow/mermaid').then(r=>r.json()).then(async data => {
        const el = document.getElementById('mermaid-graph');
        if (!el) return;
        try {
            mermaid.initialize({startOnLoad:false, theme:'neutral', securityLevel:'loose', flowchart:{curve:'basis',htmlLabels:true}});
            const {svg} = await mermaid.render('wf-svg-'+Date.now(), data.mermaid);
            el.innerHTML = svg;
        } catch(e) { el.innerHTML = '<pre style="font-size:11px;color:#333">'+data.mermaid+'</pre>'; }
    });
}

// --- Helpers ---
function showCreateProject() { document.getElementById('modal-create-project').classList.remove('hidden'); }
function hideModal(id) { document.getElementById(id).classList.add('hidden'); }
function statusLabel(s) { return {running:'执行中',waiting_review:'待审核',completed:'已完成',error:'错误',escalated:'已升级'}[s]||s; }
function escapeHtml(s) { return s ? s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;') : ''; }

// --- Init ---
connectWS();
fetch('/api/projects').then(r=>r.json()).then(data => { data.projects.forEach(p => { projects[p.id] = p; }); renderSidebar(); });
</script>
</body>
</html>"""
