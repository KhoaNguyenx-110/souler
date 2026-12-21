"""Client tối giản cho Telegram Bot API (long polling, không cần mở cổng mạng)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

log = logging.getLogger("souler.telegram")

MAX_LEN = 4000  # Telegram giới hạn 4096 ký tự mỗi tin
MAX_DOWNLOAD = 20 * 1024 * 1024  # bot tải về được tối đa 20 MB
MAX_UPLOAD = 50 * 1024 * 1024    # bot gửi đi được tối đa 50 MB


def split_text(text: str, limit: int = MAX_LEN) -> list[str]:
    text = text or "(trống)"
    chunks = []
    while len(text) > limit:
        cut = text.rfind("\n", 0, limit)
        if cut < limit // 2:
            cut = limit
        chunks.append(text[:cut])
        text = text[cut:].lstrip("\n")
    chunks.append(text)
    return chunks


def buttons(*rows: list[tuple[str, str]]) -> dict:
    """buttons([("Đồng ý", "ap:x:y"), ("Từ chối", "ap:x:n")]) -> inline keyboard."""
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


class TelegramError(RuntimeError):
    pass


def send_now(token: str, chat_id: int, text: str, timeout: float = 4.0) -> bool:
    """Gửi một tin ĐỒNG BỘ, thời hạn ngắn: dùng lúc máy sắp tắt/ngủ (không chờ được vòng asyncio)."""
    try:
        r = httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       json={"chat_id": chat_id, "text": split_text(text)[0]}, timeout=timeout)
        return r.status_code == 200
    except httpx.HTTPError as e:
        log.warning("send_now: lỗi mạng %s", type(e).__name__)  # không ghi URL vì có token
        return False


class Telegram:
    def __init__(self, token: str, client: httpx.AsyncClient | None = None):
        if not token:
            raise TelegramError("Chưa có TELEGRAM_BOT_TOKEN trong secrets.env")
        self._base = f"https://api.telegram.org/bot{token}/"
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(70.0, connect=15.0))

    async def call(self, method: str, **params: Any) -> Any:
        try:
            r = await self._client.post(self._base + method, json={k: v for k, v in params.items() if v is not None})
        except httpx.HTTPError as e:
            # Không ghi URL ra log vì có chứa token.
            raise TelegramError(f"{method}: lỗi mạng {type(e).__name__}") from None
        data = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not data.get("ok"):
            raise TelegramError(f"{method}: {data.get('description') or r.status_code}")
        return data["result"]

    async def download(self, file_id: str, max_bytes: int) -> bytes:
        """Tải file chủ gửi (Bot API cho tải tối đa 20 MB: MAX_DOWNLOAD)."""
        info = await self.call("getFile", file_id=file_id)
        if int(info.get("file_size") or 0) > max_bytes:
            raise TelegramError("getFile: file quá lớn")
        try:
            r = await self._client.get(self._base.replace("/bot", "/file/bot", 1) + info["file_path"])
        except httpx.HTTPError as e:
            raise TelegramError(f"download: lỗi mạng {type(e).__name__}") from None
        if r.status_code != 200 or len(r.content) > max_bytes:
            raise TelegramError(f"download: {r.status_code}")
        return r.content

    async def send_document(self, chat_id: int, filename: str, data: bytes, caption: str = "") -> None:
        """Gửi một file (Bot API cho gửi tối đa 50 MB)."""
        try:
            r = await self._client.post(
                self._base + "sendDocument", data={"chat_id": str(chat_id), "caption": caption[:1024]},
                files={"document": (filename, data, "application/octet-stream")},
                timeout=httpx.Timeout(300.0, connect=15.0))
        except httpx.HTTPError as e:
            raise TelegramError(f"sendDocument: lỗi mạng {type(e).__name__}") from None
        body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
        if not body.get("ok"):
            raise TelegramError(f"sendDocument: {body.get('description') or r.status_code}")

    async def get_me(self) -> dict:
        return await self.call("getMe")

    async def get_updates(self, offset: int | None, timeout: int = 50) -> list[dict]:
        return await self.call("getUpdates", offset=offset, timeout=timeout,
                               allowed_updates=["message", "callback_query"])

    async def send(self, chat_id: int, text: str, reply_markup: dict | None = None) -> int | None:
        """Gửi tin (tự chia nhỏ nếu dài). Nút bấm gắn vào phần cuối. Trả về message_id cuối."""
        last = None
        chunks = split_text(text)
        for i, chunk in enumerate(chunks):
            markup = reply_markup if i == len(chunks) - 1 else None
            msg = await self.call("sendMessage", chat_id=chat_id, text=chunk, reply_markup=markup,
                                  disable_web_page_preview=True)
            last = msg.get("message_id")
        return last

    async def edit(self, chat_id: int, message_id: int, text: str) -> None:
        try:
            await self.call("editMessageText", chat_id=chat_id, message_id=message_id,
                            text=split_text(text)[0])
        except TelegramError as e:
            log.debug("edit failed: %s", e)

    async def answer_callback(self, callback_id: str, text: str = "") -> None:
        try:
            await self.call("answerCallbackQuery", callback_query_id=callback_id, text=text or None)
        except TelegramError as e:
            log.debug("answerCallbackQuery failed: %s", e)

    async def set_commands(self, commands: list[tuple[str, str]]) -> None:
        await self.call("setMyCommands", commands=[{"command": c, "description": d} for c, d in commands])

    async def close(self) -> None:
        await self._client.aclose()
