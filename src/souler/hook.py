"""Hook PreToolUse cho Claude Code: `python -m souler.hook`.

Claude Code gửi thông tin công cụ sắp dùng qua stdin (JSON). Hook trả về allow/deny.
Mọi lỗi bất ngờ đều dẫn tới deny (an toàn trước tiên).

Chạy dưới tài khoản task riêng: hook không đọc được souler-data, nên Souler đưa đường dẫn tới
hook.json (không bí mật, tài khoản task chỉ đọc) qua biến SOULER_HOOK_CONFIG.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from . import approvals, policy
from .config import load_config


@dataclass
class HookSettings:
    allowed_root: Path
    data_dir: Path
    blocked_projects: list[str]
    approval_wait_minutes: float
    req_dir: Path
    ans_dir: Path


def load_settings() -> HookSettings:
    path = os.environ.get("SOULER_HOOK_CONFIG")
    if path:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return HookSettings(Path(raw["allowed_root"]), Path(raw["data_dir"]),
                            [str(x) for x in raw.get("blocked_projects", [])],
                            float(raw.get("approval_wait_minutes", 15)),
                            Path(raw["req_dir"]), Path(raw["ans_dir"]))
    cfg = load_config()
    return HookSettings(cfg.allowed_root, cfg.data_dir, cfg.blocked_projects, cfg.approval_wait_minutes,
                        cfg.approvals_dir, cfg.approvals_dir)


def _out(decision: str, reason: str) -> None:
    # Ghi thẳng bytes UTF-8: không phụ thuộc bảng mã của console Windows.
    data = json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": decision,
            "permissionDecisionReason": reason,
        }
    }, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        cfg = load_settings()
        tool = str(data.get("tool_name", ""))
        tool_input = data.get("tool_input") or {}
        cwd = str(data.get("cwd") or os.getcwd())
        mode = os.environ.get("SOULER_MODE", "task")
        protected = [cfg.allowed_root / name for name in cfg.blocked_projects]
        d = policy.decide(tool, tool_input, cwd=cwd, allowed_root=cfg.allowed_root,
                          data_dir=cfg.data_dir, mode=mode, protected=protected)
        if d.action == policy.ALLOW:
            _out("allow", f"Souler: {d.reason}")
        elif d.action == policy.DENY:
            _out("deny", f"Souler chặn: {d.reason}")
        else:
            wait_s = float(os.environ.get("SOULER_APPROVAL_WAIT_S") or cfg.approval_wait_minutes * 60)
            ok = approvals.request_and_wait(
                cfg.req_dir,
                task_id=os.environ.get("SOULER_TASK_ID", "?"),
                mode=mode,
                tool_name=tool,
                summary=policy.describe(tool, tool_input),
                reason=d.reason,
                wait_s=wait_s,
                ans_dir=cfg.ans_dir,
            )
            if ok:
                _out("allow", "Chủ đã đồng ý qua Telegram.")
            else:
                _out("deny", "Chủ không đồng ý hoặc không trả lời kịp. Đừng tìm cách khác để làm "
                             "việc này; hãy ghi nó vào phần CHƯA LÀM / VƯỚNG MẮC của báo cáo.")
    except Exception as e:  # noqa: BLE001 - hook phải luôn trả lời, lỗi thì chặn
        _out("deny", f"Souler hook lỗi, chặn để an toàn: {type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
