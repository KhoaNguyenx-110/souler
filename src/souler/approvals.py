"""Xin phép chủ qua file trong thư mục approvals (giữa hook và Souler).

Hook (tiến trình con của Claude Code) ghi  <id>.req.json  rồi chờ  <id>.ans.json.
Souler đọc yêu cầu, nhắn chủ qua Telegram, chủ bấm Đồng ý/Từ chối thì Souler ghi câu trả lời.
Claude Code bị chặn khỏi thư mục dữ liệu nên không thể tự ghi câu trả lời.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path


def _atomic_write(path: Path, data: dict) -> None:
    tmp = path.with_suffix(path.suffix + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class ApprovalRequest:
    id: str
    task_id: str
    mode: str
    tool_name: str
    summary: str
    reason: str
    created: float
    expires: float

    @classmethod
    def load(cls, path: Path) -> "ApprovalRequest":
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def req_path(d: Path, rid: str) -> Path:
    return d / f"{rid}.req.json"


def ans_path(d: Path, rid: str) -> Path:
    return d / f"{rid}.ans.json"


# --- phía hook -----------------------------------------------------------
def request_and_wait(d: Path, *, task_id: str, mode: str, tool_name: str, summary: str,
                     reason: str, wait_s: float, poll_s: float = 1.0) -> bool:
    """Ghi yêu cầu rồi chờ. Trả về True nếu chủ đồng ý; hết giờ hoặc lỗi = False."""
    d.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex[:12]
    now = time.time()
    req = ApprovalRequest(rid, task_id, mode, tool_name, summary, reason, now, now + wait_s)
    rp, ap = req_path(d, rid), ans_path(d, rid)
    _atomic_write(rp, req.__dict__)
    try:
        while time.time() < req.expires:
            if ap.exists():
                try:
                    return bool(json.loads(ap.read_text(encoding="utf-8")).get("approved"))
                except (OSError, ValueError):
                    pass
            time.sleep(poll_s)
        return False
    finally:
        for p in (rp, ap):
            try:
                p.unlink()
            except OSError:
                pass


# --- phía Souler ---------------------------------------------------------
def pending_requests(d: Path) -> list[ApprovalRequest]:
    out = []
    for p in sorted(d.glob("*.req.json")):
        try:
            out.append(ApprovalRequest.load(p))
        except (OSError, ValueError, TypeError):
            continue
    return out


def answer(d: Path, rid: str, approved: bool) -> bool:
    """Ghi câu trả lời. False nếu yêu cầu đã hết hạn/không còn."""
    if not req_path(d, rid).exists():
        return False
    _atomic_write(ans_path(d, rid), {"approved": approved, "at": time.time()})
    return True


def still_pending(d: Path, rid: str) -> bool:
    return req_path(d, rid).exists()
