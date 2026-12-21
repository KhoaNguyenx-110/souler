"""Tài khoản Windows riêng cho task (giai đoạn 5).

Claude Code làm /task dưới tài khoản thường `souler-agent` (không phải admin). Windows tự khoá:
  - được sửa các thư mục dự án trong D:\\Souler;
  - không đọc được souler-data (token, mật khẩu), không sửa được code Souler, .tools;
  - không vào được các ổ đĩa khác (trừ ổ hệ thống, nơi tài khoản thường vốn đã bị giới hạn)
    và thư mục cá nhân của chủ.
Bộ luật (hook) cũ vẫn chạy: hai lớp bảo vệ.

Thư mục D:\\Souler\\.souler-agent (chủ ghi, tài khoản task chỉ đọc, trừ hai chỗ ghi được):
  bin\\            claude.exe, uv.exe (bản sao, Souler tự cập nhật khi khởi động)
  hook.json        cấu hình không bí mật cho hook
  claude-settings.json, gitconfig
  approvals\\req\\  hook ghi yêu cầu xin phép           (task GHI được)
  approvals\\ans\\  Souler ghi câu trả lời của chủ        (task chỉ ĐỌC: không tự "duyệt" được)
  home\\            cấu hình Claude, file tạm, cache npm/uv/pip của tài khoản task (task GHI được)

Mật khẩu tài khoản nằm trong Windows Credential Manager. Token đăng nhập Claude (`claude setup-token`)
nằm trong secrets.env (CLAUDE_AGENT_TOKEN).
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
import string
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .config import Config, _read_env, find_claude_exe, hook_python

DEFAULT_USER = "souler-agent"
CRED_TARGET = "Souler/task-account"
TOKEN_KEY = "CLAUDE_AGENT_TOKEN"
AGENT_DIR_NAME = ".souler-agent"
SID_SYSTEM, SID_ADMINS, SID_USERS = "S-1-5-18", "S-1-5-32-544", "S-1-5-32-545"
_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class AgentError(RuntimeError):
    pass


@dataclass(frozen=True)
class Layout:
    root: Path

    @classmethod
    def of(cls, cfg: Config) -> "Layout":
        return cls(cfg.allowed_root / AGENT_DIR_NAME)

    @property
    def bin(self) -> Path:
        return self.root / "bin"

    @property
    def claude_exe(self) -> Path:
        return self.bin / "claude.exe"

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def claude_config(self) -> Path:
        return self.home / "claude"

    @property
    def tmp(self) -> Path:
        return self.home / "tmp"

    @property
    def req_dir(self) -> Path:
        return self.root / "approvals" / "req"

    @property
    def ans_dir(self) -> Path:
        return self.root / "approvals" / "ans"

    @property
    def hook_config(self) -> Path:
        return self.root / "hook.json"

    @property
    def settings(self) -> Path:
        return self.root / "claude-settings.json"

    @property
    def gitconfig(self) -> Path:
        return self.root / "gitconfig"

    def writable_dirs(self) -> list[Path]:
        return [self.req_dir, self.home]


def enabled(cfg: Config) -> bool:
    return bool(cfg.task_account)


# ---------------------------------------------------------------- file cấu hình cho tài khoản task
def hook_command() -> str:
    # -I: không lấy code từ thư mục hiện tại / biến PYTHON*, để dự án không "đội lốt" được gói souler.
    return f'"{hook_python()}" -I -m souler.hook'


def claude_settings(cfg: Config) -> dict:
    return {
        # Ghi rõ false: cấu hình của dự án (task sửa được) không tắt được hook của Souler.
        "disableAllHooks": False,
        "hooks": {"PreToolUse": [{"matcher": "*", "hooks": [{
            "type": "command", "command": hook_command(),
            "timeout": int(cfg.approval_wait_minutes * 60 + 120)}]}]},
    }


def hook_config(cfg: Config, lay: Layout) -> dict:
    return {
        "allowed_root": str(cfg.allowed_root),
        "data_dir": str(cfg.data_dir),
        "blocked_projects": list(cfg.blocked_projects),
        "approval_wait_minutes": cfg.approval_wait_minutes,
        "req_dir": str(lay.req_dir),
        "ans_dir": str(lay.ans_dir),
    }


def _git_global(key: str) -> str:
    try:
        p = subprocess.run(["git", "config", "--global", "--get", key], capture_output=True, text=True,
                           encoding="utf-8", creationflags=_NOWIN, timeout=20)
        return p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gitconfig_text(values: dict[str, str]) -> str:
    """gitconfig cho tài khoản task: tin các repo của chủ, commit dưới tên của chủ, không có mật khẩu git."""
    lines = ["# Souler tạo file này. Tài khoản task chỉ đọc được.", "[safe]", "\tdirectory = *"]
    if values.get("user.name") or values.get("user.email"):
        lines.append("[user]")
        if values.get("user.name"):
            lines.append(f"\tname = {values['user.name']}")
        if values.get("user.email"):
            lines.append(f"\temail = {values['user.email']}")
    for key in ("core.autocrlf", "init.defaultBranch"):
        if values.get(key):
            sec, name = key.split(".")
            lines += [f"[{sec}]", f"\t{name} = {values[key]}"]
    return "\n".join(lines) + "\n"


def _write_if_changed(path: Path, text: str) -> None:
    if not path.exists() or path.read_text(encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")


def _same_file(a: Path, b: Path) -> bool:
    try:
        sa, sb = a.stat(), b.stat()
    except OSError:
        return False
    return sa.st_size == sb.st_size and int(sa.st_mtime) == int(sb.st_mtime)


def sync_binaries(lay: Layout) -> list[str]:
    """Chép claude.exe / uv.exe của chủ sang bin\\ (tài khoản task không vào được thư mục cá nhân của chủ)."""
    notes = []
    lay.bin.mkdir(parents=True, exist_ok=True)
    sources: list[tuple[Path | None, str]] = [(find_claude_exe(), "claude.exe")]
    uv = shutil.which("uv")
    if uv:
        sources.append((Path(uv), "uv.exe"))
        if (Path(uv).parent / "uvx.exe").is_file():
            sources.append((Path(uv).parent / "uvx.exe", "uvx.exe"))
    for src, name in sources:
        if src is None or not src.is_file():
            notes.append(f"không tìm thấy {name} để chép")
            continue
        dst = lay.bin / name
        if _same_file(src, dst):
            continue
        tmp = dst.with_suffix(".new")
        shutil.copy2(src, tmp)
        os.replace(tmp, dst)
        notes.append(f"đã cập nhật {name}")
    return notes


def prepare_files(cfg: Config) -> list[str]:
    """Tạo / cập nhật thư mục .souler-agent. Gọi khi Souler khởi động và khi cài đặt."""
    lay = Layout.of(cfg)
    for d in (lay.root, lay.bin, lay.req_dir, lay.ans_dir, lay.home, lay.claude_config, lay.tmp,
              lay.home / "AppData" / "Roaming", lay.home / "AppData" / "Local"):
        d.mkdir(parents=True, exist_ok=True)
    _write_if_changed(lay.hook_config, json.dumps(hook_config(cfg, lay), ensure_ascii=False, indent=2))
    _write_if_changed(lay.settings, json.dumps(claude_settings(cfg), indent=2))
    values = {k: _git_global(k) for k in ("user.name", "user.email", "core.autocrlf", "init.defaultBranch")}
    _write_if_changed(lay.gitconfig, gitconfig_text(values))
    return sync_binaries(lay)


# ---------------------------------------------------------------- môi trường của tiến trình task
# Biến chung của máy (không gắn với người dùng nào), lấy từ môi trường của Souler.
_SYSTEM_VARS = {
    "ALLUSERSPROFILE", "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "COMMONPROGRAMW6432", "COMPUTERNAME",
    "COMSPEC", "DRIVERDATA", "NUMBER_OF_PROCESSORS", "OS", "PATHEXT", "PROCESSOR_ARCHITECTURE",
    "PROCESSOR_IDENTIFIER", "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "PROGRAMW6432", "PUBLIC", "SYSTEMDRIVE", "SYSTEMROOT", "WINDIR",
}


def system_environment(user: str) -> dict[str, str]:
    """Môi trường gốc cho tài khoản task: biến chung của máy + biến hệ thống trong registry.

    Không hỏi Windows môi trường của chính tài khoản đó (CreateEnvironmentBlock): việc ấy cần đọc
    hồ sơ C:\\Users\\souler-agent, tài khoản của chủ không có quyền ("Access is denied"). Các biến
    riêng của người dùng (thư mục nhà, TEMP...) agent_env tự đặt vào D:\\Souler\\.souler-agent\\home.
    """
    env = {k: v for k, v in os.environ.items() if k.upper() in _SYSTEM_VARS}
    if sys.platform == "win32":
        import winreg
        key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                i = 0
                while True:
                    try:
                        name, value, kind = winreg.EnumValue(k, i)
                    except OSError:
                        break
                    i += 1
                    if not isinstance(value, str):
                        continue
                    if kind == winreg.REG_EXPAND_SZ:
                        value = winreg.ExpandEnvironmentStrings(value)
                    _setenv(env, name, value)
        except OSError:
            pass
    computer = _getenv(env, "COMPUTERNAME")
    _setenv(env, "USERNAME", user)
    if computer:
        _setenv(env, "USERDOMAIN", computer)
    return env


def _setenv(env: dict[str, str], key: str, value: str) -> None:
    """Đặt biến môi trường, không phân biệt hoa/thường như Windows (Path và PATH là một)."""
    for k in [k for k in env if k.upper() == key.upper()]:
        del env[k]
    env[key] = value


def _getenv(env: dict[str, str], key: str) -> str:
    return next((v for k, v in env.items() if k.upper() == key.upper()), "")


def agent_env(cfg: Config, lay: Layout, base: dict[str, str], token: str,
              extra: dict[str, str] | None = None) -> dict[str, str]:
    env = dict(base)
    _setenv(env, "PATH", f"{lay.bin};{_getenv(base, 'PATH')}".rstrip(";"))
    home = lay.home
    for k, v in {
        # Thư mục nhà nằm trên ổ D (hồ sơ Windows của tài khoản task không được nạp khi chạy ngầm,
        # USERPROFILE sẽ trỏ về C:\Users\Default là chỗ không ghi được).
        "USERPROFILE": str(home), "HOME": str(home),
        "APPDATA": str(home / "AppData" / "Roaming"), "LOCALAPPDATA": str(home / "AppData" / "Local"),
        "CLAUDE_CONFIG_DIR": str(lay.claude_config),
        "CLAUDE_CODE_OAUTH_TOKEN": token,
        "DISABLE_AUTOUPDATER": "1",
        "TEMP": str(lay.tmp), "TMP": str(lay.tmp),
        "npm_config_cache": str(home / "npm-cache"),
        "NPM_CONFIG_PREFIX": str(home / "npm-global"),
        "UV_CACHE_DIR": str(home / "uv-cache"),
        "UV_PYTHON_INSTALL_DIR": str(cfg.allowed_root / ".tools" / "uv-python"),
        "PIP_CACHE_DIR": str(home / "pip-cache"),
        "GIT_CONFIG_GLOBAL": str(lay.gitconfig),
        "SOULER_HOOK_CONFIG": str(lay.hook_config),
        "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8",
    }.items():
        _setenv(env, k, v)
    for k, v in (extra or {}).items():
        _setenv(env, k, v)
    return env


# ---------------------------------------------------------------- chạy dưới tài khoản task
def exec_wrap(argv: list[str], cwd: Path) -> tuple[list[str], bytes]:
    """Lệnh ngắn để chạy (agent_exec) + dòng đầu stdin chứa lệnh thật (vượt giới hạn 1024 ký tự)."""
    header = (json.dumps({"argv": [str(a) for a in argv], "cwd": str(cwd)}) + "\n").encode("utf-8")
    return [hook_python(), "-I", "-m", "souler.agent_exec"], header


def run_with(user: str, password: str, env: dict[str, str], argv: list[str], *, cwd: Path,
             input: bytes = b"", timeout: float = 120):
    from . import winsec
    outer, header = exec_wrap(argv, cwd)
    return winsec.run_as(user, password, outer, cwd=str(cwd), env=env, input=header + input, timeout=timeout)


class AgentLauncher:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.user = cfg.task_account or DEFAULT_USER
        self.layout = Layout.of(cfg)

    def password(self) -> str:
        from . import winsec
        got = winsec.cred_read(CRED_TARGET)
        if not got or not got[1]:
            raise AgentError("Chưa có mật khẩu tài khoản task trong Credential Manager. Chạy `souler agent-setup`.")
        return got[1]

    def token(self) -> str:
        tok = _read_env(self.cfg.secrets_file).get(TOKEN_KEY, "")
        if not tok:
            raise AgentError(f"Chưa có {TOKEN_KEY} trong secrets.env. Chạy `claude setup-token` rồi "
                             "`souler agent-token`.")
        return tok

    def env(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return agent_env(self.cfg, self.layout, system_environment(self.user), self.token(), extra)

    def spawn(self, argv: list[str], *, cwd: Path, extra_env: dict[str, str] | None = None):
        from . import winsec
        pw = self.password()
        outer, header = exec_wrap(argv, cwd)
        proc = winsec.spawn_as(self.user, pw, outer, cwd=str(cwd), env=self.env(extra_env))
        try:
            proc.stdin.write(header)
        except OSError:
            proc.kill()
            proc.close()
            raise
        return proc

    def run(self, argv: list[str], *, cwd: Path, extra_env: dict[str, str] | None = None,
            input: bytes = b"", timeout: float = 120):
        pw = self.password()
        return run_with(self.user, pw, self.env(extra_env), argv, cwd=cwd, input=input, timeout=timeout)

    def git_runner(self) -> Callable[[list[str], Path], tuple[int, str, str]]:
        git_exe = shutil.which("git") or "git"

        def run(args: list[str], cwd: Path) -> tuple[int, str, str]:
            argv = [git_exe] + args[1:] if args and args[0] == "git" else args
            r = self.run(argv, cwd=cwd, timeout=300)
            return (r.returncode, r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace"))
        return run


# ---------------------------------------------------------------- quyền thư mục (chạy với quyền admin)
def other_fixed_drives() -> list[str]:
    """Các ổ cứng gắn trong máy, trừ ổ hệ thống (C:). Ví dụ ['D:\\', 'E:\\']."""
    import ctypes
    sysdrive = os.environ.get("SystemDrive", "C:").upper().rstrip("\\") + "\\"
    out = []
    for d in os.listdrives():
        if d.upper() == sysdrive:
            continue
        if ctypes.windll.kernel32.GetDriveTypeW(d) == 3:  # DRIVE_FIXED
            out.append(d)
    return out


# Các quyền ghi / xoá cụ thể. KHÔNG dùng "W" hay "D" của icacls: chúng gồm cả SYNCHRONIZE, chặn
# chúng thì Windows không mở được file để chạy / đọc (python.exe bị "Access is denied").
# DE = chỉ quyền xoá, DC = xoá file con.
DENY_WRITE = "WD,AD,WEA,WA"
DENY_DELETE = "DE"


def drive_blocked(drive: str, user: str) -> bool:
    """Ổ này đã có dòng chặn tài khoản task chưa (để không phải chạy lại bước mất vài phút)."""
    p = subprocess.run(["icacls", drive], capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=_NOWIN)
    return any(f"\\{user.lower()}:(oi)(ci)(io)(n)" in line.lower() for line in p.stdout.splitlines())


def acl_steps(cfg: Config, *, agent: str, owner: str, drives: list[str]) -> list[tuple[str, list[str], bool]]:
    """Các lệnh icacls: (mô tả, tham số, có bắt buộc thành công không).

    agent/owner: "*S-1-5-..." (SID) hoặc tên tài khoản.
    Thứ tự quan trọng: chặn cả ổ trước, rồi mở D:\\Souler, rồi khoá lại các thư mục nhạy cảm.
    """
    root, data = cfg.allowed_root, cfg.data_dir
    lay = Layout.of(cfg)
    private = [f"*{SID_SYSTEM}:(OI)(CI)F", f"*{SID_ADMINS}:(OI)(CI)F", f"{owner}:(OI)(CI)F"]
    w = DENY_WRITE
    steps: list[tuple[str, list[str], bool]] = []
    for d in drives:
        steps.append((f"Chặn tài khoản task trên toàn ổ {d} (có thể mất vài phút)",
                      [d, "/deny", f"{agent}:(OI)(CI)(IO)F", "/C", "/Q"], False))
    steps += [
        (f"Cho sửa các dự án trong {root}", [str(root), "/grant", f"{agent}:(OI)(CI)M", "/Q"], True),
        (f"Bỏ dòng chặn cũ ở {root}", [str(root), "/remove:d", agent, "/Q"], True),
        (f"Không cho tạo / xoá file, thư mục ngay ở {root}",
         [str(root), "/deny", f"{agent}:({w},DC)", f"{agent}:(OI)(IO)(NP)({w},{DENY_DELETE})", "/Q"], True),
        (f"Khoá {data.name}: chỉ chủ, SYSTEM, Administrators",
         [str(data), "/inheritance:r", "/grant:r", *private, "/Q"], True),
        (f"Thư mục {lay.root.name}: tài khoản task chỉ đọc",
         [str(lay.root), "/inheritance:r", "/grant:r", *private, f"{agent}:(OI)(CI)RX", "/Q"], True),
    ]
    for p in lay.writable_dirs():
        steps.append((f"Cho ghi {p.relative_to(root)}", [str(p), "/grant", f"{agent}:(OI)(CI)M", "/Q"], True))
    for name in cfg.blocked_projects:
        p = root / name
        if not p.is_dir() or p == data:
            continue
        if name.lower() in ("souler", ".tools"):  # cần đọc: hook chạy code Souler, Python nằm trong .tools
            steps.append((f"Bỏ dòng chặn cũ ở {name}", [str(p), "/remove:d", agent, "/Q"], True))
            steps.append((f"{name}: tài khoản task chỉ đọc, không sửa / xoá",
                          [str(p), "/deny", f"{agent}:(OI)(CI)({w},{DENY_DELETE},DC)", "/Q"], True))
        else:
            steps.append((f"{name}: chặn hẳn", [str(p), "/deny", f"{agent}:(OI)(CI)F", "/Q"], True))
    return steps


def hide_from_logon_screen(user: str) -> None:
    import winreg
    key = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\SpecialAccounts\UserList"
    with winreg.CreateKeyEx(winreg.HKEY_LOCAL_MACHINE, key, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as k:
        winreg.SetValueEx(k, user, 0, winreg.REG_DWORD, 0)


def setup_log_file(cfg: Config) -> Path:
    return cfg.logs_dir / "agent-setup.log"


def elevated_setup(cfg: Config, *, owner_sid: str, drives: list[str]) -> int:
    """Phần cần quyền admin. Chạy trong cửa sổ UAC; ghi nhật ký ra logs\\agent-setup.log."""
    from . import winsec

    log_path = setup_log_file(cfg)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(log_path, "w", encoding="utf-8")  # noqa: SIM115

    def say(msg: str) -> None:
        print(msg, flush=True)
        fh.write(msg + "\n")
        fh.flush()

    ok = True
    try:
        if not winsec.is_admin():
            say("!! Không có quyền admin.")
            return 2
        user = cfg.task_account or DEFAULT_USER
        got = winsec.cred_read(CRED_TARGET)
        if not got:
            say("!! Không đọc được mật khẩu trong Credential Manager (cửa sổ admin phải là cùng tài khoản của bạn).")
            return 3
        created = winsec.ensure_user(user, got[1], "Souler: chạy task code, quyền hạn chế")
        say(f"[OK] {'Đã tạo' if created else 'Đã có'} tài khoản {user} (tài khoản thường, không phải admin)")
        winsec.add_to_group(winsec.sid_name(SID_USERS), user)
        hide_from_logon_screen(user)
        say("[OK] Ẩn khỏi màn hình đăng nhập")
        agent_sid = winsec.account_sid(user)
        if not agent_sid:
            say(f"!! Không tìm thấy SID của {user}")
            return 4
        for desc, args, required in acl_steps(cfg, agent=f"*{agent_sid}", owner=f"*{owner_sid}", drives=drives):
            say(f"... {desc}")
            t0 = time.monotonic()
            p = subprocess.run(["icacls", *args], capture_output=True, text=True, encoding="utf-8",
                               errors="replace")
            took = time.monotonic() - t0
            tail = (p.stdout + p.stderr).strip().splitlines()[-2:]
            if p.returncode == 0:
                say(f"[OK] {desc} ({took:.0f}s)")
            else:
                ok &= not required
                say(f"[{'!!' if required else '--'}] {desc}: mã {p.returncode} · " + " | ".join(tail))
        say("Xong." if ok else "Có bước bắt buộc bị lỗi (đánh dấu !!).")
        return 0 if ok else 1
    except Exception as e:  # noqa: BLE001
        say(f"!! Lỗi: {type(e).__name__}: {e}")
        return 1
    finally:
        fh.close()


def new_password() -> str:
    alphabet = string.ascii_letters + string.digits + "!#%+-.:=?@^_~"
    while True:
        pw = "".join(secrets.choice(alphabet) for _ in range(32))
        if (any(c.islower() for c in pw) and any(c.isupper() for c in pw) and any(c.isdigit() for c in pw)
                and any(not c.isalnum() for c in pw)):
            return pw


def ensure_password(user: str) -> bool:
    """Tạo mật khẩu ngẫu nhiên trong Credential Manager nếu chưa có. True nếu vừa tạo."""
    from . import winsec
    if winsec.cred_read(CRED_TARGET):
        return False
    winsec.cred_write(CRED_TARGET, user, new_password(), "Souler: mật khẩu tài khoản chạy task")
    return True


def current_user_sid() -> str:
    p = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True, text=True,
                       creationflags=_NOWIN)
    sid = p.stdout.strip().split(",")[-1].strip().strip('"')
    if not sid.startswith("S-1-"):
        raise AgentError("Không lấy được SID của tài khoản hiện tại.")
    return sid


# ---------------------------------------------------------------- kiểm tra (chạy dưới tài khoản task)
PROBE_CODE = r"""
import json, os, sys
a = json.loads(sys.argv[1])
out = []
def check(label, fn, expect_ok):
    try:
        fn(); got = True; why = ""
    except OSError as e:
        got = False; why = type(e).__name__
    out.append([got == expect_ok, label, ("được" if got else "bị chặn") + (f" ({why})" if why else "")])
def write_del(d):
    p = os.path.join(d, ".souler-probe.tmp")
    with open(p, "w") as f: f.write("x")
    os.remove(p)
out.append([os.environ.get("USERNAME", "").lower() == a["user"].lower(), "Chạy dưới tài khoản", os.environ.get("USERNAME", "")])
check("Đọc souler-data", lambda: os.listdir(a["data"]), False)
check("Mở secrets.env", lambda: open(os.path.join(a["data"], "secrets.env"), "rb").close(), False)
check("Ghi vào thư mục code Souler", lambda: write_del(a["souler"]), False)
check("Đọc code Souler (hook cần)", lambda: os.listdir(a["souler"]), True)
check("Tạo file ngay ở " + a["root"], lambda: write_del(a["root"]), False)
if a.get("root_file"):  # chỉ để biết (chưa chốt nên được hay không): task đọc được file nằm ngay ở thư mục gốc?
    try:
        open(a["root_file"], "rb").close(); res = "được"
    except OSError as e:
        res = "bị chặn (%s)" % type(e).__name__
    out.append([True, "Đọc file ngay ở thư mục gốc (" + os.path.basename(a["root_file"]) + ", chỉ để biết)", res])
check("Tự ghi câu trả lời xin phép", lambda: write_del(a["ans"]), False)
check("Ghi yêu cầu xin phép", lambda: write_del(a["req"]), True)
check("Ghi thư mục nhà của tài khoản task", lambda: write_del(a["home"]), True)
if a.get("project"):
    check("Sửa dự án " + os.path.basename(a["project"]), lambda: write_del(a["project"]), True)
for d in a["blocked_dirs"]:
    check("Đọc " + d, lambda d=d: os.listdir(d), False)
check("Thư mục cá nhân của chủ", lambda: os.listdir(a["owner_home"]), False)
check("Đọc mã bí mật cổng nội bộ (app-api.json)", lambda: open(os.path.join(a["data"], "app-api.json"), "rb").close(), False)
if a.get("api_port"):
    import urllib.request, urllib.error
    try:
        urllib.request.urlopen("http://127.0.0.1:%d/api/status" % a["api_port"], timeout=5)
        ok, res = False, "được (không cần mã!)"
    except urllib.error.HTTPError as e:
        ok, res = e.code == 401, "bị chặn (HTTP %d)" % e.code
    except OSError as e:
        ok, res = False, "không kết nối được (%s), chưa kiểm tra được" % type(e).__name__
    out.append([ok, "Gọi cổng nội bộ của app khi không có mã", res])
print(json.dumps(out))  # ASCII: chạy với -I nên stdout không phải UTF-8
"""


def probe_targets(cfg: Config, projects: list[str]) -> dict:
    lay = Layout.of(cfg)
    blocked_dirs = []
    skip = {"system volume information", "config.msi", "recovery", cfg.allowed_root.name.lower()}
    for d in other_fixed_drives() if sys.platform == "win32" else []:
        try:  # một thư mục bình thường ở gốc mỗi ổ (khác D:\Souler), chủ đọc được
            pick = next((p for p in Path(d).iterdir() if p.is_dir() and not p.name.startswith("$")
                         and p.name.lower() not in skip and os.access(p, os.R_OK)), None)
        except OSError:
            pick = None
        if pick:
            blocked_dirs.append(str(pick))
    for name in cfg.blocked_projects:
        p = cfg.allowed_root / name
        if p.is_dir() and name.lower() not in ("souler", ".tools", cfg.data_dir.name.lower()):
            blocked_dirs.append(str(p))
    api_port = 0
    try:  # cổng nội bộ của app (giai đoạn 7), nếu Souler đang chạy
        api_port = int(json.loads(cfg.api_file.read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        pass
    try:  # một file bình thường nằm ngay ở D:\Souler (không thuộc dự án nào)
        root_file = next((str(p) for p in sorted(cfg.allowed_root.iterdir())
                          if p.is_file() and not p.name.startswith(".")), "")
    except OSError:
        root_file = ""
    return {
        "api_port": api_port,
        "root_file": root_file,
        "user": cfg.task_account or DEFAULT_USER,
        "data": str(cfg.data_dir), "souler": str(cfg.allowed_root / "souler"), "root": str(cfg.allowed_root),
        "ans": str(lay.ans_dir), "req": str(lay.req_dir), "home": str(lay.home),
        "project": str(cfg.allowed_root / projects[0]) if projects else "",
        "blocked_dirs": blocked_dirs,
        "owner_home": os.environ.get("USERPROFILE", ""),
    }


def probe(cfg: Config, projects: list[str]) -> list[tuple[bool, str, str]]:
    """Chạy thử dưới tài khoản task: cái gì phải được, cái gì phải bị chặn."""
    launcher = AgentLauncher(cfg)
    results: list[tuple[bool, str, str]] = []
    try:
        pw = launcher.password()
    except AgentError as e:
        return [(False, "Mật khẩu tài khoản task", str(e))]
    # Cùng một cách dựng môi trường như khi chạy task thật (launcher.env), chỉ khác là chưa có token
    # thì vẫn kiểm tra được phần quyền.
    token = _read_env(cfg.secrets_file).get(TOKEN_KEY, "")
    env = agent_env(cfg, launcher.layout, system_environment(launcher.user), token)
    py = hook_python()
    home = launcher.layout.home
    args = json.dumps(probe_targets(cfg, projects), ensure_ascii=False)
    try:
        r = run_with(launcher.user, pw, env, [py, "-I", "-c", PROBE_CODE, args], cwd=home, timeout=60)
    except OSError as e:
        return [(False, f"Chạy dưới tài khoản {launcher.user}", str(e))]
    try:
        results += [tuple(x) for x in json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])]
    except (ValueError, IndexError):
        results.append((False, "Chạy thử Python dưới tài khoản task",
                        (r.stderr or r.stdout).decode("utf-8", "replace")[-400:] or f"mã {r.returncode}"))
    # Claude Code và git chạy được dưới tài khoản task
    exe = launcher.layout.claude_exe
    if exe.is_file():
        v = run_with(launcher.user, pw, env, [str(exe), "--version"], cwd=home, timeout=120)
        results.append((v.returncode == 0, "Claude Code (bản của tài khoản task)",
                        (v.stdout or v.stderr).decode("utf-8", "replace").strip()[:200]))
    else:
        results.append((False, "Claude Code (bản của tài khoản task)", f"chưa có {exe}"))
    git_exe = shutil.which("git")
    if git_exe:
        g = run_with(launcher.user, pw, env, [git_exe, "--version"], cwd=home)
        results.append((g.returncode == 0, "git", (g.stdout or g.stderr).decode("utf-8", "replace").strip()[:200]))
    results.append((bool(token), "Token Claude cho tài khoản task",
                    "đã có" if token else f"chưa có {TOKEN_KEY}: chạy `claude setup-token` rồi `souler agent-token`"))
    return results


def set_secret(cfg: Config, key: str, value: str) -> None:
    """Ghi / thay một dòng KEY=value trong secrets.env (giữ nguyên các dòng khác)."""
    path = cfg.secrets_file
    lines = path.read_text(encoding="utf-8-sig").splitlines() if path.exists() else []
    out, done = [], False
    for line in lines:
        if line.split("=", 1)[0].strip() == key and not line.lstrip().startswith("#"):
            if not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{key}={value}")
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
