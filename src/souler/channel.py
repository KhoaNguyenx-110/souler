"""Kênh trả lời của Souler.

Bình thường Souler nói chuyện với chủ qua Telegram (`Souler.notify`). Khi một yêu cầu đến từ app trên máy
(cổng nội bộ), mọi tin Souler định gửi trong lúc xử lý yêu cầu đó được gom vào một `AppSink` và trả về cho app,
không gửi Telegram. Nhờ vậy app dùng lại nguyên các luồng sẵn có (hỏi đáp, đề xuất deadline Lưu / Sửa / Bỏ...).

Dùng contextvars nên việc chạy nền (`Souler._spawn`) tạo ra trong lúc xử lý cũng ghi vào đúng sink, và app chờ
các việc đó xong rồi mới trả lời.
"""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Iterator


@dataclass
class AppSink:
    messages: list[dict] = field(default_factory=list)
    tasks: list[asyncio.Task] = field(default_factory=list)

    def add(self, text: str, by: str, markup: dict | None, card: dict | None) -> int:
        self.messages.append({"text": text, "by": by, "buttons": flatten_buttons(markup), "card": card})
        return -len(self.messages)  # số âm: không phải message_id Telegram thật


_current: ContextVar[AppSink | None] = ContextVar("souler_app_sink", default=None)


def current() -> AppSink | None:
    return _current.get()


@contextmanager
def collecting() -> Iterator[AppSink]:
    sink = AppSink()
    token = _current.set(sink)
    try:
        yield sink
    finally:
        _current.reset(token)


async def drain(sink: AppSink) -> None:
    """Chờ mọi việc chạy nền sinh ra trong lúc xử lý yêu cầu (kể cả việc do chúng sinh ra tiếp)."""
    while True:
        pending = [t for t in sink.tasks if not t.done()]
        if not pending:
            return
        await asyncio.gather(*pending, return_exceptions=True)


def flatten_buttons(markup: dict | None) -> list[dict]:
    if not markup:
        return []
    out = []
    for row in markup.get("inline_keyboard") or []:
        for b in row:
            if b.get("callback_data"):
                out.append({"label": str(b.get("text", "")), "data": str(b["callback_data"])})
    return out
