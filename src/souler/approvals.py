"""Xin phép chủ qua file trong thư mục approvals (giữa hook và Souler).

Hook (tiến trình con của Claude Code) ghi  <id>.req.json  rồi chờ  <id>.ans.json.
Souler đọc yêu cầu, nhắn chủ qua Telegram, chủ bấm Đồng ý/Từ chối thì Souler ghi câu trả lời.

Yêu cầu và câu trả lời có thể nằm ở hai thư mục khác nhau (req_dir, ans_dir). Khi task chạy dưới
tài khoản riêng, Windows chỉ cho tài khoản đó ghi req_dir, còn ans_dir chỉ đọc: Claude không thể
tự ghi câu trả lời "Đồng ý". Chạy dưới tài khoản của chủ thì cả hai là thư mục approvals trong
souler-data, được bộ luật chặn.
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
                     reason: str, wait_s: float, poll_s: float = 1.0, ans_dir: Path | None = None) -> bool:
    """Ghi yêu cầu rồi chờ. Trả về True nếu chủ đồng ý; hết giờ hoặc lỗi = False."""
    d.mkdir(parents=True, exist_ok=True)
    rid = uuid.uuid4().hex[:12]
    now = time.time()
    req = ApprovalRequest(rid, task_id, mode, tool_name, summary, reason, now, now + wait_s)
    rp, ap = req_path(d, rid), ans_path(ans_dir or d, rid)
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
        for p in (rp, ap):  # ans_dir chỉ đọc với tài khoản task: Souler tự dọn (cleanup_answers)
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


def answer(d: Path, rid: str, approved: bool, ans_dir: Path | None = None) -> bool:
    """Ghi câu trả lời. False nếu yêu cầu đã hết hạn/không còn."""
    if not req_path(d, rid).exists():
        return False
    (ans_dir or d).mkdir(parents=True, exist_ok=True)
    _atomic_write(ans_path(ans_dir or d, rid), {"approved": approved, "at": time.time()})
    return True


def cleanup_answers(d: Path, ans_dir: Path, min_age_s: float = 30) -> int:
    """Xoá câu trả lời mà yêu cầu đã không còn (hook không tự xoá được khi ans_dir chỉ đọc)."""
    n = 0
    now = time.time()
    for p in ans_dir.glob("*.ans.json"):
        rid = p.name[: -len(".ans.json")]
        try:
            if not req_path(d, rid).exists() and now - p.stat().st_mtime >= min_age_s:
                p.unlink()
                n += 1
        except OSError:
            pass
    return n


def still_pending(d: Path, rid: str) -> bool:
    return req_path(d, rid).exists()
