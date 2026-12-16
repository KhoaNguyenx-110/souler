"""Google Calendar: Souler tạo và chỉ quản lý lịch riêng tên "Souler".

Quyền xin: calendar.app.created = tạo lịch phụ và sửa sự kiện TRÊN CÁC LỊCH DO APP TẠO,
không đọc/sửa được các lịch khác của chủ.
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Callable

import httpx

from .config import Config
from .store import DL_DONE, Deadline
from .timeplan import Reminder, fmt_dt

SCOPES = ["https://www.googleapis.com/auth/calendar.app.created"]
API = "https://www.googleapis.com/calendar/v3"
EVENT_LENGTH = timedelta(minutes=30)  # sự kiện kết thúc đúng giờ deadline
MAX_REMINDER_MIN = 40320              # Google cho tối đa 4 tuần


class GoogleError(RuntimeError):
    pass


def is_configured(cfg: Config) -> bool:
    return cfg.google_token_file.exists()


def authorize(cfg: Config) -> None:
    """Mở trình duyệt để chủ cấp quyền (chỉ làm một lần, ngay trên máy ở nhà)."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not cfg.google_client_file.exists():
        raise GoogleError(f"Chưa có {cfg.google_client_file}. Tải file JSON của OAuth client (Desktop app) về đó.")
    flow = InstalledAppFlow.from_client_secrets_file(str(cfg.google_client_file), SCOPES)
    creds = flow.run_local_server(
        host="localhost", port=0, open_browser=True, prompt="consent",
        authorization_prompt_message="Mở trình duyệt để cấp quyền Google Calendar cho Souler: {url}",
        success_message="Souler đã được cấp quyền Google Calendar. Bạn có thể đóng tab này.")
    cfg.google_token_file.write_text(creds.to_json(), encoding="utf-8")


def _default_token_provider(cfg: Config) -> Callable[[bool], str]:
    def get(force_refresh: bool = False) -> str:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials

        if not cfg.google_token_file.exists():
            raise GoogleError("Chưa kết nối Google Calendar (chạy `souler google-setup`).")
        creds = Credentials.from_authorized_user_file(str(cfg.google_token_file), SCOPES)
        if force_refresh or not creds.valid:
            if not creds.refresh_token:
                raise GoogleError("Quyền Google đã hết hạn, cần chạy lại `souler google-setup`.")
            try:
                creds.refresh(Request())
            except Exception as e:  # noqa: BLE001
                raise GoogleError(f"Làm mới quyền Google thất bại ({type(e).__name__}). "
                                  "Có thể cần chạy lại `souler google-setup`.") from None
            cfg.google_token_file.write_text(creds.to_json(), encoding="utf-8")
        return creds.token
    return get


class GoogleCalendar:
    def __init__(self, cfg: Config, *, token_provider: Callable[[bool], str] | None = None,
                 transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        self._token = token_provider or _default_token_provider(cfg)
        self.http = httpx.Client(timeout=30, transport=transport)

    # -------------------------------------------------------------- HTTP
    def _req(self, method: str, path: str, **kw) -> dict | None:
        for attempt in (0, 1):
            headers = {"Authorization": f"Bearer {self._token(attempt == 1)}"}
            try:
                r = self.http.request(method, API + path, headers=headers, **kw)
            except httpx.HTTPError as e:
                raise GoogleError(f"Lỗi mạng khi gọi Google Calendar: {type(e).__name__}") from None
            if r.status_code == 401 and attempt == 0:
                continue
            if r.status_code == 404:
                raise FileNotFoundError(path)
            if r.status_code >= 400:
                try:
                    msg = r.json().get("error", {}).get("message", r.text)
                except ValueError:
                    msg = r.text
                raise GoogleError(f"Google Calendar báo lỗi {r.status_code}: {msg[:300]}")
            return r.json() if r.content else None
        raise GoogleError("Google Calendar từ chối quyền truy cập.")

    # -------------------------------------------------------------- lịch "Souler"
    def _state(self) -> dict:
        try:
            return json.loads(self.cfg.google_state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def calendar_id(self, *, recreate: bool = False) -> str:
        st = self._state()
        if st.get("calendar_id") and not recreate:
            return st["calendar_id"]
        cal = self._req("POST", "/calendars", json={
            "summary": "Souler",
            "description": "Deadline và lịch do Souler quản lý.",
            "timeZone": self.cfg.timezone,
        })
        assert cal
        st["calendar_id"] = cal["id"]
        self.cfg.google_state_file.write_text(json.dumps(st), encoding="utf-8")
        return cal["id"]

    # -------------------------------------------------------------- sự kiện
    def event_body(self, dl: Deadline, reminders: list[Reminder]) -> dict:
        due = dl.due_dt
        start = due - EVENT_LENGTH
        done = dl.status == DL_DONE
        overrides = []
        if not done:
            for r in reminders:
                minutes = int((start - r.at).total_seconds() // 60)
                if 0 <= minutes <= MAX_REMINDER_MIN:
                    overrides.append({"method": "popup", "minutes": minutes})
        desc = [f"Hạn chót: {fmt_dt(due, with_year=True)}"]
        if dl.notes:
            desc.append(dl.notes)
        desc.append(f"(Souler deadline #{dl.id})")
        return {
            "summary": ("✅ " if done else "⏰ ") + dl.title,
            "description": "\n".join(desc),
            "start": {"dateTime": start.isoformat(), "timeZone": self.cfg.timezone},
            "end": {"dateTime": due.isoformat(), "timeZone": self.cfg.timezone},
            "reminders": {"useDefault": False, "overrides": overrides[:5]},
        }

    def upsert(self, dl: Deadline, reminders: list[Reminder]) -> str:
        body = self.event_body(dl, reminders)
        for attempt in (0, 1):
            cal = self.calendar_id(recreate=attempt == 1)
            try:
                if dl.gcal_event_id:
                    try:
                        ev = self._req("PUT", f"/calendars/{cal}/events/{dl.gcal_event_id}", json=body)
                        return ev["id"] if ev else dl.gcal_event_id
                    except FileNotFoundError:
                        pass  # sự kiện bị xoá tay: tạo lại
                ev = self._req("POST", f"/calendars/{cal}/events", json=body)
                assert ev
                return ev["id"]
            except FileNotFoundError:
                continue  # lịch "Souler" bị xoá: tạo lại lịch rồi thử lần nữa
        raise GoogleError("Không tạo được sự kiện trên Google Calendar.")

    def delete(self, event_id: str) -> None:
        if not event_id:
            return
        try:
            self._req("DELETE", f"/calendars/{self.calendar_id()}/events/{event_id}")
        except FileNotFoundError:
            pass
