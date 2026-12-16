"""Chạy Claude Code không giao diện (`claude -p`) với giới hạn thời gian cứng.

- Nội dung task đưa vào qua stdin, không đặt lên dòng lệnh.
- Đọc luồng stream-json để biết phiên, tiến độ, lượt dùng (token, giới hạn 5 giờ...).
- Hết giờ hoặc bị huỷ: giết cả cây tiến trình, vẫn trả về những gì đã thu được.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Config, claude_command, hook_python

COMPLETED, TIMEOUT, CANCELLED, ERROR = "completed", "timeout", "cancelled", "error"


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float = 0.0  # giá quy đổi theo API; dùng gói Claude thì không bị tính tiền này

    def add_message_usage(self, u: dict) -> None:
        self.input_tokens += int(u.get("input_tokens") or 0)
        self.output_tokens += int(u.get("output_tokens") or 0)
        self.cache_read_tokens += int(u.get("cache_read_input_tokens") or 0)
        self.cache_write_tokens += int(u.get("cache_creation_input_tokens") or 0)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens


@dataclass
class RunResult:
    status: str = ERROR
    session_id: str | None = None
    result_text: str = ""
    is_error: bool = False
    usage: Usage = field(default_factory=Usage)
    num_turns: int = 0
    duration_s: float = 0.0
    rate_limit: dict | None = None
    denials: list[dict] = field(default_factory=list)
    last_texts: list[str] = field(default_factory=list)
    todos: list[dict] = field(default_factory=list)
    tool_calls: int = 0
    error: str = ""
    model: str = ""


def write_claude_settings(cfg: Config) -> Path:
    """File settings cho Claude Code: gắn hook PreToolUse của Souler cho mọi công cụ."""
    py = hook_python()
    hook_timeout = int(cfg.approval_wait_minutes * 60 + 120)
    settings = {
        "hooks": {
            "PreToolUse": [{
                "matcher": "*",
                "hooks": [{"type": "command", "command": f'"{py}" -m souler.hook', "timeout": hook_timeout}],
            }]
        }
    }
    cfg.ensure_dirs()
    cfg.claude_settings_file.write_text(json.dumps(settings, indent=2), encoding="utf-8")
    return cfg.claude_settings_file


def build_args(cfg: Config, *, session_id: str, resume: bool, system_prompt: str,
               model: str | None = None) -> list[str]:
    args = claude_command(cfg) + [
        "-p",
        "--output-format", "stream-json",
        "--verbose",
        "--permission-mode", "dontAsk",
        "--settings", str(cfg.claude_settings_file),
    ]
    if system_prompt:
        args += ["--append-system-prompt", system_prompt]
    args += ["--resume", session_id] if resume else ["--session-id", session_id]
    if model or cfg.model:
        args += ["--model", model or cfg.model]
    return args


def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)
    else:
        proc.kill()


class _StreamState:
    def __init__(self, res: RunResult):
        self.res = res
        self.got_result = False

    def feed(self, ev: dict) -> None:
        res = self.res
        t = ev.get("type")
        if ev.get("session_id"):
            res.session_id = ev["session_id"]
        if t == "system" and ev.get("subtype") == "init":
            res.model = ev.get("model", "") or res.model
        elif t == "rate_limit_event":
            res.rate_limit = ev.get("rate_limit_info") or res.rate_limit
        elif t == "assistant":
            msg = ev.get("message") or {}
            if not self.got_result and isinstance(msg.get("usage"), dict):
                res.usage.add_message_usage(msg["usage"])
            for block in msg.get("content") or []:
                if block.get("type") == "text" and block.get("text", "").strip():
                    res.last_texts.append(block["text"].strip())
                    res.last_texts[:] = res.last_texts[-5:]
                elif block.get("type") == "tool_use":
                    res.tool_calls += 1
                    if block.get("name") == "TodoWrite":
                        todos = (block.get("input") or {}).get("todos")
                        if isinstance(todos, list):
                            res.todos = todos
        elif t == "result":
            self.got_result = True
            res.result_text = ev.get("result") or ""
            res.is_error = bool(ev.get("is_error"))
            res.num_turns = int(ev.get("num_turns") or 0)
            res.denials = ev.get("permission_denials") or []
            u = ev.get("usage")
            if isinstance(u, dict):  # số liệu cuối cùng chính xác hơn số cộng dồn
                res.usage = Usage(cost_usd=float(ev.get("total_cost_usd") or 0.0))
                res.usage.add_message_usage(u)
            else:
                res.usage.cost_usd = float(ev.get("total_cost_usd") or 0.0)


async def run_claude(
    cfg: Config,
    prompt: str,
    *,
    cwd: Path,
    session_id: str,
    resume: bool = False,
    system_prompt: str = "",
    time_limit_s: float,
    extra_env: dict[str, str] | None = None,
    log_file: Path | None = None,
    cancel_event: asyncio.Event | None = None,
    on_event: Callable[[dict], None] | None = None,
    model: str | None = None,
    persist_session: bool = True,
) -> RunResult:
    res = RunResult(session_id=session_id)
    state = _StreamState(res)
    args = build_args(cfg, session_id=session_id, resume=resume, system_prompt=system_prompt, model=model)
    if not persist_session:
        args.append("--no-session-persistence")
    env = dict(os.environ)
    env.update({"SOULER_DATA": str(cfg.data_dir), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    env.update(extra_env or {})
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

    started = time.monotonic()
    try:
        proc = await asyncio.create_subprocess_exec(
            *args, cwd=str(cwd), env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            creationflags=creationflags, limit=16 * 1024 * 1024,
        )
    except (OSError, RuntimeError) as e:
        res.error = f"Không chạy được Claude Code: {e}"
        return res

    log = open(log_file, "a", encoding="utf-8") if log_file else None  # noqa: SIM115
    stderr_buf: list[bytes] = []

    async def feed_stdin() -> None:
        assert proc.stdin
        proc.stdin.write(prompt.encode("utf-8"))
        await proc.stdin.drain()
        proc.stdin.close()

    async def read_stdout() -> None:
        assert proc.stdout
        while True:
            line = await proc.stdout.readline()
            if not line:
                break
            text = line.decode("utf-8", errors="replace").strip()
            if not text:
                continue
            if log:
                log.write(text + "\n")
                log.flush()
            try:
                ev = json.loads(text)
            except ValueError:
                continue
            state.feed(ev)
            if on_event:
                try:
                    on_event(ev)
                except Exception:  # noqa: BLE001 - lỗi ở phần hiển thị không được làm hỏng task
                    pass

    async def read_stderr() -> None:
        assert proc.stderr
        data = await proc.stderr.read()
        stderr_buf.append(data)

    async def wait_cancel() -> None:
        if cancel_event is None:
            await asyncio.Event().wait()
        else:
            await cancel_event.wait()

    work = asyncio.gather(feed_stdin(), read_stdout(), read_stderr(), proc.wait())
    canceller = asyncio.ensure_future(wait_cancel())
    try:
        done, _ = await asyncio.wait({work, canceller}, timeout=time_limit_s,
                                     return_when=asyncio.FIRST_COMPLETED)
        if work in done:
            work.result()
            res.status = COMPLETED if state.got_result else ERROR
            if not state.got_result:
                err = b"".join(stderr_buf).decode("utf-8", errors="replace").strip()
                res.error = err[-1500:] or f"Claude Code thoát với mã {proc.returncode} mà không có kết quả."
        else:
            res.status = CANCELLED if canceller in done else TIMEOUT
            _kill_tree(proc)
            try:
                await asyncio.wait_for(work, timeout=20)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                pass
    finally:
        canceller.cancel()
        if not work.done():
            work.cancel()
        _kill_tree(proc)
        if log:
            log.close()
        res.duration_s = time.monotonic() - started
    return res
