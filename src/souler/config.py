"""Cấu hình Souler.

Mọi thứ nằm trong thư mục dữ liệu (mặc định D:\\Souler\\souler-data), ngoài git:
  config.toml   thiết lập thường (không bí mật)
  secrets.env   token Telegram, App Password Gmail (bí mật)
"""

from __future__ import annotations

import os
import shutil
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_DATA_DIR = Path(r"D:\Souler\souler-data")

CONFIG_TEMPLATE = """\
# Cấu hình Souler. Bí mật (token, mật khẩu) để trong secrets.env, không để ở đây.

# Thư mục Souler được phép làm task code. Thư mục dữ liệu này luôn bị chặn.
allowed_root = 'D:\\Souler'

# Giới hạn cứng cho mỗi lượt chạy task (phút). Hết giờ: dừng, báo trạng thái + lượt dùng,
# chỉ chạy tiếp khi chủ bảo "tiếp tục".
task_limit_minutes = 30

# Chờ chủ trả lời "yes" cho việc rủi ro bao lâu (phút). Quá giờ: từ chối.
approval_wait_minutes = 15

# Giới hạn cho một câu hỏi đáp thường (phút).
chat_limit_minutes = 5

# Chat ID Telegram của chủ. Chạy `souler telegram-setup` để tự điền.
owner_chat_id = 0

# Địa chỉ nhận mail báo cáo (để trống = gửi về chính GMAIL_ADDRESS).
mail_to = ''

# Model cho task code (/task). 'opus' = Opus mới nhất mà Claude Code đang cài hỗ trợ.
model = 'opus'
# Model cho hỏi đáp và hiểu deadline (không sửa gì trên máy): nhẹ hơn, tiết kiệm lượt dùng.
chat_model = 'sonnet'

# Các dự án không được giao task (tên thư mục con của allowed_root).
blocked_projects = ['souler', 'souler-data', '.tools']

# Tài khoản Windows riêng chạy /task (quyền hạn chế). Để trống = chạy dưới tài khoản của chủ.
# `souler agent-setup` tự điền sau khi cài đặt và kiểm tra xong.
task_account = ''
""" + "\n" + """\
# --- Deadline & nhắc nhở ---
timezone = 'Asia/Ho_Chi_Minh'
# Nhắc trước deadline bao lâu (d = ngày, h = giờ, m = phút). Tối đa 5 mốc (giới hạn của Google Calendar).
reminder_offsets = ['4d', '2d', '1d', '5h']
# Giờ yên tĩnh: nhắc rơi vào khoảng này được dời SỚM về quiet_shift_to tối hôm trước. 'off' để tắt.
quiet_hours = '23:00-07:00'
quiet_shift_to = '22:30'
# Giờ gửi bản tin 24 giờ tới mỗi sáng.
brief_time = '07:00'

# --- Thời gian biểu ---
plan_time = '21:00'            # gửi lịch ngày mai để duyệt
travel_minutes = 30            # chừa đi lại trước và sau mỗi buổi học
block_max_minutes = 90         # mỗi khung làm việc dài tối đa
break_minutes = 15             # nghỉ tối thiểu giữa hai khung
daily_max_minutes = 240        # tối đa mỗi ngày (ngày sát hạn được vượt, có cảnh báo)
todo_daily_minutes = 60        # việc từ từ: tối đa một khung mỗi ngày
block_remind_minutes = 10      # nhắc trước mỗi khung

# --- Thông minh ---
weekly_report_weekday = 6      # 0 = Thứ Hai ... 6 = Chủ Nhật
weekly_report_time = '20:30'   # báo cáo tuần (xem bất cứ lúc nào: /tuan)
suggestions = true             # gợi ý chủ động (tối đa 2 lần/ngày, 08:00–20:30)

# --- Máy & app trên máy ---
keep_awake_on_ac = true        # cắm sạc thì giữ máy không tự ngủ
app_api = true                 # mở cổng nội bộ 127.0.0.1 cho app Souler trên máy (cần mã bí mật)
app_api_port = 0               # 0 = cổng ngẫu nhiên, ghi vào app-api.json trong thư mục dữ liệu
"""

SECRETS_TEMPLATE = """\
# Bí mật của Souler. File này nằm ngoài git, đừng chia sẻ.
TELEGRAM_BOT_TOKEN=
GMAIL_ADDRESS=
GMAIL_APP_PASSWORD=
"""


def norm(p: str | os.PathLike) -> str:
    """Đường dẫn tuyệt đối, chuẩn hoá chữ hoa/thường để so sánh trên Windows."""
    return os.path.normcase(os.path.abspath(os.fspath(p)))


def is_within(child: str | os.PathLike, parent: str | os.PathLike) -> bool:
    c, p = norm(child), norm(parent)
    return c == p or c.startswith(p.rstrip("\\/") + os.sep)


@dataclass
class Config:
    data_dir: Path = DEFAULT_DATA_DIR
    allowed_root: Path = Path(r"D:\Souler")
    task_limit_minutes: float = 30
    approval_wait_minutes: float = 15
    chat_limit_minutes: float = 5
    owner_chat_id: int = 0
    mail_to: str = ""
    model: str = "opus"        # task code
    chat_model: str = "sonnet"  # hỏi đáp, deadline
    blocked_projects: list[str] = field(default_factory=lambda: ["souler", "souler-data", ".tools"])
    task_account: str = ""  # tài khoản Windows riêng cho /task; trống = tài khoản của chủ
    telegram_token: str = ""
    gmail_address: str = ""
    gmail_app_password: str = ""
    timezone: str = "Asia/Ho_Chi_Minh"
    reminder_offsets: list[str] = field(default_factory=lambda: ["4d", "2d", "1d", "5h"])
    quiet_hours: str = "23:00-07:00"
    quiet_shift_to: str = "22:30"
    brief_time: str = "07:00"
    plan_time: str = "21:00"
    travel_minutes: int = 30
    block_max_minutes: int = 90
    break_minutes: int = 15
    daily_max_minutes: int = 240
    todo_daily_minutes: int = 60
    block_remind_minutes: int = 10
    weekly_report_weekday: int = 6   # Chủ Nhật
    weekly_report_time: str = "20:30"
    suggestions: bool = True
    keep_awake_on_ac: bool = True
    app_api: bool = True
    app_api_port: int = 0
    # Lệnh gọi Claude Code. Để None thì tự tìm claude.exe (test có thể thay bằng Claude giả).
    claude_cmd: list[str] | None = None

    @property
    def google_client_file(self) -> Path:
        return self.data_dir / "google-client.json"

    @property
    def google_token_file(self) -> Path:
        return self.data_dir / "google-token.json"

    @property
    def google_state_file(self) -> Path:
        return self.data_dir / "google-calendar.json"

    # -- đường dẫn dẫn xuất ------------------------------------------------
    @property
    def config_file(self) -> Path:
        return self.data_dir / "config.toml"

    @property
    def secrets_file(self) -> Path:
        return self.data_dir / "secrets.env"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def approvals_dir(self) -> Path:
        return self.data_dir / "approvals"

    @property
    def api_file(self) -> Path:
        """Cổng + mã bí mật của cổng nội bộ (chỉ chủ đọc được, vì nằm trong thư mục dữ liệu)."""
        return self.data_dir / "app-api.json"

    @property
    def db_file(self) -> Path:
        return self.data_dir / "souler.db"

    @property
    def claude_settings_file(self) -> Path:
        return self.data_dir / "claude-settings.json"

    @property
    def mail_recipient(self) -> str:
        return self.mail_to or self.gmail_address

    @property
    def mail_ready(self) -> bool:
        return bool(self.gmail_address and self.gmail_app_password and self.mail_recipient)

    def ensure_dirs(self) -> None:
        for d in (self.data_dir, self.logs_dir, self.approvals_dir):
            d.mkdir(parents=True, exist_ok=True)


def _read_env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip().strip('"').strip("'")
    return out


def data_dir_from_env() -> Path:
    return Path(os.environ.get("SOULER_DATA") or DEFAULT_DATA_DIR)


def load_config(data_dir: Path | None = None) -> Config:
    data_dir = Path(data_dir or data_dir_from_env())
    cfg = Config(data_dir=data_dir)
    if cfg.config_file.exists():
        raw = tomllib.loads(cfg.config_file.read_text(encoding="utf-8"))
        if "allowed_root" in raw:
            cfg.allowed_root = Path(raw["allowed_root"])
        for key in ("task_limit_minutes", "approval_wait_minutes", "chat_limit_minutes"):
            if key in raw:
                setattr(cfg, key, float(raw[key]))
        cfg.owner_chat_id = int(raw.get("owner_chat_id", 0) or 0)
        cfg.mail_to = str(raw.get("mail_to", "") or "")
        if "model" in raw:
            cfg.model = str(raw["model"] or "")
        if "chat_model" in raw:
            cfg.chat_model = str(raw["chat_model"] or "")
        if "blocked_projects" in raw:
            cfg.blocked_projects = [str(x) for x in raw["blocked_projects"]]
        cfg.task_account = str(raw.get("task_account", "") or "").strip()
        for key in ("timezone", "quiet_hours", "quiet_shift_to", "brief_time", "plan_time", "weekly_report_time"):
            if key in raw:
                setattr(cfg, key, str(raw[key]))
        for key in ("suggestions", "keep_awake_on_ac", "app_api"):
            if key in raw:
                setattr(cfg, key, bool(raw[key]))
        for key in ("travel_minutes", "block_max_minutes", "break_minutes", "daily_max_minutes",
                    "todo_daily_minutes", "block_remind_minutes", "weekly_report_weekday", "app_api_port"):
            if key in raw:
                setattr(cfg, key, int(raw[key]))
        if "reminder_offsets" in raw:
            cfg.reminder_offsets = [str(x) for x in raw["reminder_offsets"]][:5]
    env = _read_env(cfg.secrets_file)
    cfg.telegram_token = env.get("TELEGRAM_BOT_TOKEN", "")
    cfg.gmail_address = env.get("GMAIL_ADDRESS", "")
    cfg.gmail_app_password = env.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
    return cfg


def write_templates(data_dir: Path) -> list[Path]:
    """Tạo config.toml và secrets.env mẫu nếu chưa có. Trả về các file đã tạo."""
    data_dir.mkdir(parents=True, exist_ok=True)
    created = []
    for name, body in (("config.toml", CONFIG_TEMPLATE), ("secrets.env", SECRETS_TEMPLATE)):
        f = data_dir / name
        if not f.exists():
            f.write_text(body, encoding="utf-8")
            created.append(f)
    return created


def set_config_value(cfg: Config, key: str, value_toml: str) -> None:
    """Ghi đè một dòng `key = ...` trong config.toml (giữ nguyên các dòng khác)."""
    set_config_values(cfg, {key: value_toml})


def set_config_values(cfg: Config, values: dict[str, str]) -> None:
    """Ghi đè nhiều dòng `key = ...` một lần; giữ chú thích cuối dòng (`  # ...`) và các dòng khác.

    Giá trị là TOML đã viết sẵn (ví dụ "'21:00'", "true", "['4d', '2d']") và không chứa dấu #.
    """
    path = cfg.config_file
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left = dict(values)
    for i, line in enumerate(lines):
        if line.lstrip().startswith("#") or "=" not in line:
            continue
        key = line.split("=", 1)[0].strip()
        if key not in left:
            continue
        value = left.pop(key)
        rest = line.split("=", 1)[1]
        comment = ""
        hash_at = rest.find("#")
        if hash_at >= 0 and rest[:hash_at].count("'") % 2 == 0 and rest[:hash_at].count('"') % 2 == 0:
            comment = rest[hash_at:]
            pad = len(rest[:hash_at]) - len(rest[:hash_at].rstrip())
            body = f"{key} = {value}"
            width = len(line.split("=", 1)[0]) + 1 + len(rest[:hash_at].rstrip())  # giữ cột chú thích
            comment = " " * max(1, width + pad - len(body)) + comment
            lines[i] = body + comment
        else:
            lines[i] = f"{key} = {value}"
    for key, value in left.items():
        lines.append(f"{key} = {value}")
    tmp = path.with_suffix(".toml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def find_claude_exe() -> Path | None:
    """Tìm claude.exe thật (không đi qua claude.cmd để tránh lỗi chèn lệnh của cmd.exe)."""
    shim = shutil.which("claude")
    candidates: list[Path] = []
    if shim:
        base = Path(shim).parent
        candidates.append(base / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
        if shim.lower().endswith(".exe"):
            candidates.append(Path(shim))
    appdata = os.environ.get("APPDATA")
    if appdata:
        candidates.append(Path(appdata) / "npm" / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe")
    for c in candidates:
        if c.is_file():
            return c
    return None


def claude_command(cfg: Config) -> list[str]:
    if cfg.claude_cmd:
        return list(cfg.claude_cmd)
    exe = find_claude_exe()
    if not exe:
        raise RuntimeError("Không tìm thấy claude.exe. Hãy cài Claude Code và đăng nhập.")
    return [str(exe)]


def hook_python() -> str:
    """Python dùng để chạy hook: chính Python đang chạy Souler (trong .venv trên ổ D).

    Hook cần stdout, nên nếu Souler chạy ngầm bằng pythonw.exe thì đổi sang python.exe.
    """
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").is_file():
        exe = exe.parent / "python.exe"
    return str(exe)
