"""Dòng lệnh của Souler.

  souler init            tạo config.toml + secrets.env mẫu trong thư mục dữ liệu
  souler telegram-setup  gắn tài khoản Telegram của chủ (nhắn /start cho bot)
  souler google-setup    kết nối Google Calendar (mở trình duyệt một lần)
  souler test-mail       gửi thử một mail báo cáo
  souler doctor          kiểm tra mọi thứ đã sẵn sàng chưa
  souler run             chạy Souler
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import subprocess
import sys
from logging.handlers import RotatingFileHandler

from .config import Config, claude_command, load_config, set_config_value, write_templates


def _console_utf8() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            pass


def setup_logging(cfg: Config, verbose: bool = False) -> None:
    cfg.ensure_dirs()
    handlers: list[logging.Handler] = [
        RotatingFileHandler(cfg.logs_dir / "souler.log", maxBytes=2_000_000, backupCount=5, encoding="utf-8")]
    if sys.stderr and sys.stderr.isatty():
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if verbose else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)  # URL có token, không ghi ra log


class SingleInstance:
    """Chỉ cho một Souler chạy cùng lúc (hai bản cùng đọc Telegram sẽ giành tin của nhau)."""

    def __init__(self, cfg: Config):
        self.path = cfg.data_dir / "souler.lock"
        self.fh = None

    def __enter__(self):
        self.fh = open(self.path, "a+")  # noqa: SIM115
        try:
            if sys.platform == "win32":
                import msvcrt
                self.fh.seek(0)
                msvcrt.locking(self.fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("Souler đã đang chạy ở một cửa sổ/tiến trình khác.") from None
        return self

    def __exit__(self, *exc):
        if self.fh:
            self.fh.close()


# ---------------------------------------------------------------- lệnh
def cmd_init(cfg: Config, _args) -> int:
    created = write_templates(cfg.data_dir)
    for f in created:
        print(f"Đã tạo {f}")
    if not created:
        print(f"Cấu hình đã có sẵn trong {cfg.data_dir}")
    print("\nBước tiếp theo:\n"
          f"  1. Điền TELEGRAM_BOT_TOKEN (và Gmail) vào {cfg.secrets_file}\n"
          "  2. Chạy: souler telegram-setup\n"
          "  3. Chạy: souler doctor")
    return 0


async def _telegram_setup(cfg: Config) -> int:
    from .telegram import Telegram, TelegramError

    tg = Telegram(cfg.telegram_token)
    try:
        me = await tg.get_me()
        print(f"Bot: @{me.get('username')}. Mở Telegram, nhắn /start cho bot này (trong 5 phút).")
        offset = None
        deadline = asyncio.get_running_loop().time() + 300
        while asyncio.get_running_loop().time() < deadline:
            for u in await tg.get_updates(offset, timeout=25):
                offset = u["update_id"] + 1
                msg = u.get("message") or {}
                chat = msg.get("chat") or {}
                if chat.get("type") != "private":
                    continue
                who = " ".join(x for x in (chat.get("first_name"), chat.get("last_name")) if x)
                user = chat.get("username")
                print(f"\nNhận tin từ: {who} (@{user}), chat id {chat['id']}: {msg.get('text', '')!r}")
                if input("Đây có phải là bạn không? Gõ y để xác nhận: ").strip().lower() != "y":
                    print("Bỏ qua, chờ tin khác…")
                    continue
                set_config_value(cfg, "owner_chat_id", str(chat["id"]))
                await tg.get_updates(offset, timeout=0)  # đánh dấu đã đọc
                await tg.send(chat["id"], "Souler đã nhận ra bạn là chủ. Chỉ tài khoản này ra lệnh được.")
                print(f"Đã lưu owner_chat_id = {chat['id']} vào {cfg.config_file}")
                return 0
        print("Hết 5 phút mà chưa nhận được tin nào.")
        return 1
    except TelegramError as e:
        print(f"Lỗi Telegram: {e}")
        return 1
    finally:
        await tg.close()


def cmd_telegram_setup(cfg: Config, _args) -> int:
    if not cfg.telegram_token:
        print(f"Chưa có TELEGRAM_BOT_TOKEN trong {cfg.secrets_file}. Chạy `souler init` rồi điền token.")
        return 1
    if not cfg.config_file.exists():
        write_templates(cfg.data_dir)
    return asyncio.run(_telegram_setup(cfg))


def cmd_google_setup(cfg: Config, _args) -> int:
    from . import gcal

    if not cfg.google_client_file.exists():
        print(f"Chưa có {cfg.google_client_file}.\nTải file JSON của OAuth client (loại Desktop app) "
              "từ Google Cloud Console và lưu đúng tên đó.")
        return 1
    try:
        gcal.authorize(cfg)
        cal_id = gcal.GoogleCalendar(cfg).calendar_id()
    except Exception as e:  # noqa: BLE001
        print(f"Kết nối Google lỗi: {type(e).__name__}: {e}")
        return 1
    print("Đã kết nối Google Calendar và tạo lịch \"Souler\".")
    print(f"(calendar id: {cal_id[:12]}…). Mở app Google Calendar sẽ thấy lịch Souler.")
    return 0


def cmd_test_mail(cfg: Config, _args) -> int:
    from .mailer import send_mail

    try:
        send_mail(cfg, "[Souler] Mail thử", "Souler gửi được mail báo cáo rồi.")
    except Exception as e:  # noqa: BLE001
        print(f"Gửi mail lỗi: {type(e).__name__}: {e}")
        return 1
    print(f"Đã gửi mail thử tới {cfg.mail_recipient}")
    return 0


async def _check_telegram(cfg: Config) -> str:
    from .telegram import Telegram, TelegramError

    tg = Telegram(cfg.telegram_token)
    try:
        me = await tg.get_me()
        return f"bot @{me.get('username')}"
    except TelegramError as e:
        raise RuntimeError(str(e)) from None
    finally:
        await tg.close()


def cmd_doctor(cfg: Config, _args) -> int:
    ok = True

    def line(good: bool, label: str, detail: str = "") -> None:
        nonlocal ok
        ok &= good
        print(f"[{'OK' if good else '!!'}] {label}" + (f": {detail}" if detail else ""))

    line(cfg.data_dir.is_dir(), "Thư mục dữ liệu", str(cfg.data_dir))
    line(cfg.config_file.exists(), "config.toml", str(cfg.config_file))
    line(cfg.allowed_root.is_dir(), "Thư mục được phép", str(cfg.allowed_root))
    try:
        cmd = claude_command(cfg)
        v = subprocess.run(cmd + ["--version"], capture_output=True, text=True, timeout=60)
        line(v.returncode == 0, "Claude Code", (v.stdout or v.stderr).strip() + f" ({cmd[0]})")
    except Exception as e:  # noqa: BLE001
        line(False, "Claude Code", str(e))
    g = subprocess.run(["git", "--version"], capture_output=True, text=True)
    line(g.returncode == 0, "git", g.stdout.strip())
    if cfg.telegram_token:
        try:
            line(True, "Telegram", asyncio.run(_check_telegram(cfg)))
        except Exception as e:  # noqa: BLE001
            line(False, "Telegram", str(e))
    else:
        line(False, "Telegram", "chưa có TELEGRAM_BOT_TOKEN trong secrets.env")
    line(bool(cfg.owner_chat_id), "Chủ (owner_chat_id)",
         str(cfg.owner_chat_id) if cfg.owner_chat_id else "chưa gắn, chạy `souler telegram-setup`")
    line(cfg.mail_ready, "Gmail", cfg.mail_recipient if cfg.mail_ready else "chưa điền GMAIL_ADDRESS / GMAIL_APP_PASSWORD")
    from . import gcal
    if gcal.is_configured(cfg):
        try:
            gcal.GoogleCalendar(cfg).calendar_id()
            line(True, "Google Calendar", "đã kết nối, lịch \"Souler\" sẵn sàng")
        except Exception as e:  # noqa: BLE001
            line(False, "Google Calendar", str(e))
    elif cfg.google_client_file.exists():
        print("[--] Google Calendar (tuỳ chọn): đã có google-client.json, chạy `souler google-setup` để kết nối")
    else:
        print("[--] Google Calendar (tuỳ chọn): chưa kết nối, Souler nhắc deadline qua Telegram")
    print(f"Nhắc deadline trước: {', '.join(cfg.reminder_offsets)} · giờ yên tĩnh {cfg.quiet_hours} "
          f"· bản tin {cfg.brief_time} ({cfg.timezone})")
    print(f"\nGiới hạn mỗi lượt task: {cfg.task_limit_minutes:g} phút · chờ xin phép: {cfg.approval_wait_minutes:g} phút")
    print("Mọi thứ sẵn sàng." if ok else "Còn mục chưa xong (đánh dấu !!).")
    return 0 if ok else 1


def cmd_run(cfg: Config, args) -> int:
    from .app import Souler
    from .store import Store
    from .telegram import Telegram

    if not cfg.telegram_token or not cfg.owner_chat_id:
        print("Chưa cấu hình Telegram. Chạy `souler doctor` để xem còn thiếu gì.")
        return 1
    setup_logging(cfg, args.verbose)
    with SingleInstance(cfg):
        logging.getLogger("souler").info("Souler khởi động (dữ liệu: %s)", cfg.data_dir)
        app = Souler(cfg, Telegram(cfg.telegram_token), Store(cfg.db_file))
        try:
            asyncio.run(app.run())
        except KeyboardInterrupt:
            print("Đã dừng Souler.")
    return 0


def main(argv: list[str] | None = None) -> int:
    _console_utf8()
    p = argparse.ArgumentParser(prog="souler", description="Souler: trợ lý riêng tư dùng Claude Code")
    p.add_argument("--data", help="thư mục dữ liệu (mặc định D:\\Souler\\souler-data)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="tạo cấu hình mẫu")
    sub.add_parser("telegram-setup", help="gắn tài khoản Telegram của chủ")
    sub.add_parser("google-setup", help="kết nối Google Calendar (mở trình duyệt một lần)")
    sub.add_parser("test-mail", help="gửi thử mail")
    sub.add_parser("doctor", help="kiểm tra cấu hình")
    r = sub.add_parser("run", help="chạy Souler")
    r.add_argument("-v", "--verbose", action="store_true")
    args = p.parse_args(argv)
    if args.data:
        os.environ["SOULER_DATA"] = args.data  # để hook (tiến trình con) dùng cùng thư mục
    cfg = load_config()
    handler = {"init": cmd_init, "telegram-setup": cmd_telegram_setup, "google-setup": cmd_google_setup,
               "test-mail": cmd_test_mail,
               "doctor": cmd_doctor, "run": cmd_run}[args.cmd]
    return handler(cfg, args)


if __name__ == "__main__":
    sys.exit(main())
