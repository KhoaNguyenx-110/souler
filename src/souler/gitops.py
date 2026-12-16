"""Các thao tác git Souler tự làm (Claude Code không được đổi nhánh/push)."""

from __future__ import annotations

import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_NOWIN = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0


class GitError(RuntimeError):
    pass


def git(repo: Path, *args: str, check: bool = True) -> str:
    p = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                       encoding="utf-8", errors="replace", creationflags=_NOWIN)
    if check and p.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {(p.stderr or p.stdout).strip()}")
    return p.stdout.strip()


def is_repo(path: Path) -> bool:
    p = subprocess.run(["git", "-C", str(path), "rev-parse", "--is-inside-work-tree"],
                       capture_output=True, text=True, creationflags=_NOWIN)
    return p.returncode == 0 and p.stdout.strip() == "true"


def repo_root(path: Path) -> Path:
    return Path(git(path, "rev-parse", "--show-toplevel"))


def has_commits(repo: Path) -> bool:
    return subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", "HEAD"],
                          capture_output=True, creationflags=_NOWIN).returncode == 0


def current_branch(repo: Path) -> str:
    name = git(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    return name or "HEAD"


def is_dirty(repo: Path) -> bool:
    return bool(git(repo, "status", "--porcelain"))


def init_repo(repo: Path) -> None:
    git(repo, "init")
    git(repo, "add", "-A")
    git(repo, "commit", "--allow-empty", "-m", "Khởi tạo (Souler tạo git để làm task trên nhánh riêng)")


def head_sha(repo: Path) -> str:
    return git(repo, "rev-parse", "HEAD", check=False)


def checkout_new_branch(repo: Path, branch: str) -> None:
    """Tạo nhánh mới từ HEAD hiện tại (mang theo thay đổi chưa commit nếu có)."""
    exists = subprocess.run(["git", "-C", str(repo), "rev-parse", "--verify", f"refs/heads/{branch}"],
                            capture_output=True, creationflags=_NOWIN).returncode == 0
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
