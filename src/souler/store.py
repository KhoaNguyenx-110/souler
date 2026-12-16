"""Lưu lịch sử task trong SQLite (thư mục dữ liệu trên ổ D)."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass, fields
from pathlib import Path

# Trạng thái task
QUEUED = "queued"              # chờ tới lượt
RUNNING = "running"            # đang chạy
WAIT_CONTINUE = "wait_continue"  # hết 30 phút hoặc chưa xong, chờ chủ bảo tiếp tục
DONE = "done"                  # Claude báo xong
FINISHED = "finished"          # chủ bảo kết thúc khi chưa xong
FAILED = "failed"
CANCELLED = "cancelled"

STATUS_VI = {
    QUEUED: "đang chờ", RUNNING: "đang chạy", WAIT_CONTINUE: "chờ bạn bảo tiếp tục",
    DONE: "xong", FINISHED: "đã kết thúc (chưa xong hẳn)", FAILED: "thất bại", CANCELLED: "đã huỷ",
}


@dataclass
class Task:
    id: int
    project: str
    prompt: str
    status: str
    session_id: str
    branch: str = ""
    base_branch: str = ""
    base_sha: str = ""
    runs: int = 0
    seconds: float = 0.0
    tokens: int = 0
    cost_usd: float = 0.0
    created_at: float = 0.0
    updated_at: float = 0.0
    last_report: str = ""


_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project TEXT NOT NULL,
    prompt TEXT NOT NULL,
    status TEXT NOT NULL,
    session_id TEXT NOT NULL,
    branch TEXT DEFAULT '',
    base_branch TEXT DEFAULT '',
    base_sha TEXT DEFAULT '',
    runs INTEGER DEFAULT 0,
    seconds REAL DEFAULT 0,
    tokens INTEGER DEFAULT 0,
    cost_usd REAL DEFAULT 0,
    created_at REAL,
    updated_at REAL,
    last_report TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
"""


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)
        self.db.commit()

    def _row(self, r: sqlite3.Row | None) -> Task | None:
        if r is None:
            return None
        names = {f.name for f in fields(Task)}
        return Task(**{k: r[k] for k in r.keys() if k in names})

    def create(self, project: str, prompt: str, session_id: str) -> Task:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO tasks (project, prompt, status, session_id, created_at, updated_at) VALUES (?,?,?,?,?,?)",
            (project, prompt, QUEUED, session_id, now, now))
        self.db.commit()
        return self.get(cur.lastrowid)  # type: ignore[return-value]

    def get(self, task_id: int) -> Task | None:
        return self._row(self.db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone())

    def update(self, task: Task, **changes) -> Task:
        for k, v in changes.items():
            setattr(task, k, v)
        task.updated_at = time.time()
        cols = [f.name for f in fields(Task) if f.name != "id"]
        self.db.execute(f"UPDATE tasks SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                        [getattr(task, c) for c in cols] + [task.id])
        self.db.commit()
        return task

    def by_status(self, *statuses: str) -> list[Task]:
        q = f"SELECT * FROM tasks WHERE status IN ({','.join('?' * len(statuses))}) ORDER BY id"
        return [t for t in (self._row(r) for r in self.db.execute(q, statuses)) if t]

    def recent(self, n: int = 5) -> list[Task]:
        return [t for t in (self._row(r) for r in self.db.execute(
            "SELECT * FROM tasks ORDER BY id DESC LIMIT ?", (n,))) if t]

    def kv_get(self, k: str, default: str = "") -> str:
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return r["v"] if r else default

    def kv_set(self, k: str, v: str) -> None:
        self.db.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
        self.db.commit()
