"""Các hàm Windows (ctypes) cho tài khoản task riêng.

- Credential Manager: cất / đọc mật khẩu tài khoản task (không nằm trong file nào).
- Chạy tiến trình dưới tài khoản khác (CreateProcessWithLogonW): nối stdin/stdout/stderr qua pipe,
  gói cả cây tiến trình vào một Job để dừng được (Souler không có quyền giết tiến trình của tài khoản khác).
- Xin quyền admin (UAC) để chạy bước cài đặt; tạo / đặt lại mật khẩu tài khoản Windows.

Chỉ dùng trên Windows. Import trên hệ khác vẫn được, nhưng gọi hàm sẽ lỗi.
"""

from __future__ import annotations

import ctypes
import msvcrt
import os
import subprocess
import sys
import threading
from ctypes import wintypes as w
from dataclasses import dataclass

if sys.platform != "win32":  # pragma: no cover
    raise ImportError("winsec chỉ dùng trên Windows")

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32", use_last_error=True)
netapi32 = ctypes.WinDLL("netapi32", use_last_error=True)

INFINITE = 0xFFFFFFFF
WAIT_OBJECT_0, WAIT_TIMEOUT = 0, 0x102
STILL_ACTIVE = 259


class WinError(OSError):
    pass


def _fail(what: str) -> WinError:
    code = ctypes.get_last_error()
    return WinError(code, f"{what}: {ctypes.FormatError(code).strip()} (mã {code})")


# ---------------------------------------------------------------- Credential Manager
class FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", w.DWORD), ("dwHighDateTime", w.DWORD)]


class CREDENTIALW(ctypes.Structure):
    _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR),
                ("LastWritten", FILETIME), ("CredentialBlobSize", w.DWORD),
                ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", w.DWORD),
                ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR),
                ("UserName", w.LPWSTR)]


CRED_TYPE_GENERIC = 1
CRED_PERSIST_LOCAL_MACHINE = 2
ERROR_NOT_FOUND = 1168

advapi32.CredWriteW.argtypes = [ctypes.POINTER(CREDENTIALW), w.DWORD]
advapi32.CredWriteW.restype = w.BOOL
advapi32.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIALW))]
advapi32.CredReadW.restype = w.BOOL
advapi32.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
advapi32.CredDeleteW.restype = w.BOOL
advapi32.CredFree.argtypes = [ctypes.c_void_p]
advapi32.CredFree.restype = None


def cred_write(target: str, username: str, secret: str, comment: str = "") -> None:
    blob = secret.encode("utf-16-le")
    buf = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    cred = CREDENTIALW()
    cred.Type = CRED_TYPE_GENERIC
    cred.TargetName = target
    cred.Comment = comment or None
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte))
    cred.Persist = CRED_PERSIST_LOCAL_MACHINE
    cred.UserName = username
    if not advapi32.CredWriteW(ctypes.byref(cred), 0):
        raise _fail("CredWrite")


def cred_read(target: str) -> tuple[str, str] | None:
    """(tên đăng nhập, mật khẩu) hoặc None nếu chưa có."""
    p = ctypes.POINTER(CREDENTIALW)()
    if not advapi32.CredReadW(target, CRED_TYPE_GENERIC, 0, ctypes.byref(p)):
        if ctypes.get_last_error() == ERROR_NOT_FOUND:
            return None
        raise _fail("CredRead")
    try:
        c = p.contents
        raw = ctypes.string_at(c.CredentialBlob, c.CredentialBlobSize)
        return (c.UserName or ""), raw.decode("utf-16-le")
    finally:
        advapi32.CredFree(p)


def cred_delete(target: str) -> bool:
    if advapi32.CredDeleteW(target, CRED_TYPE_GENERIC, 0):
        return True
    if ctypes.get_last_error() == ERROR_NOT_FOUND:
        return False
    raise _fail("CredDelete")


# ---------------------------------------------------------------- chạy tiến trình dưới tài khoản khác
class SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("nLength", w.DWORD), ("lpSecurityDescriptor", ctypes.c_void_p), ("bInheritHandle", w.BOOL)]


class STARTUPINFOW(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR), ("lpTitle", w.LPWSTR),
                ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD), ("dwYSize", w.DWORD),
                ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD), ("dwFillAttribute", w.DWORD),
                ("dwFlags", w.DWORD), ("wShowWindow", w.WORD), ("cbReserved2", w.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE),
                ("hStdError", w.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD), ("dwThreadId", w.DWORD)]


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("ReadOperationCount", "WriteOperationCount",
                                                   "OtherOperationCount", "ReadTransferCount",
                                                   "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", w.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", w.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", w.DWORD), ("SchedulingClass", w.DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


LOGON_WITH_PROFILE = 0x1
CREATE_SUSPENDED = 0x4
CREATE_NEW_CONSOLE = 0x10
CREATE_UNICODE_ENVIRONMENT = 0x400
STARTF_USESHOWWINDOW = 0x1
STARTF_USESTDHANDLES = 0x100
SW_HIDE = 0
HANDLE_FLAG_INHERIT = 0x1
JobObjectExtendedLimitInformation = 9
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000

kernel32.CreatePipe.argtypes = [ctypes.POINTER(w.HANDLE), ctypes.POINTER(w.HANDLE),
                                ctypes.POINTER(SECURITY_ATTRIBUTES), w.DWORD]
kernel32.CreatePipe.restype = w.BOOL
kernel32.SetHandleInformation.argtypes = [w.HANDLE, w.DWORD, w.DWORD]
kernel32.SetHandleInformation.restype = w.BOOL
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.CloseHandle.restype = w.BOOL
kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
kernel32.CreateJobObjectW.restype = w.HANDLE
kernel32.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
kernel32.SetInformationJobObject.restype = w.BOOL
kernel32.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
kernel32.AssignProcessToJobObject.restype = w.BOOL
kernel32.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
kernel32.TerminateJobObject.restype = w.BOOL
kernel32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
kernel32.TerminateProcess.restype = w.BOOL
kernel32.ResumeThread.argtypes = [w.HANDLE]
kernel32.ResumeThread.restype = w.DWORD
kernel32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
kernel32.WaitForSingleObject.restype = w.DWORD
kernel32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]
kernel32.GetExitCodeProcess.restype = w.BOOL
advapi32.CreateProcessWithLogonW.argtypes = [
    w.LPCWSTR, w.LPCWSTR, w.LPCWSTR, w.DWORD, w.LPCWSTR, w.LPWSTR, w.DWORD, ctypes.c_void_p, w.LPCWSTR,
    ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]
advapi32.CreateProcessWithLogonW.restype = w.BOOL


def _env_block(env: dict[str, str]) -> ctypes.Array:
    items = sorted(((k, v) for k, v in env.items() if k and "=" not in k and "\0" not in v),
                   key=lambda kv: kv[0].upper())
    text = "".join(f"{k}={v}\0" for k, v in items) + "\0"
    return ctypes.create_unicode_buffer(text, len(text))


def _pipe() -> tuple[int, int]:
    sa = SECURITY_ATTRIBUTES(ctypes.sizeof(SECURITY_ATTRIBUTES), None, True)
    r, wr = w.HANDLE(), w.HANDLE()
    if not kernel32.CreatePipe(ctypes.byref(r), ctypes.byref(wr), ctypes.byref(sa), 0):
        raise _fail("CreatePipe")
    return r.value, wr.value


def _no_inherit(h: int) -> None:
    if not kernel32.SetHandleInformation(h, HANDLE_FLAG_INHERIT, 0):
        raise _fail("SetHandleInformation")


class LogonProcess:
    """Một tiến trình chạy dưới tài khoản khác, cả cây tiến trình con nằm trong một Job."""

    def __init__(self, pid: int, hproc: int, job: int, stdin, stdout, stderr):
        self.pid = pid
        self._hproc = hproc
        self._job = job
        self.stdin = stdin    # file nhị phân để ghi (đóng = EOF cho tiến trình con)
        self.stdout = stdout  # file nhị phân để đọc
        self.stderr = stderr
        self.returncode: int | None = None
        self._lock = threading.Lock()

    def wait(self, timeout: float | None = None) -> int | None:
        """Chờ tiến trình chính thoát. Trả về mã thoát, hoặc None nếu hết thời gian chờ."""
        if self.returncode is not None:
            return self.returncode
        ms = INFINITE if timeout is None else max(0, int(timeout * 1000))
        r = kernel32.WaitForSingleObject(self._hproc, ms)
        if r == WAIT_TIMEOUT:
            return None
        if r != WAIT_OBJECT_0:
            raise _fail("WaitForSingleObject")
        code = w.DWORD()
        kernel32.GetExitCodeProcess(self._hproc, ctypes.byref(code))
        self.returncode = int(code.value)
        return self.returncode

    def kill(self) -> None:
        """Dừng cả cây tiến trình (claude.exe và mọi thứ nó mở: bash, node, git...)."""
        with self._lock:
            if self._job:
                kernel32.TerminateJobObject(self._job, 1)

    def close(self) -> None:
        """Giải phóng handle. Đóng Job cũng giết nốt tiến trình con còn sót (KILL_ON_JOB_CLOSE)."""
        with self._lock:
            for f in (self.stdin, self.stdout, self.stderr):
                try:
                    if f and not f.closed:
                        f.close()
                except OSError:
                    pass
            if self._job:
                kernel32.CloseHandle(self._job)
                self._job = 0
            if self._hproc:
                kernel32.CloseHandle(self._hproc)
                self._hproc = 0


def spawn_as(user: str, password: str, argv: list[str], *, cwd: str, env: dict[str, str]) -> LogonProcess:
    """Chạy `argv` dưới tài khoản `user`, stdin/stdout/stderr nối qua pipe, cửa sổ ẩn.

    argv[0] phải là đường dẫn tuyệt đối tới file .exe.
    """
    handles: list[int] = []

    def closing(h: int) -> int:
        handles.append(h)
        return h

    in_r, in_w = _pipe()
    out_r, out_w = _pipe()
    err_r, err_w = _pipe()
    child_ends = [in_r, out_w, err_w]
    parent_ends = [in_w, out_r, err_r]
    try:
        for h in parent_ends:
            _no_inherit(h)
        job = closing(kernel32.CreateJobObjectW(None, None))
        if not job:
            raise _fail("CreateJobObject")
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                                ctypes.byref(info), ctypes.sizeof(info)):
            raise _fail("SetInformationJobObject")

        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.dwFlags = STARTF_USESTDHANDLES | STARTF_USESHOWWINDOW
        si.wShowWindow = SW_HIDE
        si.hStdInput, si.hStdOutput, si.hStdError = in_r, out_w, err_w
        pi = PROCESS_INFORMATION()
        cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
        block = _env_block(env)
        flags = CREATE_UNICODE_ENVIRONMENT | CREATE_SUSPENDED | CREATE_NEW_CONSOLE
        if not advapi32.CreateProcessWithLogonW(user, ".", password, LOGON_WITH_PROFILE, argv[0], cmdline,
                                                flags, block, cwd, ctypes.byref(si), ctypes.byref(pi)):
            raise _fail(f"Chạy {os.path.basename(argv[0])} dưới tài khoản {user}")
        closing(pi.hThread)
        if not kernel32.AssignProcessToJobObject(job, pi.hProcess):
            err = _fail("AssignProcessToJobObject")
            kernel32.TerminateProcess(pi.hProcess, 1)
            kernel32.CloseHandle(pi.hProcess)
            raise err
        kernel32.ResumeThread(pi.hThread)
    except BaseException:
        for h in parent_ends + handles:
            kernel32.CloseHandle(h)
        raise
    finally:
        for h in child_ends:
            kernel32.CloseHandle(h)
    kernel32.CloseHandle(pi.hThread)
    stdin = os.fdopen(msvcrt.open_osfhandle(in_w, 0), "wb", buffering=0)
    stdout = os.fdopen(msvcrt.open_osfhandle(out_r, os.O_RDONLY), "rb")
    stderr = os.fdopen(msvcrt.open_osfhandle(err_r, os.O_RDONLY), "rb")
    return LogonProcess(int(pi.dwProcessId), pi.hProcess, job, stdin, stdout, stderr)


@dataclass
class Completed:
    returncode: int
    stdout: bytes
    stderr: bytes


def run_as(user: str, password: str, argv: list[str], *, cwd: str, env: dict[str, str],
           input: bytes = b"", timeout: float = 120) -> Completed:
    """Chạy một lệnh ngắn dưới tài khoản khác, chờ xong, trả về toàn bộ stdout/stderr."""
    proc = spawn_as(user, password, argv, cwd=cwd, env=env)
    out: list[bytes] = []
    err: list[bytes] = []
    readers = [threading.Thread(target=lambda: out.append(proc.stdout.read()), daemon=True),
               threading.Thread(target=lambda: err.append(proc.stderr.read()), daemon=True)]
    try:
        for t in readers:
            t.start()
        try:
            if input:
                proc.stdin.write(input)
        finally:
            proc.stdin.close()
        code = proc.wait(timeout)
        if code is None:
            proc.kill()
            proc.wait(10)
            code = -1
        proc.kill()  # tiến trình con còn sót giữ pipe thì đọc không bao giờ xong
        for t in readers:
            t.join(10)
        return Completed(code, b"".join(out), b"".join(err))
    finally:
        proc.close()


# ---------------------------------------------------------------- xin quyền admin (UAC)
class SHELLEXECUTEINFOW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("fMask", ctypes.c_ulong), ("hwnd", w.HWND), ("lpVerb", w.LPCWSTR),
                ("lpFile", w.LPCWSTR), ("lpParameters", w.LPCWSTR), ("lpDirectory", w.LPCWSTR),
                ("nShow", ctypes.c_int), ("hInstApp", w.HINSTANCE), ("lpIDList", ctypes.c_void_p),
                ("lpClass", w.LPCWSTR), ("hkeyClass", w.HKEY), ("dwHotKey", w.DWORD),
                ("hIconOrMonitor", w.HANDLE), ("hProcess", w.HANDLE)]


SEE_MASK_NOCLOSEPROCESS = 0x40
SW_SHOWNORMAL = 1
ERROR_CANCELLED = 1223
shell32.ShellExecuteExW.argtypes = [ctypes.POINTER(SHELLEXECUTEINFOW)]
shell32.ShellExecuteExW.restype = w.BOOL


def run_elevated(exe: str, args: list[str], cwd: str | None = None) -> int:
    """Chạy `exe args` với quyền admin (hiện hộp thoại UAC), chờ xong, trả về mã thoát.

    Người dùng bấm "No" trên UAC: trả về -1223.
    """
    sei = SHELLEXECUTEINFOW()
    sei.cbSize = ctypes.sizeof(SHELLEXECUTEINFOW)
    sei.fMask = SEE_MASK_NOCLOSEPROCESS
    sei.lpVerb = "runas"
    sei.lpFile = exe
    sei.lpParameters = subprocess.list2cmdline(args)
    sei.lpDirectory = cwd
    sei.nShow = SW_SHOWNORMAL
    if not shell32.ShellExecuteExW(ctypes.byref(sei)):
        if ctypes.get_last_error() == ERROR_CANCELLED:
            return -ERROR_CANCELLED
        raise _fail("ShellExecuteEx (runas)")
    try:
        kernel32.WaitForSingleObject(sei.hProcess, INFINITE)
        code = w.DWORD()
        kernel32.GetExitCodeProcess(sei.hProcess, ctypes.byref(code))
        return int(code.value)
    finally:
        kernel32.CloseHandle(sei.hProcess)


def is_admin() -> bool:
    try:
        return bool(shell32.IsUserAnAdmin())
    except OSError:
        return False


# ---------------------------------------------------------------- tài khoản Windows (cần quyền admin)
class USER_INFO_1(ctypes.Structure):
    _fields_ = [("usri1_name", w.LPWSTR), ("usri1_password", w.LPWSTR), ("usri1_password_age", w.DWORD),
                ("usri1_priv", w.DWORD), ("usri1_home_dir", w.LPWSTR), ("usri1_comment", w.LPWSTR),
                ("usri1_flags", w.DWORD), ("usri1_script_path", w.LPWSTR)]


class USER_INFO_1003(ctypes.Structure):
    _fields_ = [("usri1003_password", w.LPWSTR)]


class USER_INFO_1008(ctypes.Structure):
    _fields_ = [("usri1008_flags", w.DWORD)]


class LOCALGROUP_MEMBERS_INFO_3(ctypes.Structure):
    _fields_ = [("lgrmi3_domainandname", w.LPWSTR)]


USER_PRIV_USER = 1
UF_SCRIPT = 0x1
UF_PASSWD_CANT_CHANGE = 0x40
UF_DONT_EXPIRE_PASSWD = 0x10000
NERR_Success = 0
NERR_UserExists = 2224
ERROR_MEMBER_IN_ALIAS = 1378
USER_FLAGS = UF_SCRIPT | UF_PASSWD_CANT_CHANGE | UF_DONT_EXPIRE_PASSWD

netapi32.NetUserAdd.argtypes = [w.LPCWSTR, w.DWORD, ctypes.c_void_p, ctypes.POINTER(w.DWORD)]
netapi32.NetUserAdd.restype = w.DWORD
netapi32.NetUserSetInfo.argtypes = [w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_void_p, ctypes.POINTER(w.DWORD)]
netapi32.NetUserSetInfo.restype = w.DWORD
netapi32.NetLocalGroupAddMembers.argtypes = [w.LPCWSTR, w.LPCWSTR, w.DWORD, ctypes.c_void_p, w.DWORD]
netapi32.NetLocalGroupAddMembers.restype = w.DWORD


def _net_check(code: int, what: str) -> None:
    if code != NERR_Success:
        raise WinError(code, f"{what}: {ctypes.FormatError(code).strip()} (mã {code})")


def ensure_user(name: str, password: str, comment: str) -> bool:
    """Tạo tài khoản thường (không phải admin). Có rồi thì đặt lại mật khẩu. True nếu vừa tạo mới."""
    ui = USER_INFO_1(name, password, 0, USER_PRIV_USER, None, comment, USER_FLAGS, None)
    code = netapi32.NetUserAdd(None, 1, ctypes.byref(ui), None)
    if code == NERR_UserExists:
        _net_check(netapi32.NetUserSetInfo(None, name, 1003, ctypes.byref(USER_INFO_1003(password)), None),
                   "Đặt lại mật khẩu")
        _net_check(netapi32.NetUserSetInfo(None, name, 1008, ctypes.byref(USER_INFO_1008(USER_FLAGS)), None),
                   "Đặt cờ tài khoản")
        return False
    _net_check(code, f"Tạo tài khoản {name}")
    return True


def add_to_group(group: str, member: str) -> None:
    m = LOCALGROUP_MEMBERS_INFO_3(member)
    code = netapi32.NetLocalGroupAddMembers(None, group, 3, ctypes.byref(m), 1)
    if code not in (NERR_Success, ERROR_MEMBER_IN_ALIAS):
        _net_check(code, f"Thêm {member} vào nhóm {group}")


# ---------------------------------------------------------------- SID
advapi32.LookupAccountNameW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(w.DWORD),
                                        w.LPWSTR, ctypes.POINTER(w.DWORD), ctypes.POINTER(ctypes.c_int)]
advapi32.LookupAccountNameW.restype = w.BOOL
advapi32.LookupAccountSidW.argtypes = [w.LPCWSTR, ctypes.c_void_p, w.LPWSTR, ctypes.POINTER(w.DWORD),
                                       w.LPWSTR, ctypes.POINTER(w.DWORD), ctypes.POINTER(ctypes.c_int)]
advapi32.LookupAccountSidW.restype = w.BOOL
advapi32.ConvertSidToStringSidW.argtypes = [ctypes.c_void_p, ctypes.POINTER(w.LPWSTR)]
advapi32.ConvertSidToStringSidW.restype = w.BOOL
advapi32.ConvertStringSidToSidW.argtypes = [w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p)]
advapi32.ConvertStringSidToSidW.restype = w.BOOL
kernel32.LocalFree.argtypes = [ctypes.c_void_p]
kernel32.LocalFree.restype = ctypes.c_void_p


def account_sid(name: str) -> str | None:
    """SID dạng chuỗi của một tài khoản, None nếu không có."""
    sid_size, dom_size, use = w.DWORD(0), w.DWORD(0), ctypes.c_int()
    advapi32.LookupAccountNameW(None, name, None, ctypes.byref(sid_size), None, ctypes.byref(dom_size),
                                ctypes.byref(use))
    if not sid_size.value:
        return None
    sid = ctypes.create_string_buffer(sid_size.value)
    dom = ctypes.create_unicode_buffer(dom_size.value)
    if not advapi32.LookupAccountNameW(None, name, sid, ctypes.byref(sid_size), dom, ctypes.byref(dom_size),
                                       ctypes.byref(use)):
        return None
    s = w.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid, ctypes.byref(s)):
        raise _fail("ConvertSidToStringSid")
    try:
        return s.value
    finally:
        kernel32.LocalFree(s)


def sid_name(sid_str: str) -> str:
    """Tên (theo ngôn ngữ của Windows) của một SID, ví dụ S-1-5-32-545 -> Users."""
    p = ctypes.c_void_p()
    if not advapi32.ConvertStringSidToSidW(sid_str, ctypes.byref(p)):
        raise _fail("ConvertStringSidToSid")
    try:
        name, dom = ctypes.create_unicode_buffer(256), ctypes.create_unicode_buffer(256)
        n1, n2, use = w.DWORD(256), w.DWORD(256), ctypes.c_int()
        if not advapi32.LookupAccountSidW(None, p, name, ctypes.byref(n1), dom, ctypes.byref(n2), ctypes.byref(use)):
            raise _fail("LookupAccountSid")
        return name.value
    finally:
        kernel32.LocalFree(p)
