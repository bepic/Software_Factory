"""Warns about large files and classes. It never fails, because size is a hint."""

import ast
import sys
from pathlib import Path

MAX_FILE_LINES = 400
MAX_CLASS_LINES = 200


def main() -> None:
    for folder in sys.argv[1:]:
        for path in sorted(Path(folder).rglob("*.py")):
            for warning in find_large_parts(path):
                print(warning)


def find_large_parts(path: Path) -> list[str]:
    source = path.read_text()
    length = len(source.splitlines())
    warnings = []
    if length > MAX_FILE_LINES:
        warnings.append(f"{path} has {length} lines")
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.ClassDef):
            length = node.end_lineno - node.lineno + 1
            if length > MAX_CLASS_LINES:
                warnings.append(f"{path}: class {node.name} has {length} lines")
    return warnings
