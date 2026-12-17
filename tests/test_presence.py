import asyncio
import sys
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from souler import presence
from souler.app import Souler
from souler.claude_runner import write_claude_settings
from souler.power import AwakeKeeper, PowerStatus, keep_awake
from souler.presence import AWAY, CANCELLED, LOGOFF, SHUTDOWN, SLEEP, SessionWatcher
from souler.store import QUEUED, WAIT_CONTINUE, Store
from souler.telegram import TelegramError
from test_app import FakeTelegram

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
NOW = datetime(2026, 12, 17, 8, 15, tzinfo=TZ)


# ---------------------------------------------------------------------- AwakeKeeper
def test_keeper_combines_reasons():
    calls = []
    k = AwakeKeeper(setter=calls.append)
    k.set("ac", True)
    with keep_awake(k):           # task xong không được tắt chế độ giữ thức của "ac"
        pass
    assert calls == [True] and k.active
    k.set("ac", False)
    assert calls == [True, False]
    with keep_awake(k):
        assert k.active
    assert calls == [True, False, True, False]
    k.set("ac", False)            # gọi lặp lại không gọi Windows thêm
    assert calls == [True, False, True, False]


# ---------------------------------------------------------------------- app
class Power:
    def __init__(self, ac=True, battery=80):
        self.st = PowerStatus(ac=ac, battery=battery)

    def __call__(self):
        return self.st


@pytest.fixture
def make_app(cfg):
    write_claude_settings(cfg)

    def make(logon=None, power=None, **kw):
        sent_now = []
        a = Souler(cfg, FakeTelegram(), Store(cfg.db_file), clock=lambda: NOW,
                   power_probe=power or Power(), logon_probe=lambda: logon,
                   keeper=AwakeKeeper(setter=lambda on: None),
                   sender_now=lambda text: sent_now.append(text) or True, **kw)
        a.sent_now = sent_now
        return a
    return make


def test_ready_text_after_boot(make_app):
    a = make_app(logon=NOW - timedelta(minutes=2))
    t = a.ready_text("start")
    assert t.startswith("✅ Souler đã sẵn sàng nhận task (08:15 Thứ Năm 17/12)")
    assert "Máy vừa bật (đăng nhập Windows lúc 08:13)" in t
    assert "Pin 80%, đang cắm sạc" in t
    assert "Không có task nào dở dang" in t
    assert "Không có deadline nào trong 24 giờ tới" in t


def test_ready_text_restart_unplugged_with_work(make_app):
    a = make_app(logon=(NOW - timedelta(hours=3)).astimezone(timezone.utc), power=Power(ac=False, battery=41))
    t1 = a.store.create("my-app", "x", "s1")
    a.store.update(t1, status=WAIT_CONTINUE)
    t2 = a.store.create("my-app", "y", "s2")
    a.store.update(t2, status=QUEUED)
    t = a.ready_text("start")
    assert "Souler vừa khởi động lại (máy đã bật từ 5:15 Thứ Năm 17/12)" in t
    assert "Pin 41%, CHƯA cắm sạc" in t and "Nhờ người nhà cắm sạc" in t
    assert f"#{t1.id} (my-app)" in t and f"hàng chờ, sẽ làm ngay: #{t2.id}" in t


def test_ready_text_deadline(make_app):
    a = make_app()
    a.store.add_deadline("Nộp báo cáo", (NOW + timedelta(hours=8)).isoformat(), "", ["5h"])
    a.store.add_deadline("Thi cuối kỳ", (NOW + timedelta(days=3)).isoformat(), "", ["1d"])  # ngoài 24 giờ
    t = a.ready_text("wake")
    assert "Máy vừa thức dậy sau khi ngủ" in t
    assert "Deadline 24 giờ tới: Nộp báo cáo (16:15 Thứ Năm 17/12" in t and "Thi cuối kỳ" not in t


def test_ready_text_desktop_without_battery(make_app):
    a = make_app(power=Power(ac=True, battery=None))
    assert "không có pin" in a.ready_text("start")


def test_announce_ready_retries_until_sent(make_app):
    a = make_app()
    real_send, fails = a.tg.send, {"n": 2}

    async def flaky(chat_id, text, markup=None):
        if fails["n"]:
            fails["n"] -= 1
            raise TelegramError("sendMessage: lỗi mạng ConnectError")
        return await real_send(chat_id, text, markup)
    a.tg.send = flaky
    asyncio.run(a.announce_ready("start", retry_delay=0.01))
    assert len(a.tg.sent) == 1 and "sẵn sàng nhận task" in a.tg.sent[0][1]


def test_power_check_keeps_awake_and_reports_changes(make_app):
    p = Power(ac=True, battery=90)
    calls = []
    a = make_app(power=p)
    a.keeper = AwakeKeeper(setter=calls.append)
    assert a.power_check(announce=False) is None and calls == [True]
    assert a.power_check() is None                       # không đổi gì, không báo
    p.st = PowerStatus(ac=False, battery=88)
    assert "Máy vừa rút sạc (pin 88%)" in a.power_check()
    assert calls == [True, False]
    p.st = PowerStatus(ac=True, battery=87)
    assert "Máy đã được cắm sạc" in a.power_check()
    assert calls == [True, False, True]


def test_power_check_unknown_status_keeps_awake(make_app):
    calls = []
    a = make_app(power=Power(ac=None, battery=None))
    a.keeper = AwakeKeeper(setter=calls.append)
    a.power_check()
    assert calls == [True]


def test_ending_messages(make_app):
    a = make_app()
    a.on_session_ending(SHUTDOWN)
    a.on_session_ending(SLEEP)
    a.on_session_ending(LOGOFF)
    assert "Máy đang tắt" in a.sent_now[0]
    assert "Máy sắp ngủ" in a.sent_now[1]
    assert "đăng xuất" in a.sent_now[2]
    assert "VẪN CHẠY" in a.ending_text(AWAY) and "không tắt nữa" in a.ending_text(CANCELLED)
    a.current = a.store.create("my-app", "x", "s")
    assert f"Task #{a.current.id} đang chạy sẽ bị dừng" in a.ending_text(SHUTDOWN)


# ---------------------------------------------------------------------- SessionWatcher
def test_watcher_shutdown_reported_at_query_once():
    ends = []
    w = SessionWatcher(on_ending=ends.append, on_resume=lambda: None)
    w.handle(presence.WM_QUERYENDSESSION, 0, 0)          # báo ngay lúc Windows hỏi
    w.handle(presence.WM_ENDSESSION, 1, 0)               # không báo lặp
    assert ends == [SHUTDOWN]


def test_watcher_shutdown_cancelled_then_logoff():
    ends = []
    w = SessionWatcher(on_ending=ends.append, on_resume=lambda: None)
    w.handle(presence.WM_QUERYENDSESSION, 0, 0)
    w.handle(presence.WM_ENDSESSION, 0, 0)               # chương trình khác chặn: báo huỷ
    w.handle(presence.WM_ENDSESSION, 1, presence.ENDSESSION_LOGOFF)  # không có QUERY trước vẫn báo
    assert ends == [SHUTDOWN, CANCELLED, LOGOFF]


def test_watcher_sleep_resume_and_away_mode():
    ends, resumes = [], []
    w = SessionWatcher(on_ending=ends.append, on_resume=lambda: resumes.append(1), resume_debounce_s=60)
    w.handle(presence.WM_POWERBROADCAST, presence.PBT_APMSUSPEND, 0)
    w.handle(presence.WM_POWERBROADCAST, presence.PBT_APMSUSPEND, 0)   # lặp: chỉ báo 1 lần
    w.handle(presence.WM_POWERBROADCAST, presence.PBT_APMRESUMEAUTOMATIC, 0)
    w.handle(presence.WM_POWERBROADCAST, presence.PBT_APMRESUMEAUTOMATIC, 0)  # trong 60s: bỏ qua
    w.handle_setting(presence.GUID_SYSTEM_AWAYMODE, 0)   # giá trị ban đầu lúc đăng ký: không báo
    w.handle_setting(presence.GUID_SYSTEM_AWAYMODE.upper(), 1)
    w.handle_setting(presence.GUID_SYSTEM_AWAYMODE, 1)   # lặp: không báo
    w.handle_setting("00000000-0000-0000-0000-000000000000", 1)  # cài đặt khác: bỏ qua
    w.handle_setting(presence.GUID_SYSTEM_AWAYMODE, 0)
    w.handle_setting(presence.GUID_SYSTEM_AWAYMODE, 1)   # lần Away Mode sau: báo lại
    assert ends == [SLEEP, AWAY, AWAY]
    assert resumes == [1]


@pytest.mark.skipif(sys.platform != "win32", reason="cần Windows")
def test_watcher_real_window_receives_messages():
    import ctypes
    from ctypes import wintypes

    got = []
    done = threading.Event()

    def on_end(kind):
        got.append(kind)
        done.set()

    w = SessionWatcher(on_ending=on_end, on_resume=lambda: None)
    w.start()
    assert w.ready.wait(5) and w.hwnd
    send = ctypes.windll.user32.SendMessageW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send.restype = ctypes.c_ssize_t
    assert send(w.hwnd, presence.WM_QUERYENDSESSION, 0, 0) == 1   # Souler không chặn tắt máy
    assert done.wait(5) and got == [SHUTDOWN]
    done.clear()
    send(w.hwnd, presence.WM_ENDSESSION, 0, 0)          # huỷ tắt máy
    send(w.hwnd, presence.WM_POWERBROADCAST, presence.PBT_APMSUSPEND, 0)
    assert got == [SHUTDOWN, CANCELLED, SLEEP]
    w.stop()
    w.join(5)
    assert not w.is_alive()
