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
    kind TEXT NOT NULL,             -- deadline | todo | study (item_id = roadmap_sessions.id)
    item_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    start TEXT NOT NULL,            -- ISO 8601 có múi giờ
    end_t TEXT NOT NULL,
    status TEXT DEFAULT 'approved', -- approved | done | missed | cancelled
    reminded INTEGER DEFAULT 0,
    created_at REAL
);
-- Thông minh (giai đoạn 6)
-- Lộ trình học (chốt 23/12/2026): chỉ một lộ trình active/paused tại một lúc
CREATE TABLE IF NOT EXISTS roadmaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    start_date TEXT NOT NULL,       -- YYYY-MM-DD
    goal_date TEXT DEFAULT '',
    weekdays TEXT DEFAULT '0,1,2,3,4,5,6',  -- 0 = Thứ Hai ... 6 = Chủ Nhật
    per_day INTEGER DEFAULT 1,
    win_start TEXT DEFAULT '',      -- khung giờ ưa thích HH:MM (rỗng = giờ trống sớm nhất)
    win_end TEXT DEFAULT '',
    template TEXT DEFAULT '',       -- lộ trình viết theo mẫu (để sửa / xem lại)
    status TEXT DEFAULT 'active',   -- active | paused | finished | replaced | deleted
    created_at REAL,
    updated_at REAL
);
CREATE TABLE IF NOT EXISTS roadmap_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    roadmap_id INTEGER NOT NULL,
    seq INTEGER NOT NULL,           -- thứ tự học (1, 2, ...)
    week INTEGER DEFAULT 0,
    week_title TEXT DEFAULT '',
    title TEXT NOT NULL,
    details TEXT DEFAULT '',
    minutes INTEGER NOT NULL,
    source TEXT DEFAULT '',         -- lo-trinh | ban | tuan | mac-dinh | uoc-tinh
    status TEXT DEFAULT 'pending',  -- pending | done
    done_at REAL
);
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
-- Cuộc trò chuyện (chốt 20/12): chỉ một cuộc "open"; chỉ mới khi chủ bấm / gõ /moi.
CREATE TABLE IF NOT EXISTS conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT DEFAULT '',     -- phiên Claude Code đang nối tiếp
    title TEXT DEFAULT '',          -- Haiku đặt lúc tóm tắt
    summary TEXT DEFAULT '',
    status TEXT DEFAULT 'open',     -- open | closed
    started_at REAL,
    ended_at REAL,
    closed_via TEXT DEFAULT '',     -- telegram | app
    nudged INTEGER DEFAULT 0,       -- đã nhắc "cuộc dài rồi" chưa
    sum_fails INTEGER DEFAULT 0
);
-- Tư liệu chủ gửi qua Telegram cho task (chốt 21/12). Bản gốc nằm trong souler-data/inbox; chỉ được chép vào
-- <dự án>/tu-lieu/ lúc task chạy, sau khi đã sang nhánh của task.
CREATE TABLE IF NOT EXISTS materials (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch TEXT NOT NULL,            -- các file gửi cùng lúc (một album) chung một mã
    name TEXT NOT NULL,             -- tên file đã làm sạch
    inbox_path TEXT NOT NULL,
    size INTEGER DEFAULT 0,
    project TEXT DEFAULT '',
    task_id INTEGER DEFAULT 0,
    rel_path TEXT DEFAULT '',       -- đường dẫn trong dự án sau khi chép (tu-lieu/...)
    status TEXT DEFAULT 'new',      -- new | pending (chờ /task) | attached | copied | timetable | dropped
    created_at REAL
);
CREATE TABLE IF NOT EXISTS chat_summaries (   -- bản cũ (trước 20/12), chỉ còn để chuyển sang conversations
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
        if "conv_id" not in turn_cols:
            self.db.execute("ALTER TABLE chat_turns ADD COLUMN conv_id INTEGER DEFAULT 0")
        self.db.commit()
        self._migrate_conversations()

    def _migrate_conversations(self) -> None:
        """Một lần: các phiên hỏi đáp cũ thành cuộc trò chuyện. Phiên gần nhất (kv chat_session) là cuộc đang mở."""
        if self.db.execute("SELECT 1 FROM conversations LIMIT 1").fetchone():
            return
        current = self.kv_get("chat_session")
        sums = {r["session_id"]: r for r in self.db.execute("SELECT * FROM chat_summaries")}
        sessions = list(self.db.execute(
            "SELECT session_id, MIN(at) AS a, MAX(at) AS b FROM chat_turns GROUP BY session_id ORDER BY MIN(at)"))
        with self.db:
            for s in sessions:
                sid = s["session_id"]
                first = self.db.execute("SELECT text FROM chat_turns WHERE session_id=? AND role='owner' "
                                        "ORDER BY id LIMIT 1", (sid,)).fetchone()
                summ = sums.pop(sid, None)
                is_open = sid == current and summ is None
                cur = self.db.execute(
                    "INSERT INTO conversations (session_id, title, summary, status, started_at, ended_at) "
                    "VALUES (?,?,?,?,?,?)",
                    (sid if is_open else "", (first["text"] if first else "")[:60] if summ else "",
                     summ["summary"] if summ else "", "open" if is_open else "closed", s["a"],
                     None if is_open else s["b"]))
                self.db.execute("UPDATE chat_turns SET conv_id=? WHERE session_id=?", (cur.lastrowid, sid))
            for sid, r in sums.items():  # tóm tắt còn mà lượt đã bị dọn
                self.db.execute("INSERT INTO conversations (title, summary, status, started_at, ended_at) "
                                "VALUES (?,?,'closed',?,?)", (r["summary"][:60], r["summary"], r["started_at"],
                                                              r["ended_at"]))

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

    # ---------------------------------------------------------------- tư liệu gửi qua Telegram
    def add_material(self, batch: str, name: str, inbox_path: str, size: int) -> int:
        cur = self.db.execute("INSERT INTO materials (batch, name, inbox_path, size, created_at) VALUES (?,?,?,?,?)",
                              (batch, name, inbox_path, size, time.time()))
        self.db.commit()
        return cur.lastrowid  # type: ignore[return-value]

    def materials(self, *, batch: str | None = None, project: str | None = None, task_id: int | None = None,
                  status: str | None = None) -> list[sqlite3.Row]:
        conds, args = [], []
        for col, val in (("batch", batch), ("project", project), ("task_id", task_id), ("status", status)):
            if val is not None:
                conds.append(f"{col}=?")
                args.append(val)
        where = " WHERE " + " AND ".join(conds) if conds else ""
        return list(self.db.execute(f"SELECT * FROM materials{where} ORDER BY id", args))

    def update_material(self, mid: int, **changes) -> None:
        cols = ", ".join(f"{k}=?" for k in changes)
        self.db.execute(f"UPDATE materials SET {cols} WHERE id=?", [*changes.values(), mid])
        self.db.commit()

    def attach_pending(self, project: str, task_id: int) -> list[sqlite3.Row]:
        """Gắn mọi tư liệu đang chờ của dự án vào task mới."""
        rows = self.materials(project=project, status="pending")
        for r in rows:
            self.db.execute("UPDATE materials SET task_id=?, status='attached' WHERE id=?", (task_id, r["id"]))
        self.db.commit()
        return rows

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

    # ---------------------------------------------------------------- lộ trình học
    def add_roadmap(self, title: str, start: str, goal: str, weekdays: str, per_day: int, window: list[str],
                    template: str, sessions: list[dict]) -> int:
        now = time.time()
        cur = self.db.execute(
            "INSERT INTO roadmaps (title, start_date, goal_date, weekdays, per_day, win_start, win_end, template, "
            "status, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,'active',?,?)",
            (title, start, goal, weekdays, per_day, window[0], window[1], template, now, now))
        rid = int(cur.lastrowid)
        self.db.executemany(
            "INSERT INTO roadmap_sessions (roadmap_id, seq, week, week_title, title, details, minutes, source) "
            "VALUES (?,?,?,?,?,?,?,?)",
            [(rid, i, s.get("week") or 0, s.get("week_title") or "", s["title"], s.get("details") or "",
              int(s["minutes"]), s.get("source") or "") for i, s in enumerate(sessions, 1)])
        self.db.commit()
        return rid

    def get_roadmap(self, rid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM roadmaps WHERE id=?", (rid,)).fetchone()

    def active_roadmap(self) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM roadmaps WHERE status IN ('active','paused') ORDER BY id DESC "
                               "LIMIT 1").fetchone()

    def update_roadmap(self, rid: int, **changes) -> None:
        changes["updated_at"] = time.time()
        self.db.execute(f"UPDATE roadmaps SET {', '.join(k + '=?' for k in changes)} WHERE id=?",
                        [*changes.values(), rid])
        self.db.commit()

    def roadmap_sessions(self, rid: int) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM roadmap_sessions WHERE roadmap_id=? ORDER BY seq", (rid,)))

    def get_roadmap_session(self, sid: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM roadmap_sessions WHERE id=?", (sid,)).fetchone()

    def update_roadmap_session(self, sid: int, **changes) -> None:
        self.db.execute(f"UPDATE roadmap_sessions SET {', '.join(k + '=?' for k in changes)} WHERE id=?",
                        [*changes.values(), sid])
        self.db.commit()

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

    def add_turn(self, session_id: str, role: str, text: str, at: float | None = None, via: str = "telegram",
                 conv_id: int = 0) -> None:
        self.db.execute("INSERT INTO chat_turns (session_id, role, text, at, via, conv_id) VALUES (?,?,?,?,?,?)",
                        (session_id, role, text, at if at is not None else time.time(), via, conv_id))
        self.db.commit()

    def conv_turns(self, conv_id: int) -> list[sqlite3.Row]:
        return list(self.db.execute("SELECT * FROM chat_turns WHERE conv_id=? ORDER BY at, id", (conv_id,)))

    def conv_owner_turns(self, conv_id: int) -> int:
        return self.db.execute("SELECT COUNT(*) FROM chat_turns WHERE conv_id=? AND role='owner'",
                               (conv_id,)).fetchone()[0]

    # ---------------------------------------------------------------- cuộc trò chuyện
    def open_conversation(self) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM conversations WHERE status='open' ORDER BY id DESC LIMIT 1").fetchone()

    def create_conversation(self, at: float | None = None) -> sqlite3.Row:
        cur = self.db.execute("INSERT INTO conversations (status, started_at) VALUES ('open', ?)",
                              (at if at is not None else time.time(),))
        self.db.commit()
        return self.conversation(int(cur.lastrowid))  # type: ignore[return-value]

    def conversation(self, conv_id: int) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM conversations WHERE id=?", (conv_id,)).fetchone()

    def update_conversation(self, conv_id: int, **changes) -> None:
        self.db.execute(f"UPDATE conversations SET {', '.join(k + '=?' for k in changes)} WHERE id=?",
                        [*changes.values(), conv_id])
        self.db.commit()

    def close_conversation(self, conv_id: int, via: str, at: float | None = None) -> None:
        self.update_conversation(conv_id, status="closed", closed_via=via,
                                 ended_at=at if at is not None else time.time())

    def closed_conversations(self, limit: int = 100) -> list[sqlite3.Row]:
        return list(self.db.execute(
            "SELECT c.*, (SELECT COUNT(*) FROM chat_turns t WHERE t.conv_id=c.id AND t.role='owner') AS n "
            "FROM conversations c WHERE status='closed' ORDER BY ended_at DESC LIMIT ?", (limit,)))

    def unsummarized_conversations(self) -> list[sqlite3.Row]:
        return list(self.db.execute(
            "SELECT * FROM conversations WHERE status='closed' AND (summary IS NULL OR summary='') ORDER BY ended_at"))

    def summaries_since(self, since: float) -> list[sqlite3.Row]:
        """Tóm tắt các cuộc đã kết thúc (cho lời dặn hỏi đáp)."""
        return list(self.db.execute("SELECT * FROM conversations WHERE status='closed' AND summary != '' "
                                    "AND ended_at >= ? ORDER BY ended_at", (since,)))

    def conv_session_ids(self, conv_id: int) -> set[str]:
        """Mọi phiên Claude Code của một cuộc (phiên chính + phiên mới khi nối tiếp lỗi)."""
        ids = {r[0] for r in self.db.execute("SELECT DISTINCT session_id FROM chat_turns WHERE conv_id=?", (conv_id,))}
        c = self.conversation(conv_id)
        if c and c["session_id"]:
            ids.add(c["session_id"])
        return {i for i in ids if i}

    def delete_conversation(self, conv_id: int) -> None:
        self.db.execute("DELETE FROM chat_turns WHERE conv_id=?", (conv_id,))
        self.db.execute("DELETE FROM conversations WHERE id=?", (conv_id,))
        self.db.commit()

    def prune_chat(self, before: float) -> None:
        """Xoá các cuộc đã kết thúc trước `before` (kèm các lượt của chúng)."""
        self.db.execute("DELETE FROM chat_turns WHERE conv_id IN (SELECT id FROM conversations "
                        "WHERE status='closed' AND ended_at < ?)", (before,))
        self.db.execute("DELETE FROM conversations WHERE status='closed' AND ended_at < ?", (before,))
        self.db.commit()

    def tasks_since(self, since: float) -> list[Task]:
        return [t for t in (self._row(r) for r in self.db.execute(
            "SELECT * FROM tasks WHERE updated_at >= ? OR created_at >= ? ORDER BY id", (since, since))) if t]
