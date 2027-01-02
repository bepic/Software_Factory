"""A separate copy of the repository, on its own branch."""

import hashlib
import os
import pwd
import shutil
import subprocess
import tempfile
from collections.abc import Callable
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

GIT = [
    "git",
    # An agent could plant a hook that the runner would then run.
    *("-c", "core.hooksPath=/dev/null"),
    *("-c", "commit.gpgsign=false"),
    *("-c", "user.name=Software factory"),
    *("-c", "user.email=factory@localhost"),
]
# Git must not wait for a login to be typed, and its words are compared in English.
GIT_ENVIRONMENT = {"GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}


class GitFailed(Exception):
    """A git command failed."""

    def __init__(self, command: str, said: str) -> None:
        super().__init__(f"{command}: {said}")
        self.said = said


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
        # Not a branch, so it is no mismatch between git and the ledger.
        self._unfinished = f"refs/unfinished/{name}"
        self._refused = f"refs/refused/{name}"

    def reset(self, commit: str) -> None:
        """Bring the files back to a commit, creating the workspace if needed."""
        if self._is_complete():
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

    def keep_refused(self, commit: str) -> None:
        """Keep git from ever deleting a refused commit, which is on no branch."""
        # Each has its own name. The ledger may still point to the one before it.
        run_git(self.repository, "update-ref", f"{self._refused}/{commit}", commit)

    def forget_refused(self) -> None:
        names = run_git(
            self.repository, "for-each-ref", "--format=%(refname)", self._refused
        )
        for name in names.splitlines():
            run_git(self.repository, "update-ref", "-d", name)

    def set_aside_unfinished(
        self, start: str, is_allowed: Callable[[str], bool]
    ) -> None:
        """Store what an interrupted agent changed, as far as it was allowed to."""
        # It is still there if the last start was interrupted before its agent ran.
        if self._has_unfinished():
            return
        kept = start
        if self._is_complete() and self._is_on_branch():
            tree = self._write_allowed_tree(start, is_allowed)
            kept = self._git("commit-tree", tree, "-p", start, "-m", "Unfinished")
        run_git(self.repository, "update-ref", self._unfinished, kept.strip())

    def replace_unfinished(self, commit: str) -> None:
        """Set what the next start brings back, even if the runner stops right now."""
        run_git(self.repository, "update-ref", self._unfinished, commit)

    def bring_back_unfinished(self) -> list[str]:
        """Add the stored changes to a workspace that has none, and list them."""
        if not self._has_unfinished():
            return []
        files = self.bring_back(self._unfinished)
        self.forget_unfinished()
        return files

    def bring_back(self, stored: str) -> list[str]:
        """Add the changes of a stored commit to a workspace, and list them."""
        head = self._git("rev-parse", "HEAD").strip()
        files = list_changed_files(self.repository, head, stored)
        self._git("read-tree", "--reset", "-u", stored)
        self._hand_over()
        return files

    def forget_unfinished(self) -> None:
        run_git(self.repository, "update-ref", "-d", self._unfinished)

    def list_changes(self, since: str) -> list[str]:
        """List every file that differs from a commit, committed or not."""
        if not self._is_on_branch():
            raise LeftBranch(f"The workspace is no longer on branch {self.branch}")
        # The agent may have committed. The runner makes the commit that counts.
        self._git("reset", "--soft", since)
        self._git("add", "--all")
        names = self._git(
            "diff", "--cached", "--name-only", "--no-renames", "-z", since
        )
        return [name for name in names.split("\0") if name]

    def list_edited(self, since: str) -> list[str]:
        """List the committed files that a commit already had in another version."""
        names = self._git(
            *("diff", "--name-only", "--no-renames", "--diff-filter=MT", "-z"),
            *(since, "HEAD"),
        )
        return [name for name in names.split("\0") if name]

    def list_uncommitted(self) -> dict[str, str]:
        """Return git's letter for each file that differs from the last commit.

        It writes nothing in git's folder, where an agent has no right to write.
        """
        with tempfile.TemporaryDirectory() as folder:
            index = Path(folder) / "index"
            self._git("read-tree", "HEAD", index=index)
            changes = self._git(
                *("diff", "--name-status", "--no-renames", "-z"), index=index
            ).split("\0")
            added = self._git(
                *("ls-files", "--others", "--exclude-standard", "-z"), index=index
            ).split("\0")
        found = dict(zip(changes[1::2], changes[::2], strict=False))
        return dict(sorted((found | {path: "A" for path in added if path}).items()))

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

    def _is_complete(self) -> bool:
        # Without this file, git was stopped while it created the workspace.
        return self.path.exists() and (self._git_folder / "commondir").exists()

    def _is_on_branch(self) -> bool:
        head = (self._git_folder / "HEAD").read_text().strip()
        return head == f"ref: refs/heads/{self.branch}"

    def _has_unfinished(self) -> bool:
        return run_git(self.repository, "for-each-ref", self._unfinished) != ""

    def _write_allowed_tree(self, start: str, is_allowed: Callable[[str], bool]) -> str:
        """Store all files as they are now, but forbidden ones as they were."""
        with tempfile.TemporaryDirectory() as folder:
            # The workspace's own index can be damaged, or hide a change.
            index = Path(folder) / "index"
            self._git("read-tree", start, index=index)
            self._git("add", "--all", index=index)
            changes = self._git(
                *("diff-index", "--cached", "--no-renames", "-z", start), index=index
            ).split("\0")
            undone = ""
            for change, path in zip(changes[::2], changes[1::2], strict=False):
                if not is_allowed(path):
                    old_mode, _, old_hash, *_ = change.removeprefix(":").split()
                    # A file that wasn't there has mode 0, which removes it.
                    undone += f"{old_mode} {old_hash}\t{path}\0"
            self._git("update-index", "-z", "--index-info", index=index, given=undone)
            return self._git("write-tree", index=index).strip()

    def _git(self, *arguments: str, **options: Any) -> str:
        folders = (f"--git-dir={self._git_folder}", f"--work-tree={self.path}")
        return run_git(self.path, *folders, *arguments, **options)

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


def remove_leftover_locks(repository: Path) -> None:
    """Remove the locks of a git that was stopped. Nothing may be using git now."""
    folder = repository / ".git"
    # Git allows no branch or tag that ends like this.
    leftovers = list(folder.rglob("*.lock"))
    # This is how git marks a workspace that it hasn't finished creating.
    leftovers += folder.glob("worktrees/*/locked")
    for leftover in leftovers:
        leftover.unlink()


def run_git(
    directory: Path,
    *arguments: str,
    index: Path | None = None,
    given: str | None = None,
) -> str:
    """Run git, if needed with another index than its own or with text to read."""
    result = subprocess.run(
        [*GIT, *arguments],
        cwd=directory,
        env=os.environ
        | GIT_ENVIRONMENT
        | ({"GIT_INDEX_FILE": str(index)} if index else {}),
        input=given,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise GitFailed(f"git {' '.join(arguments)}", result.stderr.strip())
    return result.stdout


def find_commit(repository: Path, ref: str) -> str:
    return run_git(repository, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()


def list_changed_files(repository: Path, old: str, new: str) -> list[str]:
    """List the files that differ between two commits, and mark the deleted ones."""
    changes = run_git(
        repository, "diff", "--name-status", "--no-renames", "-z", old, new
    ).split("\0")
    return [
        f"{path} (deleted)" if status == "D" else path
        for status, path in zip(changes[::2], changes[1::2], strict=False)
    ]


def find_unchanged_branch(repository: Path, commit: str) -> str | None:
    """Return the branch commit that a merge took over with exactly its content.

    None if the commit is no merge, if the branch lacked something that was there
    before the merge, or if the merge has other content than the branch.
    """
    _, *parents = run_git(
        repository, "rev-list", "--parents", "--max-count=1", commit
    ).split()
    if len(parents) != 2:
        return None
    before, branch = parents
    if not contains_commit(repository, branch, before):
        return None
    merged_files, branch_files = run_git(
        repository, "rev-parse", f"{commit}^{{tree}}", f"{branch}^{{tree}}"
    ).split()
    return branch if merged_files == branch_files else None


def find_merge(repository: Path, ref: str, commit: str) -> str:
    """Return the version of a branch right after it took over a commit."""
    newer = run_git(repository, "rev-list", "--first-parent", ref, f"^{commit}")
    # The oldest ones can be from before the merge, but after the story began.
    for version in reversed(newer.split()):
        if contains_commit(repository, version, commit):
            return version
    return commit


def contains_commit(repository: Path, ref: str, commit: str) -> bool:
    count = run_git(repository, "rev-list", "--count", f"{ref}..{commit}")
    return int(count) == 0
