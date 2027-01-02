"""Finds what a project's repo lacks before agents can work in it."""

import re
import tempfile
from pathlib import Path, PurePosixPath

from factory.workspace import matches_any, run_git

# Agents, and the commands that the factory runs, count on each of these.
NEEDED = (
    "src/",
    "docs/",
    "STANDARDS.md",
    "pyproject.toml",
    "uv.lock",
    "ruff.toml",
    "pytest.ini",
)
TEST_NAMES = ["test_*.py", "*_test.py"]
# GitHub looks for checks only here, and not in folders below.
CHECK_FILE = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
COMMENT = re.compile(r"(^|\s)#.*", re.MULTILINE)
# Python puts its temporary files next to any code.
TEMPORARY_FILES = ["__pycache__/file", "src/__pycache__/file", "tests/__pycache__/file"]

NO_TESTS = (
    "It has no tests. Add at least one test that passes, such as tests/test_start.py."
)
NO_CHECKS = (
    "It has no checks that run on pull requests. Add a file in .github/workflows/ "
    "that runs the tests on pull_request."
)
NOT_IGNORED = (
    "Git would keep Python's temporary files. Add the line __pycache__/ to .gitignore."
)


def find_problems(repository: Path, ref: str) -> list[str]:
    """Say everything that is missing in this version, without running its code."""
    names = run_git(repository, "ls-tree", "-r", "-z", "--name-only", ref)
    files = names.split("\0")
    problems = []
    if not any(_is_test(path) for path in files):
        problems.append(NO_TESTS)
    if not any(
        _runs_on_pull_requests(_read_file(repository, ref, path))
        for path in files
        if CHECK_FILE.fullmatch(path)
    ):
        problems.append(NO_CHECKS)
    if missing := [name for name in NEEDED if not _has(files, name)]:
        problems.append(f"It lacks: {', '.join(missing)}. Add them to main.")
    ignored = ".gitignore" in files and _read_file(repository, ref, ".gitignore")
    if not ignored or not _leaves_out_temporary_files(ignored):
        problems.append(NOT_IGNORED)
    return problems


def _is_test(path: str) -> bool:
    name = PurePosixPath(path).name
    return path.startswith("tests/") and matches_any(name, TEST_NAMES)


def _has(files: list[str], name: str) -> bool:
    if name.endswith("/"):
        return any(path.startswith(name) for path in files)
    return name in files


def _read_file(repository: Path, ref: str, path: str) -> str:
    return run_git(repository, "show", f"{ref}:{path}")


def _runs_on_pull_requests(check: str) -> bool:
    # The word doesn't end before "_target", so that other event doesn't count.
    return re.search(r"\bpull_request\b", COMMENT.sub("", check)) is not None


def _leaves_out_temporary_files(ignored: str) -> bool:
    """Let git itself read the file, because a later line can take back another."""
    with tempfile.TemporaryDirectory() as name:
        folder = Path(name)
        run_git(folder, "init", "--quiet")
        (folder / ".gitignore").write_text(ignored, encoding="utf-8")
        for path in TEMPORARY_FILES:
            (folder / path).parent.mkdir(parents=True)
            (folder / path).touch()
        # Only this file counts, not what this computer leaves out everywhere.
        kept = run_git(
            folder, "ls-files", "--others", "--exclude-per-directory=.gitignore"
        )
    return "__pycache__" not in kept
