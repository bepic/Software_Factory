"""Reads JUnit XML test reports, and judges whether new tests fail properly."""

import re
import xml.etree.ElementTree as ElementTree
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

# How pytest reports a broken expectation, as opposed to a broken test.
BROKEN_EXPECTATION = re.compile(r"AssertionError\b|assert\b|Failed: DID NOT RAISE")
NO_TEST_FAILS = "No test fails before the build"


class UnreadableReport(Exception):
    """The test command wrote no report, or one that isn't JUnit XML."""


@dataclass(frozen=True)
class TestCase:
    # Tells pytest that this isn't a class of tests.
    __test__ = False

    name: str
    outcome: str
    message: str


def read_report(path: Path) -> list[TestCase]:
    try:
        root = ElementTree.parse(path).getroot()
    except (FileNotFoundError, ElementTree.ParseError) as problem:
        raise UnreadableReport(str(problem)) from problem
    return [_read_case(element) for element in root.iter("testcase")]


def list_broken(cases: list[TestCase]) -> list[str]:
    return [
        f"{case.name}: {case.outcome}: {case.message[:300]}"
        for case in cases
        if case.outcome in ("failure", "error")
    ]


def explain_bad_first_failure(
    cases: list[TestCase], may_pass: Callable[[TestCase], bool]
) -> list[str]:
    """Say why these tests don't prove that the behavior is missing."""
    problems = []
    for case in cases:
        if case.outcome == "failure" and BROKEN_EXPECTATION.match(case.message):
            continue
        if case.outcome in ("failure", "error"):
            problems.append(
                f"{case.name} fails for the wrong reason: {case.message[:300]}"
            )
        elif not may_pass(case):
            problems.append(f"{case.name} is {case.outcome} before the build")
    if not any(case.outcome == "failure" for case in cases):
        problems.append(NO_TEST_FAILS)
    return problems


def _read_case(element: ElementTree.Element) -> TestCase:
    name = f"{element.get('classname')}::{element.get('name')}"
    for outcome in ("error", "failure", "skipped"):
        found = element.find(outcome)
        if found is not None:
            return TestCase(name, outcome, found.get("message") or "")
    return TestCase(name, "passed", "")
