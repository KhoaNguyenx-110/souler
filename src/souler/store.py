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
CREATE TABLE IF NOT EXISTS deadlines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    due TEXT NOT NULL,              -- ISO 8601 có múi giờ
    notes TEXT DEFAULT '',
    offsets TEXT DEFAULT '',        -- "4d,2d,1d,5h"
    status TEXT DEFAULT 'active',   -- active | done | deleted
    gcal_event_id TEXT DEFAULT '',
    gcal_dirty INTEGER DEFAULT 1,   -- cần đồng bộ lên Google Calendar
    overdue_sent INTEGER DEFAULT 0,
    created_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS reminders_sent (
    deadline_id INTEGER,
    key TEXT,
    sent_at REAL,
    PRIMARY KEY (deadline_id, key)
);
-- Thời gian biểu (giai đoạn 3)
CREATE TABLE IF NOT EXISTS busy (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,             -- class (lịch học) | weekly (bận hằng tuần) | once (bận một lần)
    title TEXT NOT NULL,
    weekday INTEGER,                -- 0 = Thứ Hai ... 6 = Chủ Nhật
    start TEXT NOT NULL,            -- HH:MM
    end_t TEXT NOT NULL,            -- HH:MM
    date_from TEXT,                 -- YYYY-MM-DD
    date_to TEXT,
    on_date TEXT,                   -- cho kind = once
    room TEXT DEFAULT '',
    created_at REAL
);
CREATE TABLE IF NOT EXISTS todos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    notes TEXT DEFAULT '',
    effort_min INTEGER DEFAULT 0,
    status TEXT DEFAULT 'active',   -- active | done | deleted
    created_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,             -- deadline | todo
    item_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    start TEXT NOT NULL,            -- ISO 8601 có múi giờ
    end_t TEXT NOT NULL,
    status TEXT DEFAULT 'approved', -- approved | done | missed | cancelled
    reminded INTEGER DEFAULT 0,
    created_at REAL
);
-- Thông minh (giai đoạn 6)
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    text TEXT NOT NULL,
    kind TEXT DEFAULT 'personal',   -- personal | code (code: được đưa vào /task)
    status TEXT DEFAULT 'active',   -- active | deleted
    source TEXT DEFAULT 'chat',     -- chat (Claude đề xuất) | owner (chủ tự thêm)
    created_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS chat_turns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,             -- owner | souler
    text TEXT NOT NULL,
    at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS chat_summaries (
    session_id TEXT PRIMARY KEY,
    summary TEXT NOT NULL,
    started_at REAL,
    ended_at REAL,
    created_at REAL
);
"""

DL_ACTIVE, DL_DONE, DL_DELETED = "active", "done", "deleted"


@dataclass
class Deadline:
    id: int
    title: str
    due: str
    notes: str = ""
    offsets: str = ""
    status: str = DL_ACTIVE
    gcal_event_id: str = ""
    gcal_dirty: int = 1
    overdue_sent: int = 0
    created_at: float = 0.0
    updated_at: float = 0.0
    effort_min: int = 0             # thời gian cần để làm (phút), Souler đoán, chủ sửa

    @property
    def due_dt(self):
        from datetime import datetime
        return datetime.fromisoformat(self.due)

    @property
    def offset_list(self) -> list[str]:
        return [o for o in self.offsets.split(",") if o]


class Store:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(_SCHEMA)
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(deadlines)")}
        if "effort_min" not in cols:  # nâng cấp dữ liệu cũ
            self.db.execute("ALTER TABLE deadlines ADD COLUMN effort_min INTEGER DEFAULT 0")
        turn_cols = {r["name"] for r in self.db.execute("PRAGMA table_info(chat_turns)")}
        if "via" not in turn_cols:  # giai đoạn 7: tin đến từ Telegram hay app trên máy
            self.db.execute("ALTER TABLE chat_turns ADD COLUMN via TEXT DEFAULT 'telegram'")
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

    # ---------------------------------------------------------------- deadline
    def _dl(self, r: sqlite3.Row | None) -> Deadline | None:
        if r is None:
            return None
        names = {f.name for f in fields(Deadline)}
        return Deadline(**{k: r[k] for k in r.keys() if k in names})

    def add_deadline(self, title: str, due_iso: str, notes: str, offsets: list[str],
                     effort_min: int = 0) -> Deadline:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO deadlines (title, due, notes, offsets, created_at, updated_at, effort_min) "
            "VALUES (?,?,?,?,?,?,?)",
            (title, due_iso, notes, ",".join(offsets), now, now, int(effort_min)))
        self.db.commit()
        return self.get_deadline(cur.lastrowid)  # type: ignore[return-value]

    def get_deadline(self, did: int) -> Deadline | None:
        return self._dl(self.db.execute("SELECT * FROM deadlines WHERE id=?", (did,)).fetchone())

    def update_deadline(self, dl: Deadline, **changes) -> Deadline:
        for k, v in changes.items():
            setattr(dl, k, v)
        dl.updated_at = time.time()
        cols = [f.name for f in fields(Deadline) if f.name != "id"]
        self.db.execute(f"UPDATE deadlines SET {', '.join(c + '=?' for c in cols)} WHERE id=?",
                        [getattr(dl, c) for c in cols] + [dl.id])
        self.db.commit()
        return dl

    def deadlines(self, *statuses: str) -> list[Deadline]:
        statuses = statuses or (DL_ACTIVE,)
        q = f"SELECT * FROM deadlines WHERE status IN ({','.join('?' * len(statuses))}) ORDER BY due"
        return [d for d in (self._dl(r) for r in self.db.execute(q, statuses)) if d]

    def dirty_deadlines(self) -> list[Deadline]:
        return [d for d in (self._dl(r) for r in self.db.execute(
            "SELECT * FROM deadlines WHERE gcal_dirty=1 ORDER BY id")) if d]

    def reminder_sent(self, did: int, key: str) -> bool:
        return self.db.execute("SELECT 1 FROM reminders_sent WHERE deadline_id=? AND key=?",
                               (did, key)).fetchone() is not None

    def mark_reminder(self, did: int, key: str) -> None:
        self.db.execute("INSERT OR IGNORE INTO reminders_sent (deadline_id, key, sent_at) VALUES (?,?,?)",
                        (did, key, time.time()))
        self.db.commit()

    def clear_reminders(self, did: int) -> None:
        self.db.execute("DELETE FROM reminders_sent WHERE deadline_id=?", (did,))
        self.db.commit()

    def kv_set(self, k: str, v: str) -> None:
        self.db.execute("INSERT INTO kv (k, v) VALUES (?, ?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))
        self.db.commit()

    # ---------------------------------------------------------------- thời gian biểu
    def add_busy(self, kind: str, title: str, start: str, end: str, *, weekday: int | None = None,
                 date_from: str | None = None, date_to: str | None = None, on_date: str | None = None,
                 room: str = "", commit: bool = True) -> int:
        cur = self.db.execute(
            "INSERT INTO busy (kind, title, weekday, start, end_t, date_from, date_to, on_date, room, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (kind, title, weekday, start, end, date_from, date_to, on_date, room, time.time()))
        if commit:
            self.db.commit()
        return int(cur.lastrowid)

    def busy_rows(self, *kinds: str) -> list[sqlite3.Row]:
        if kinds:
            q = f"SELECT * FROM busy WHERE kind IN ({','.join('?' * len(kinds))}) ORDER BY weekday, start, id"
            return list(self.db.execute(q, kinds))
        return list(self.db.execute("SELECT * FROM busy ORDER BY kind, on_date, weekday, start, id"))

    def get_busy(self, bid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM busy WHERE id=?", (bid,)).fetchone()

    def delete_busy(self, bid: int) -> bool:
        cur = self.db.execute("DELETE FROM busy WHERE id=?", (bid,))
        self.db.commit()
        return cur.rowcount > 0

    def replace_classes(self, classes: list[dict]) -> int:
        """Thay toàn bộ lịch học bằng lịch mới (giờ bận nhắn thêm giữ nguyên)."""
        with self.db:
            self.db.execute("DELETE FROM busy WHERE kind='class'")
            for c in classes:
                self.add_busy("class", c["title"], c["start"], c["end"], weekday=c["weekday"],
                              date_from=c.get("from"), date_to=c.get("to"), room=c.get("room", ""), commit=False)
        return len(classes)

    def add_todo(self, title: str, effort_min: int, notes: str = "") -> int:
        now = time.time()
        cur = self.db.execute("INSERT INTO todos (title, notes, effort_min, created_at, updated_at) "
                              "VALUES (?,?,?,?,?)", (title, notes, int(effort_min), now, now))
        self.db.commit()
        return int(cur.lastrowid)

    def get_todo(self, tid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM todos WHERE id=?", (tid,)).fetchone()

    def update_todo(self, tid: int, **changes) -> None:
        changes["updated_at"] = time.time()
        self.db.execute(f"UPDATE todos SET {', '.join(k + '=?' for k in changes)} WHERE id=?",
                        [*changes.values(), tid])
        self.db.commit()

    def todos(self, status: str = "active") -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM todos WHERE status=? ORDER BY id", (status,)))

    def add_block(self, kind: str, item_id: int, title: str, start_iso: str, end_iso: str,
                  status: str = "approved") -> int:
        cur = self.db.execute("INSERT INTO blocks (kind, item_id, title, start, end_t, status, created_at) "
                              "VALUES (?,?,?,?,?,?,?)", (kind, item_id, title, start_iso, end_iso, status, time.time()))
        self.db.commit()
        return int(cur.lastrowid)

    def get_block(self, bid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM blocks WHERE id=?", (bid,)).fetchone()

    def update_block(self, bid: int, **changes) -> None:
        self.db.execute(f"UPDATE blocks SET {', '.join(k + '=?' for k in changes)} WHERE id=?",
                        [*changes.values(), bid])
        self.db.commit()

    def blocks(self, *statuses: str) -> list[sqlite3.Row]:
        statuses = statuses or ("approved",)
        q = f"SELECT * FROM blocks WHERE status IN ({','.join('?' * len(statuses))}) ORDER BY start"
        return list(self.db.execute(q, statuses))

    def blocks_of(self, kind: str, item_id: int) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM blocks WHERE kind=? AND item_id=? ORDER BY start",
                                    (kind, item_id)))

    # ---------------------------------------------------------------- trí nhớ & ngữ cảnh (giai đoạn 6)
    def add_memory(self, text: str, kind: str = "personal", source: str = "chat") -> int:
        now = time.time()
        cur = self.db.execute("INSERT INTO memories (text, kind, status, source, created_at, updated_at) "
                              "VALUES (?,?,'active',?,?,?)", (text, kind, source, now, now))
        self.db.commit()
        return int(cur.lastrowid)

    def memories(self, status: str = "active") -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM memories WHERE status=? ORDER BY id", (status,)))

    def get_memory(self, mid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM memories WHERE id=?", (mid,)).fetchone()

    def set_memory_status(self, mid: int, status: str) -> None:
        self.db.execute("UPDATE memories SET status=?, updated_at=? WHERE id=?", (status, time.time(), mid))
        self.db.commit()

    def add_turn(self, session_id: str, role: str, text: str, at: float | None = None, via: str = "telegram") -> None:
        self.db.execute("INSERT INTO chat_turns (session_id, role, text, at, via) VALUES (?,?,?,?,?)",
                        (session_id, role, text, at if at is not None else time.time(), via))
        self.db.commit()

    def recent_turns(self, limit: int = 60) -> list[sqlite3.Row]:
        """Các lượt hỏi đáp mới nhất (cũ trước), cho màn Hỏi đáp của app."""
        rows = list(self.db.execute("SELECT * FROM chat_turns ORDER BY at DESC, id DESC LIMIT ?", (limit,)))
        return rows[::-1]

    def turns(self, session_id: str) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM chat_turns WHERE session_id=? ORDER BY id", (session_id,)))

    def unsummarized_sessions(self, ended_before: float) -> list[sqlite3.Row]:
        """Các phiên hỏi đáp đã kết thúc (lượt cuối trước `ended_before`) mà chưa có tóm tắt."""
        return list(self.db.execute(
            "SELECT session_id, MIN(at) AS started_at, MAX(at) AS ended_at FROM chat_turns "
            "WHERE session_id NOT IN (SELECT session_id FROM chat_summaries) "
            "GROUP BY session_id HAVING MAX(at) < ? ORDER BY MAX(at)", (ended_before,)))

    def add_summary(self, session_id: str, summary: str, started_at: float, ended_at: float) -> None:
        self.db.execute("INSERT OR REPLACE INTO chat_summaries (session_id, summary, started_at, ended_at, created_at) "
                        "VALUES (?,?,?,?,?)", (session_id, summary, started_at, ended_at, time.time()))
        self.db.commit()

    def summaries_since(self, since: float) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM chat_summaries WHERE ended_at >= ? ORDER BY ended_at", (since,)))

    def prune_chat(self, turns_before: float, summaries_before: float) -> None:
        self.db.execute("DELETE FROM chat_turns WHERE at < ? AND session_id IN (SELECT session_id FROM chat_summaries)",
                        (turns_before,))
        self.db.execute("DELETE FROM chat_summaries WHERE ended_at < ?", (summaries_before,))
        self.db.commit()

    def tasks_since(self, since: float) -> list[Task]:
        return [t for t in (self._row(r) for r in self.db.execute(
            "SELECT * FROM tasks WHERE updated_at >= ? OR created_at >= ? ORDER BY id", (since, since))) if t]
