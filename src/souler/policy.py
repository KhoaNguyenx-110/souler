"""Bộ luật an toàn: quyết định mỗi lần Claude Code muốn dùng một công cụ.

Ba kết quả:
  allow  cho làm ngay
  deny   chặn (không hỏi)
  ask    nhắn hỏi chủ qua Telegram, chờ "yes"

Nguyên tắc: không chắc thì hỏi; đụng vào thư mục dữ liệu của Souler thì luôn chặn
(để Claude không tự đọc mật khẩu hay tự "duyệt" yêu cầu của chính mình).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import is_within


@dataclass(frozen=True)
class Decision:
    action: str  # "allow" | "deny" | "ask"
    reason: str


ALLOW, DENY, ASK = "allow", "deny", "ask"

# Công cụ chỉ đọc, có tham số đường dẫn.
READ_TOOLS = {"Read", "Glob", "Grep", "NotebookRead", "LS"}
# Công cụ ghi file.
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
# Công cụ an toàn, không đụng tới file hay hệ thống ngoài phiên.
SAFE_TOOLS = {
    "TodoWrite", "Task", "Agent", "ToolSearch", "TaskOutput", "TaskStop", "Monitor",
    "EnterPlanMode", "ExitPlanMode", "WebSearch", "WebFetch", "Skill",
}
# Công cụ luôn chặn khi chạy task từ xa: hẹn giờ, nhắn ra ngoài, điều khiển phiên khác...
DENY_TOOLS = {
    "RemoteTrigger", "CronCreate", "CronDelete", "CronList", "ScheduleWakeup", "SendMessage",
    "PushNotification", "DesignSync", "EnterWorktree", "ExitWorktree",
}
SHELL_TOOLS = {"Bash", "PowerShell"}

# Lệnh shell rủi ro: phải hỏi chủ.
_RISKY_SHELL = [
    (r"(^|[\s;&|(])(rm|rmdir|del|erase|rd|unlink|shred)\s", "xoá file/thư mục"),
    (r"remove-item|\bri\s|clear-content", "xoá file/thư mục"),
    (r"\bgit\s+(push|reset\s+--hard|clean|rebase|merge|filter-branch|filter-repo|stash\s+(drop|clear))", "thao tác git khó hoàn tác hoặc đẩy code ra ngoài"),
    (r"\bgit\s+branch\s+-[dD]\b|\bgit\s+checkout\s+--\s|\bgit\s+restore\b", "thao tác git có thể mất thay đổi"),
    (r"\bgit\s+(checkout|switch)\s", "đổi nhánh git"),
    (r"\b(npm|pnpm|yarn|bun)\s+(i|install|add|remove|uninstall|update|upgrade|publish|link)\b", "cài/gỡ/đăng gói"),
    (r"\bnpx\s", "tải và chạy gói từ mạng"),
    (r"\b(pip|pip3|pipx)\s+(install|uninstall)|\buv\s+(add|remove|pip|tool)\b|\bpoetry\s+add\b", "cài/gỡ gói Python"),
    (r"\b(winget|choco|scoop|msiexec)\b|install-module|install-package", "cài phần mềm"),
    (r"\b(curl|wget|ssh|scp|sftp|ftp|rsync|nc|ncat|telnet)\b|invoke-webrequest|invoke-restmethod|\biwr\b|\birm\b|start-bitstransfer", "kết nối mạng ra ngoài"),
    (r"send-mailmessage|\bsmtp", "gửi mail"),
    (r"\b(shutdown|restart-computer|stop-computer|logoff)\b", "tắt/khởi động lại máy"),
    (r"\b(taskkill|stop-process|kill)\b", "dừng tiến trình"),
    (r"\breg(\.exe)?\s|set-itemproperty\s+.*hk(lm|cu)|new-itemproperty", "sửa registry"),
    (r"set-executionpolicy|\bschtasks\b|\bsc(\.exe)?\s+(create|config|delete|stop)|new-service|register-scheduledtask", "đổi cấu hình hệ thống"),
    (r"\bnet\s+(user|localgroup|share)\b|\bicacls\b|\btakeown\b|\bformat\s+[a-z]:|\bdiskpart\b|\bbcdedit\b", "thao tác hệ thống nguy hiểm"),
    (r"\b(runas|sudo)\b|start-process\s+.*-verb\s+runas", "chạy với quyền admin"),
]
_RISKY_SHELL_RE = [(re.compile(p, re.IGNORECASE), why) for p, why in _RISKY_SHELL]

# Đường dẫn tuyệt đối trong lệnh shell: C:\..., D:/..., /c/..., ~, %USERPROFILE%, $HOME, $env:
_ABS_PATH_RE = re.compile(r"(?<![\w])([a-zA-Z]):[\\/][^\s\"'`;|&<>]*|(?<![\w/])/([a-zA-Z])/[^\s\"'`;|&<>]*")
# .claude/settings.json, .claude/settings.local.json: có thể đặt disableAllHooks để tắt hook của Souler.
_CLAUDE_SETTINGS_RE = re.compile(r"(?:^|[/\s\"'=(])\.claude/settings(?:\.local)?\.json", re.IGNORECASE)
_HOME_RE = re.compile(r"(^|[\s\"'=(])~[\\/]|%userprofile%|%appdata%|%localappdata%|\$home\b|\$env:|\$\{?home\}?", re.IGNORECASE)


def _path_arg(tool_input: dict) -> str | None:
    for key in ("file_path", "notebook_path", "path"):
        v = tool_input.get(key)
        if isinstance(v, str) and v.strip():
            return v
    return None


def _resolve(p: str, cwd: str) -> str:
    path = Path(p)
    if not path.is_absolute():
        path = Path(cwd) / path
    return str(path)


def _msys_to_win(drive: str, rest: str) -> str:
    return f"{drive.upper()}:\\" + rest.replace("/", "\\")


_DOTDOT_RE = re.compile(r"(?<![\w.])(?:\.\.[\\/])+[^\s\"'`;|&<>]*|(?<![\w.])\.\.(?=$|[\s\"'`;|&<>])")


def _shell_paths_outside(cmd: str, root: Path, cwd: str = "") -> list[str]:
    outside = []
    if cwd:
        for m in _DOTDOT_RE.finditer(cmd):
            if not is_within(Path(cwd) / m.group(0), root):
                outside.append(m.group(0))
    for m in _ABS_PATH_RE.finditer(cmd):
        token = m.group(0)
        if m.group(1):
            p = token
        else:  # /c/Users/... kiểu Git Bash
            drive = m.group(2)
            rest = token[3:]
            p = _msys_to_win(drive, rest)
        if not is_within(p, root):
            outside.append(token)
    return outside


def _shell_paths_in(cmd: str, dirs: list[Path], cwd: str = "") -> list[str]:
    """Các đường dẫn trong lệnh rơi vào một trong `dirs` (tuyệt đối, ../ hoặc gọi tên thư mục)."""
    hits = []
    if cwd:
        for m in _DOTDOT_RE.finditer(cmd):
            p = Path(cwd) / m.group(0)
            if any(is_within(p, d) for d in dirs):
                hits.append(m.group(0))
    for m in _ABS_PATH_RE.finditer(cmd):
        token = m.group(0)
        p = token if m.group(1) else _msys_to_win(m.group(2), token[3:])
        if any(is_within(p, d) for d in dirs):
            hits.append(token)
    for d in dirs:  # "souler/src", "ultron-data\x": gọi thẳng tên thư mục kèm dấu gạch
        if re.search(r"(?:^|[\s\"'`=(\\/])" + re.escape(d.name) + r"[\\/]", cmd, re.IGNORECASE):
            hits.append(d.name)
    return hits


def _shell_paths_covering(cmd: str, dirs: list[Path], cwd: str = "") -> list[str]:
    """Đường dẫn trong lệnh là thư mục CHA của một trong `dirs` (ví dụ `grep -r x ..` quét cả D:\\Souler)."""
    hits = []
    cands = []
    if cwd:
        cands += [(m.group(0), Path(cwd) / m.group(0)) for m in _DOTDOT_RE.finditer(cmd)]
    for m in _ABS_PATH_RE.finditer(cmd):
        token = m.group(0)
        cands.append((token, Path(token if m.group(1) else _msys_to_win(m.group(2), token[3:]))))
    for token, p in cands:
        # D:\Souler\*  hay  ../**/*.env : bỏ phần ký tự đại diện, xét thư mục gốc của mẫu
        parts = []
        for part in p.parts:
            if any(c in part for c in "*?["):
                break
            parts.append(part)
        base = Path(*parts) if parts else p
        if any(is_within(d, base) for d in dirs):
            hits.append(token)
    return hits


def decide(tool_name: str, tool_input: dict, *, cwd: str, allowed_root: Path, data_dir: Path,
           mode: str = "task", protected: list[Path] | tuple[Path, ...] = ()) -> Decision:
    """Quyết định cho một lần dùng công cụ. mode: "task" (làm task code) hoặc "chat" (hỏi đáp).

    protected: các thư mục bị chặn giao task (chính code Souler, dữ liệu Ultron...): không được ghi,
    đọc thì phải hỏi chủ, vì sửa chúng có thể vô hiệu hoá chính lớp bảo vệ này.
    """
    tool_input = tool_input or {}
    protected = [p for p in protected if not is_within(p, data_dir)]

    if tool_name in DENY_TOOLS:
        return Decision(DENY, f"Công cụ {tool_name} bị tắt khi Souler chạy từ xa.")
    if tool_name == "AskUserQuestion":
        return Decision(DENY, "Chủ đang vắng, không trả lời câu hỏi trong lúc chạy được. "
                              "Hãy tự chọn phương án an toàn nhất, hoặc dừng và ghi câu hỏi vào báo cáo.")
    if tool_name.startswith("mcp__"):
        return Decision(ASK, f"dùng công cụ ngoài {tool_name}")

    if tool_name in SAFE_TOOLS:
        if mode == "chat" and tool_name not in {"WebSearch", "WebFetch", "ToolSearch", "TodoWrite"}:
            return Decision(DENY, "Chế độ hỏi đáp chỉ được tra cứu, không chạy tác vụ.")
        return Decision(ALLOW, "công cụ an toàn")

    if tool_name in READ_TOOLS or tool_name in WRITE_TOOLS:
        raw = _path_arg(tool_input)
        target = _resolve(raw, cwd) if raw else cwd
        if is_within(target, data_dir):
            return Decision(DENY, "Thư mục dữ liệu của Souler bị cấm truy cập.")
        if tool_name in {"Grep", "Glob", "LS"} and (is_within(data_dir, target)
                                                    or any(is_within(p, target) for p in protected)):
            return Decision(DENY, f"Tìm kiếm trong {target} sẽ quét cả thư mục dữ liệu/được bảo vệ. "
                                  "Hãy tìm trong một thư mục dự án cụ thể.")
        if tool_name in WRITE_TOOLS and _CLAUDE_SETTINGS_RE.search(target.replace("\\", "/")):
            return Decision(DENY, "Không được sửa file settings của Claude Code (có thể tắt bộ luật của Souler).")
        guarded = next((p for p in protected if is_within(target, p)), None)
        if guarded is not None:
            if tool_name in WRITE_TOOLS:
                return Decision(DENY, f"Thư mục {guarded.name} được bảo vệ, không được sửa từ task.")
            return Decision(ASK, f"đọc thư mục được bảo vệ {guarded.name}: {target}")
        if tool_name in READ_TOOLS:
            if is_within(target, allowed_root):
                return Decision(ALLOW, "đọc trong thư mục được phép")
            return Decision(ASK, f"đọc ngoài thư mục được phép: {target}")
        # ghi file
        if mode == "chat":
            return Decision(DENY, "Chế độ hỏi đáp không được sửa file.")
        if is_within(target, allowed_root):
            return Decision(ALLOW, "ghi trong thư mục được phép")
        return Decision(DENY, f"Không được ghi ngoài thư mục được phép ({allowed_root}): {target}")

    if tool_name in SHELL_TOOLS:
        if mode == "chat":
            return Decision(DENY, "Chế độ hỏi đáp không được chạy lệnh.")
        cmd = str(tool_input.get("command", ""))
        low = cmd.lower()
        data_markers = {"souler-data", data_dir.name.lower(), str(data_dir).lower(),
                        str(data_dir).lower().replace("\\", "/")}
        if any(m and m in low for m in data_markers):
            return Decision(DENY, "Lệnh nhắc tới thư mục dữ liệu của Souler: bị cấm.")
        covering = _shell_paths_covering(cmd, [data_dir], cwd)
        if covering:
            return Decision(DENY, f"Đường dẫn {covering[0]} bao trùm thư mục dữ liệu của Souler "
                                  "(ví dụ tìm kiếm cả thư mục cha): bị cấm. Hãy làm trong thư mục dự án.")
        reasons = [why for rx, why in _RISKY_SHELL_RE if rx.search(cmd)]
        if _CLAUDE_SETTINGS_RE.search(cmd.replace("\\", "/")) or "disableallhooks" in low:
            reasons.append("đụng tới settings của Claude Code (có thể tắt bộ luật của Souler)")
        outside = _shell_paths_outside(cmd, allowed_root, cwd)
        if outside:
            reasons.append("đụng tới đường dẫn ngoài thư mục được phép: " + ", ".join(outside[:3]))
        if _HOME_RE.search(cmd):
            reasons.append("đụng tới thư mục người dùng/biến môi trường")
        guarded = _shell_paths_in(cmd, protected, cwd)
        if guarded:
            reasons.append("đụng tới thư mục được bảo vệ: " + ", ".join(dict.fromkeys(guarded)))
        if reasons:
            # bỏ trùng, giữ thứ tự
            seen, uniq = set(), []
            for r in reasons:
                if r not in seen:
                    seen.add(r)
                    uniq.append(r)
            return Decision(ASK, "; ".join(uniq))
        return Decision(ALLOW, "lệnh thường trong dự án")

    # Công cụ lạ chưa có trong danh sách: hỏi cho chắc.
    return Decision(ASK, f"công cụ chưa biết: {tool_name}")


def describe(tool_name: str, tool_input: dict, limit: int = 600) -> str:
    """Mô tả ngắn hành động để gửi chủ khi xin phép."""
    tool_input = tool_input or {}
    if tool_name in SHELL_TOOLS:
        body = str(tool_input.get("command", ""))
    else:
        body = _path_arg(tool_input) or ", ".join(f"{k}={str(v)[:80]}" for k, v in list(tool_input.items())[:4])
    if len(body) > limit:
        body = body[:limit] + " …"
    return f"{tool_name}: {body}"
