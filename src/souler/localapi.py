"""Cổng nội bộ cho app Souler trên máy (giai đoạn 7).

An toàn (chủ đã chốt):
- Chỉ nghe trên 127.0.0.1 (máy khác không vào được).
- Mỗi yêu cầu phải kèm `Authorization: Bearer <mã bí mật>`. Mã sinh mới mỗi lần Souler khởi động, ghi cùng số cổng
  vào `app-api.json` trong thư mục dữ liệu: chỉ tài khoản của chủ (và SYSTEM, Administrators) đọc được, tài khoản
  task `souler-agent` bị Windows chặn, nên Claude trong task không gọi được cổng để tự bấm "Lưu" hay đọc dữ liệu.
- Chặn yêu cầu có header Origin (trang web trong trình duyệt) và Host lạ (chống DNS rebinding).
App Electron đọc file này ở tiến trình chính rồi gọi cổng; giao diện (renderer) không bao giờ thấy mã.

Máy chủ HTTP/1.1 tối giản bằng asyncio (không thêm thư viện): mỗi kết nối một yêu cầu JSON rồi đóng.
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime
from typing import TYPE_CHECKING, Awaitable, Callable
from urllib.parse import parse_qs, urlsplit

from . import channel
from .appviews import AppViews, parse_day, validate_settings
from .config import set_config_values
from .timeplan import QuietHours

if TYPE_CHECKING:
    from .app import Souler

log = logging.getLogger("souler.api")

API_VERSION = 1
MAX_BODY = 256 * 1024
READ_TIMEOUT_S = 15
REASONS = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
           405: "Method Not Allowed", 413: "Payload Too Large", 500: "Internal Server Error"}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


Handler = Callable[[dict, dict], Awaitable[object]]


class LocalApi:
    def __init__(self, app: "Souler"):
        self.app = app
        self.cfg = app.cfg
        self.views = AppViews(app)
        self.token = secrets.token_urlsafe(32)
        self.port = 0
        self.server: asyncio.AbstractServer | None = None
        self.routes: list[tuple[str, re.Pattern, Handler]] = []
        r = self._route
        r("GET", r"/api/ping", self.ping)
        r("GET", r"/api/status", self.status)
        r("POST", r"/api/usage", self.usage)
        r("GET", r"/api/today", self.today)
        r("GET", r"/api/week", self.week)
        r("POST", r"/api/plan", self.plan_day)
        r("POST", r"/api/blocks/(?P<id>\d+)/(?P<action>done|missed)", self.block_action)
        r("GET", r"/api/deadlines", self.deadlines)
        r("POST", r"/api/deadlines/parse", self.deadline_parse)
        r("PATCH", r"/api/deadlines/(?P<id>\d+)", self.deadline_update)
        r("POST", r"/api/deadlines/(?P<id>\d+)/done", self.deadline_done)
        r("DELETE", r"/api/deadlines/(?P<id>\d+)", self.deadline_delete)
        r("GET", r"/api/chat", self.chat_history)
        r("POST", r"/api/chat", self.chat_send)
        r("POST", r"/api/chat/new", self.chat_new)
        r("GET", r"/api/chats/(?P<id>\d+)", self.chat_past)
        r("DELETE", r"/api/chats/(?P<id>\d+)", self.chat_delete)
        r("DELETE", r"/api/chats", self.chat_delete_all)
        r("POST", r"/api/callback", self.callback)
        r("GET", r"/api/settings", self.settings_get)
        r("PUT", r"/api/settings", self.settings_put)

    def _route(self, method: str, pattern: str, handler: Handler) -> None:
        self.routes.append((method, re.compile(pattern + r"/?"), handler))

    # ------------------------------------------------------------------ chạy máy chủ
    async def start(self) -> None:
        self.server = await asyncio.start_server(self._client, "127.0.0.1", self.cfg.app_api_port or 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self._write_file()
        log.info("Cổng nội bộ cho app: 127.0.0.1:%s", self.port)

    async def serve(self) -> None:
        await self.start()
        assert self.server is not None
        try:
            async with self.server:
                await self.server.serve_forever()
        finally:
            self.remove_file()

    def _write_file(self) -> None:
        data = {"port": self.port, "token": self.token, "pid": os.getpid(), "version": API_VERSION,
                "started": time.time()}
        path = self.cfg.api_file
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8")
        os.replace(tmp, path)  # kế thừa quyền của thư mục dữ liệu: tài khoản task không đọc được

    def remove_file(self) -> None:
        try:
            data = json.loads(self.cfg.api_file.read_text(encoding="utf-8"))
            if data.get("token") == self.token:
                self.cfg.api_file.unlink()
        except (OSError, ValueError):
            pass

    # ------------------------------------------------------------------ HTTP
    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        status, payload = 500, {"error": "Lỗi không rõ"}
        try:
            method, target, headers, body = await asyncio.wait_for(self._read(reader), READ_TIMEOUT_S)
            status, payload = await self.handle(method, target, headers, body)
        except ApiError as e:
            status, payload = e.status, {"error": e.message}
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, ValueError):
            status, payload = 400, {"error": "Yêu cầu không hợp lệ"}
        except Exception:  # noqa: BLE001 - một yêu cầu lỗi không được làm sập Souler
            log.exception("Cổng nội bộ lỗi")
            status, payload = 500, {"error": "Souler gặp lỗi khi xử lý (đã ghi vào nhật ký)."}
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        head = (f"HTTP/1.1 {status} {REASONS.get(status, 'Error')}\r\nContent-Type: application/json; charset=utf-8\r\n"
                f"Content-Length: {len(data)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n")
        try:
            writer.write(head.encode("ascii") + data)
            await writer.drain()
        except ConnectionError:
            pass
        finally:
            writer.close()

    @staticmethod
    async def _read(reader: asyncio.StreamReader) -> tuple[str, str, dict, bytes]:
        line = (await reader.readline()).decode("latin-1").strip()
        parts = line.split(" ")
        if len(parts) != 3 or not parts[2].startswith("HTTP/"):
            raise ValueError("bad request line")
        headers: dict[str, str] = {}
        for _ in range(100):
            h = await reader.readline()
            if h in (b"\r\n", b"\n", b""):
                break
            k, _, v = h.decode("latin-1").partition(":")
            headers[k.strip().lower()] = v.strip()
        n = int(headers.get("content-length", "0") or 0)
        if n < 0 or n > MAX_BODY:
            raise ApiError(413, "Nội dung quá lớn")
        body = await reader.readexactly(n) if n else b""
        return parts[0].upper(), parts[1], headers, body

    async def handle(self, method: str, target: str, headers: dict, body: bytes) -> tuple[int, object]:
        if "origin" in headers:
            raise ApiError(403, "Không nhận yêu cầu từ trình duyệt")
        if headers.get("host", "") not in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            raise ApiError(403, "Host không hợp lệ")
        auth = headers.get("authorization", "")
        if not hmac.compare_digest(auth.encode(), f"Bearer {self.token}".encode()):
            raise ApiError(401, "Thiếu hoặc sai mã bí mật")
        url = urlsplit(target)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        data: dict = {}
        if body:
            try:
                data = json.loads(body.decode("utf-8"))
            except ValueError:
                raise ApiError(400, "Nội dung không phải JSON") from None
            if not isinstance(data, dict):
                raise ApiError(400, "Nội dung phải là một đối tượng JSON")
        allowed = False
        for m, rx, handler in self.routes:
            match = rx.fullmatch(url.path)
            if not match:
                continue
            allowed = True
            if m != method:
                continue
            result = await handler({**query, **match.groupdict()}, data)
            return 200, result
        raise ApiError(405 if allowed else 404, "Không có đường này" if not allowed else "Sai phương thức")

    # ------------------------------------------------------------------ chạy một việc, gom tin trả về app
    async def _collect(self, coro_fn: Callable[[], Awaitable[object]]) -> list[dict]:
        with channel.collecting() as sink:
            await coro_fn()
            await channel.drain(sink)
        return sink.messages

    # ------------------------------------------------------------------ các đường
    async def ping(self, q, d):
        return {"ok": True, "version": API_VERSION}

    async def status(self, q, d):
        return self.views.status()

    async def usage(self, q, d):
        """Lấy hạn mức mới nhất (một câu Haiku siêu nhỏ). Bấm nhiều lần liền thì chỉ chạy một lần."""
        if not self.app.rate_refreshing:
            self.app.rate_refreshing = True
            try:
                run = await self.app.refresh_rate()
            finally:
                self.app.rate_refreshing = False
            if not run.rate_limit:
                raise ApiError(500, "Chưa lấy được hạn mức: " + (run.error or "Claude Code không gửi kèm.")[:200])
        return self.views.status()

    async def today(self, q, d):
        return self.views.today()

    async def week(self, q, d):
        return self.views.week(parse_day(q.get("start")))

    async def plan_day(self, q, d):
        day = parse_day(d.get("day")) or self.app.timetable.now().date()
        tt = self.app.timetable
        if d.get("replan"):
            return {"messages": await self._collect(lambda: tt.replan(day))}
        return {"messages": await self._collect(lambda: tt.show_or_plan(day))}

    async def block_action(self, q, d):
        action = "done" if q["action"] == "done" else "miss"
        return {"messages": await self._collect(lambda: self.app.dispatch_callback(f"bk:{action}:{q['id']}"))}

    async def deadlines(self, q, d):
        return self.views.deadlines(q.get("status", "active"))

    async def deadline_parse(self, q, d):
        text = str(d.get("text") or "").strip()
        if not text:
            raise ApiError(400, "Bạn nhập nội dung deadline nhé.")
        return {"messages": await self._collect(lambda: self.app.deadlines.command(text))}

    async def deadline_update(self, q, d):
        svc = self.app.deadlines
        title = " ".join(str(d.get("title") or "").split())
        if not title:
            raise ApiError(400, "Tên deadline không được để trống.")
        try:
            due = datetime.fromisoformat(str(d.get("due") or ""))
        except ValueError:
            raise ApiError(400, "Ngày giờ hạn không hợp lệ.") from None
        try:
            effort = max(0, int(d.get("effort_min") or 0))
        except (TypeError, ValueError):
            raise ApiError(400, "Thời gian cần làm phải là số phút.") from None
        checked, _, errors = validate_settings({"reminder_offsets": d.get("offsets")})
        if errors:
            raise ApiError(400, errors[0])
        dl = await svc.update_fields(int(q["id"]), title=title, due=due, notes=str(d.get("notes") or "").strip(),
                                     effort_min=effort, offsets=list(checked["reminder_offsets"]))
        if dl is None:
            raise ApiError(404, "Không thấy deadline đó (có thể đã xong hoặc đã xoá).")
        return {"deadline": self.views.deadline_info(dl, svc.clock())}

    async def deadline_done(self, q, d):
        return {"messages": await self._collect(lambda: self.app.deadlines.mark_done(int(q["id"])))}

    async def deadline_delete(self, q, d):
        return {"messages": await self._collect(lambda: self.app.deadlines.delete(int(q["id"])))}

    async def chat_history(self, q, d):
        try:
            limit = max(1, min(1000, int(q.get("limit", 400))))
        except ValueError:
            limit = 400
        return self.views.chat(limit)

    async def chat_send(self, q, d):
        text = str(d.get("text") or "").strip()
        if not text:
            raise ApiError(400, "Tin nhắn trống.")
        if len(text) > 8000:
            raise ApiError(400, "Tin nhắn dài quá (tối đa 8000 ký tự).")
        return {"messages": await self._collect(lambda: self.app.route(text))}

    async def chat_new(self, q, d):
        """Kết thúc cuộc đang mở; Telegram nhận dòng báo (gọi ngoài sink nên tin đi Telegram)."""
        from .app import NEW_CONV_FROM_APP

        started = await self.app.new_conversation("app")
        if started:
            await self.app.notify(NEW_CONV_FROM_APP)
        return {"started": started}

    async def chat_delete(self, q, d):
        cid = int(q["id"])
        c = self.app.store.conversation(cid)
        if not c:
            raise ApiError(404, "Không thấy cuộc trò chuyện đó.")
        if c["status"] != "closed":
            raise ApiError(400, "Cuộc đang mở không xoá được. Mở cuộc mới trước rồi xoá cuộc này.")
        n, freed = await self.app.memory.delete_conversations([cid])
        return {"deleted": n, "freed_bytes": freed}

    async def chat_delete_all(self, q, d):
        ids = [c["id"] for c in self.app.store.closed_conversations(10_000)]
        n, freed = await self.app.memory.delete_conversations(ids)
        return {"deleted": n, "freed_bytes": freed}

    async def chat_past(self, q, d):
        data = self.views.conversation(int(q["id"]))
        if data is None:
            raise ApiError(404, "Không thấy cuộc trò chuyện đó (có thể đã quá 30 ngày nên được dọn).")
        return data

    async def callback(self, q, d):
        data = str(d.get("data") or "")
        if not re.fullmatch(r"[a-z]{1,4}:[\w:.-]{1,80}", data):
            raise ApiError(400, "Nút không hợp lệ.")
        return {"messages": await self._collect(lambda: self.app.dispatch_callback(data))}

    async def settings_get(self, q, d):
        return self.views.settings()

    async def settings_put(self, q, d):
        changes = d.get("values")
        if not isinstance(changes, dict) or not changes:
            raise ApiError(400, "Không có gì để lưu.")
        values, toml, errors = validate_settings(changes)
        if errors:
            raise ApiError(400, "; ".join(errors))
        set_config_values(self.cfg, toml)
        for k, v in values.items():
            setattr(self.cfg, k, v)
        if "quiet_hours" in values or "quiet_shift_to" in values:
            self.app.deadlines.quiet = QuietHours.parse(self.cfg.quiet_hours, self.cfg.quiet_shift_to)
        if "keep_awake_on_ac" in values:
            self.app.power_check(announce=False)
        log.info("App đã đổi cài đặt: %s", ", ".join(sorted(values)))
        return self.views.settings()
