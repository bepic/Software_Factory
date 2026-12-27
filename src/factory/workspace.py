"""A separate copy of the repository, on its own branch."""

import hashlib
import os
import pwd
import shutil
import subprocess
from fnmatch import fnmatchcase
from pathlib import Path

GIT = [
    "git",
    # An agent could plant a hook that the runner would then run.
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "commit.gpgsign=false"),
    *("-c", "user.name=Software factory"),
    *("-c", "user.email=factory@localhost"),
]


class GitFailed(Exception):
    """A git command failed."""


class LeftBranch(Exception):
    """The agent moved the workspace off the story's branch."""


def matches_any(path: str, patterns: list[str]) -> bool:
    return any(fnmatchcase(path, pattern) for pattern in patterns)


class Workspace:
    def __init__(
        self, repository: Path, worktrees: Path, name: str, agent_user: str = ""
    ) -> None:
        self.repository = repository
        self.path = worktrees / name
        self.branch = name
        self.process_file = worktrees / f"{name}.agent.json"
        self.agent_user = agent_user
        # Named here rather than found through the workspace's .git file, which an
        # agent could point at settings that make git run its own commands.
        self._git_folder = repository / ".git" / "worktrees" / name

    def reset(self, commit: str) -> None:
        """Bring the files back to a commit, creating the workspace if needed."""
        if self.path.exists() and self._git_folder.exists():
            self._restore_link()
            self._git("checkout", "--force", "-B", self.branch, commit)
            # Ignored files stay, so installed packages survive.
            self._git("clean", "-ffd")
            self._hand_over()
            return
        if self.path.exists():
            shutil.rmtree(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        run_git(self.repository, "worktree", "prune")
        run_git(
            self.repository,
            *("worktree", "add", "--force", "-B", self.branch),
            *(str(self.path), commit),
        )
        self._hand_over()

    def remove(self) -> None:
        self._restore_link()
        run_git(self.repository, "worktree", "remove", "--force", str(self.path))
        run_git(self.repository, "branch", "-D", self.branch)

    def list_changes(self, since: str) -> list[str]:
        """List every file that differs from a commit, committed or not."""
        if self._git("rev-parse", "--abbrev-ref", "HEAD").strip() != self.branch:
            raise LeftBranch(f"The workspace is no longer on branch {self.branch}")
        # The agent may have committed. The runner makes the commit that counts.
        self._git("reset", "--soft", since)
        self._git("add", "--all")
        names = self._git(
            "diff", "--cached", "--name-only", "--no-renames", "-z", since
        )
        return [name for name in names.split("\0") if name]

    def commit(self, message: str) -> str:
        self._git("commit", "--quiet", "--message", message)
        return self._git("rev-parse", "HEAD").strip()

    def hash_files(self, paths: list[str]) -> dict[str, str]:
        """Hash the files that still exist."""
        return {
            path: hashlib.sha256((self.path / path).read_bytes()).hexdigest()
            for path in paths
            if (self.path / path).is_file()
        }

    def diff(self, base_ref: str) -> str:
        return self._git("diff", f"{base_ref}...HEAD")

    def count_changed_lines(self, base_ref: str, uncounted: list[str]) -> int:
        rows = self._git("diff", "--numstat", "--no-renames", f"{base_ref}...HEAD")
        total = 0
        for row in rows.splitlines():
            added, removed, path = row.split("\t")
            # Git shows "-" instead of a count for binary files.
            if added != "-" and not matches_any(path, uncounted):
                total += int(added) + int(removed)
        return total

    def _git(self, *arguments: str) -> str:
        folders = (f"--git-dir={self._git_folder}", f"--work-tree={self.path}")
        return run_git(self.path, *folders, *arguments)

    def _restore_link(self) -> None:
        link = self.path / ".git"
        if link.is_dir() and not link.is_symlink():
            shutil.rmtree(link)
        else:
            link.unlink(missing_ok=True)
        link.write_text(f"gitdir: {self._git_folder}\n")

    def _hand_over(self) -> None:
        """Let the agents' user change the files that git just wrote."""
        if not self.agent_user:
            return
        owner = pwd.getpwnam(self.agent_user)
        os.chown(self.path, owner.pw_uid, owner.pw_gid)
        for folder, folders, files in os.walk(self.path):
            for name in folders + files:
                path = Path(folder, name)
                status = path.lstat()
                # A second name for a file could belong to one outside.
                is_shared = name in files and status.st_nlink > 1
                if status.st_uid == os.geteuid() and not is_shared:
                    os.lchown(path, owner.pw_uid, owner.pw_gid)


def run_git(directory: Path, *arguments: str) -> str:
    result = subprocess.run(
        [*GIT, *arguments],
        cwd=directory,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise GitFailed(f"git {' '.join(arguments)}: {result.stderr.strip()}")
    return result.stdout


def find_commit(repository: Path, ref: str) -> str:
    return run_git(repository, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def contains_commit(repository: Path, ref: str, commit: str) -> bool:
    count = run_git(repository, "rev-list", "--count", f"{ref}..{commit}")
    return int(count) == 0
