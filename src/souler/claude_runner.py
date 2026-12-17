"""Chạy Claude Code không giao diện (`claude -p`) với giới hạn thời gian cứng.

- Nội dung task đưa vào qua stdin, không đặt lên dòng lệnh.
- Đọc luồng stream-json để biết phiên, tiến độ, lượt dùng (token, giới hạn 5 giờ...).
- Hết giờ hoặc bị huỷ: giết cả cây tiến trình, vẫn trả về những gì đã thu được.
- as_agent=True: chạy dưới tài khoản task riêng (xem agent.py), bản claude.exe và settings riêng.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Config, claude_command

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
    from .agent import claude_settings
    cfg.ensure_dirs()
    cfg.claude_settings_file.write_text(json.dumps(claude_settings(cfg), indent=2), encoding="utf-8")
    return cfg.claude_settings_file


def build_args(cfg: Config, *, session_id: str, resume: bool, system_prompt: str,
               model: str | None = None, claude: list[str] | None = None,
               settings_file: Path | None = None) -> list[str]:
    args = (claude or claude_command(cfg)) + [
        "-p",
        "--output-format", "stream-json",
        "--verbose",
        "--permission-mode", "dontAsk",
        "--settings", str(settings_file or cfg.claude_settings_file),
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


class _LocalProc:
    """Tiến trình Claude dưới tài khoản của chủ (asyncio subprocess)."""

    def __init__(self, proc: asyncio.subprocess.Process):
        self.p = proc

    @property
    def returncode(self) -> int | None:
        return self.p.returncode

    async def send(self, data: bytes) -> None:
        assert self.p.stdin
        self.p.stdin.write(data)
        await self.p.stdin.drain()
        self.p.stdin.close()

    async def readline(self) -> bytes:
        assert self.p.stdout
        return await self.p.stdout.readline()

    async def read_err(self) -> bytes:
        assert self.p.stderr
        return await self.p.stderr.read()

    async def wait(self) -> int:
        return await self.p.wait()

    def kill(self) -> None:
        _kill_tree(self.p)

    def close(self) -> None:
        pass


class _AgentProc:
    """Tiến trình Claude dưới tài khoản task (winsec.LogonProcess), đọc pipe bằng luồng phụ."""

    def __init__(self, proc, loop: asyncio.AbstractEventLoop):
        self.p = proc
        self.loop = loop
        self.lines: asyncio.Queue[bytes] = asyncio.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _put(self, line: bytes) -> None:
        try:
            self.loop.call_soon_threadsafe(self.lines.put_nowait, line)
        except RuntimeError:  # vòng lặp đã đóng
            pass

    def _pump(self) -> None:
        try:
            for line in self.p.stdout:
                self._put(line)
        except (OSError, ValueError):
            pass
        finally:
            self._put(b"")

    @property
    def returncode(self) -> int | None:
        return self.p.returncode

    def _write(self, data: bytes) -> None:
        try:
            self.p.stdin.write(data)
        finally:
            self.p.stdin.close()

    async def send(self, data: bytes) -> None:
        await asyncio.to_thread(self._write, data)

    async def readline(self) -> bytes:
        return await self.lines.get()

    async def read_err(self) -> bytes:
        try:
            return await asyncio.to_thread(self.p.stderr.read)
        except (OSError, ValueError):
            return b""

    async def wait(self) -> int:
        return await asyncio.to_thread(self.p.wait)

    def kill(self) -> None:
        self.p.kill()

    def close(self) -> None:
        self.p.kill()
        self.p.close()


async def _start_local(args: list[str], cwd: Path, extra_env: dict[str, str], data_dir: Path) -> _LocalProc:
    env = dict(os.environ)
    env.update({"SOULER_DATA": str(data_dir), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"})
    env.update(extra_env)
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=str(cwd), env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        creationflags=creationflags, limit=16 * 1024 * 1024,
    )
    return _LocalProc(proc)


async def _start_agent(cfg: Config, args: list[str], cwd: Path, extra_env: dict[str, str]) -> _AgentProc:
    from .agent import AgentLauncher
    launcher = AgentLauncher(cfg)
    proc = await asyncio.to_thread(launcher.spawn, args, cwd=cwd, extra_env=extra_env)
    return _AgentProc(proc, asyncio.get_running_loop())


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
    as_agent: bool = False,
) -> RunResult:
    res = RunResult(session_id=session_id)
    state = _StreamState(res)
    if as_agent:
        from .agent import Layout
        lay = Layout.of(cfg)
        args = build_args(cfg, session_id=session_id, resume=resume, system_prompt=system_prompt, model=model,
                          claude=[str(lay.claude_exe)], settings_file=lay.settings)
    else:
        args = build_args(cfg, session_id=session_id, resume=resume, system_prompt=system_prompt, model=model)
    if not persist_session:
        args.append("--no-session-persistence")

    started = time.monotonic()
    try:
        if as_agent:
            proc = await _start_agent(cfg, args, cwd, dict(extra_env or {}))
        else:
            proc = await _start_local(args, cwd, dict(extra_env or {}), cfg.data_dir)
    except (OSError, RuntimeError) as e:
        who = " dưới tài khoản task" if as_agent else ""
        res.error = f"Không chạy được Claude Code{who}: {e}"
        return res

    log = open(log_file, "a", encoding="utf-8") if log_file else None  # noqa: SIM115
    stderr_buf: list[bytes] = []

    async def feed_stdin() -> None:
        await proc.send(prompt.encode("utf-8"))

    async def read_stdout() -> None:
        while True:
            line = await proc.readline()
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
        stderr_buf.append(await proc.read_err())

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
            proc.kill()
            try:
                await asyncio.wait_for(work, timeout=20)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                pass
    finally:
        canceller.cancel()
        if not work.done():
            work.cancel()
        proc.kill()
        proc.close()
        if log:
            log.close()
        res.duration_s = time.monotonic() - started
    return res
