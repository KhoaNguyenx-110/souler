"""Các thao tác git Souler tự làm (Claude Code không được đổi nhánh/push).

Khi có tài khoản task riêng, mọi lệnh git trong dự án chạy dưới tài khoản đó (set_runner):
task sửa được .git/hooks và .git/config của dự án, nếu Souler chạy git bằng tài khoản của chủ
thì hook/cấu hình đó sẽ chạy với quyền của chủ.
"""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0

# (argv bắt đầu bằng "git", thư mục chạy) -> (mã thoát, stdout, stderr)
Runner = Callable[[list[str], Path], tuple[int, str, str]]


def _local(args: list[str], cwd: Path) -> tuple[int, str, str]:
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       creationflags=_NOWIN, cwd=str(cwd) if cwd.is_dir() else None)
    return p.returncode, p.stdout, p.stderr


_runner: Runner = _local


def set_runner(runner: Runner | None) -> None:
    global _runner
    _runner = runner or _local


class GitError(RuntimeError):
    pass


def _run(repo: Path, args: tuple[str, ...], local: bool = False) -> tuple[int, str, str]:
    return (_local if local else _runner)(["git", "-C", str(repo), *args], repo)


def git(repo: Path, *args: str, check: bool = True, local: bool = False) -> str:
    code, out, err = _run(repo, args, local)
    if check and code != 0:
        raise GitError(f"git {' '.join(args)}: {(err or out).strip()}")
    return out.strip()


def is_repo(path: Path) -> bool:
    code, out, _ = _run(path, ("rev-parse", "--is-inside-work-tree"))
    return code == 0 and out.strip() == "true"


def repo_root(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel"))


def has_commits(repo: Path) -> bool:
    return _run(repo, ("rev-parse", "--verify", "HEAD"))[0] == 0


def current_branch(repo: Path) -> str:
    name = git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    return name or "HEAD"


def is_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain"))


def init_repo(repo: Path) -> None:
    # Chạy bằng tài khoản của chủ: .git mới thuộc về chủ (git của chủ không báo "dubious ownership"),
    # và repo mới tinh chưa có hook / cấu hình nào do task cài vào.
    git(repo, "init", local=True)
    git(repo, "add", "-A", local=True)
    git(repo, "commit", "--allow-empty", "-m", "Khởi tạo (Souler tạo git để làm task trên nhánh riêng)", local=True)


def head_sha(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD", check=False)


def checkout_new_branch(repo: Path, branch: str) -> None:
    """Tạo nhánh mới từ HEAD hiện tại (mang theo thay đổi chưa commit nếu có)."""
    exists = _run(repo, ("rev-parse", "--verify", f"refs/heads/{branch}"))[0] == 0
    if exists:
        git(repo, "checkout", branch)
    else:
        git(repo, "checkout", "-b", branch)


@dataclass
class CommitResult:
    sha: str | None
    skipped_hooks: bool = False  # git hook của dự án báo lỗi nên phải commit bỏ qua hook
    hook_error: str = ""


def commit_all(repo: Path, message: str) -> CommitResult:
    """Commit mọi thay đổi (để không mất phần đã làm). sha=None nếu không có gì để commit.

    Nếu git hook của dự án (ví dụ pre-commit) chặn, vẫn commit với --no-verify trên nhánh
    riêng của task và báo rõ trong báo cáo, vì để mất phần việc đã làm còn tệ hơn.
    """
    git(repo, "add", "-A")
    if not git(repo, "status", "--porcelain"):
        return CommitResult(None)
    try:
        git(repo, "commit", "-m", message)
        return CommitResult(git(repo, "rev-parse", "--short", "HEAD"))
    except GitError as e:
        git(repo, "add", "-A")
        git(repo, "commit", "-m", message, "--no-verify")
        return CommitResult(git(repo, "rev-parse", "--short", "HEAD"), True, str(e)[-500:])


@dataclass
class DiffSummary:
    files: list[str]
    stat: str
    commits: int


def summarize(repo: Path, base: str, head: str = "HEAD") -> DiffSummary:
    if not base:
        return DiffSummary([], "", 0)
    files = [f for f in git(repo, "diff", "--name-only", f"{base}..{head}", check=False).splitlines() if f]
    stat = git(repo, "diff", "--shortstat", f"{base}..{head}", check=False)
    count = git(repo, "rev-list", "--count", f"{base}..{head}", check=False)
    return DiffSummary(files, stat, int(count) if count.isdigit() else 0)
