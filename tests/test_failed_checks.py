"""Checks the parts of the text about failed checks that need no GitHub."""

import pytest

from factory.failed_checks import clean_log, describe_failed_checks

TIME = "2026-12-27T10:11:12.1234567Z"


def write_log(job, *lines):
    return "".join(f"{job}\tRun tests\t{TIME} {line}\n" for line in lines)


def test_the_text_names_the_failures_and_then_shows_each_log():
    logs = [
        ("Tests", write_log("pytest", "  wrong sum", "##[error]Exit code 1", "Bye")),
        ("Packages", ""),
    ]

    assert describe_failed_checks(logs, 4000) == (
        "Failed: Tests\n"
        "- pytest\n"
        "Failed: Packages\n"
        "\n"
        "== Tests: pytest ==\n"
        "  wrong sum\n"
        "Error: Exit code 1\n"
        "\n"
        "== Packages ==\n"
        "(GitHub returned an empty log)\n"
    )


@pytest.mark.parametrize("count", [1, 2, 30, 45, 100, 256])
@pytest.mark.parametrize("line", ["short", "😀é" * 700, ""])
def test_the_text_fits_with_any_number_of_jobs(count, line):
    jobs = [f"pytest (3.12, system-{number})" for number in range(count)]
    log = "".join(write_log(job, *[line] * 100, "##[error]Exit") for job in jobs)

    text = describe_failed_checks([("Tests", log)], 4000)

    assert len(text.encode()) <= 4000
    assert text.startswith("Failed: Tests\n- pytest (3.12, system-0)\n")
    if count <= 100:
        assert all(f"- {job}\n" in text for job in jobs)
    if count <= 30:
        assert text.count("\nError: Exit\n") == count
    if count == 100:
        assert "more logs)" in text


def test_terminal_codes_other_than_colours_are_removed():
    link = "\x1b]8;;https://example.com\x1b\\a link\x1b]8;;\x1b\\"

    assert clean_log([link, "\x1b(Bplain\x1b[K", "end\x1b"]) == [
        "a link",
        "plain",
        "end",
    ]


@pytest.mark.parametrize(
    ("printed", "shown"),
    [
        ("^[[36;1muv run ruff check^[[0m", "uv run ruff check"),
        ("  ^[[1m^[[38;5;196mE   assert 4 == 3^[[m", "  E   assert 4 == 3"),
        ("^[[31m##[error]Wrong^[[0m", "Error: Wrong"),
        ("^[[?25l^[[2Kdone^[[K^[(B^[[m", "done"),
        ("^[]8;;https://example.com^[\\a link^[]8;;^[\\", "a link"),
        ("^[]8;;https://example.com^Ga link^[]8;;^G", "a link"),
    ],
)
def test_terminal_codes_that_gh_made_visible_are_removed(printed, shown):
    text = describe_failed_checks([("Tests", write_log("ruff", printed))], 4000)

    assert text.endswith(f"\n== Tests: ruff ==\n{shown}\n")


@pytest.mark.parametrize(
    "line",
    ["^[a-z]+$", "^[[:alpha:]]", "^[[0-9]+]", "^[[]", "^[]a]", "^[(BC]", "a^[0m"],
)
def test_a_pattern_that_looks_like_a_terminal_code_is_kept(line):
    assert clean_log([line]) == [line]


def test_a_marker_that_the_job_printed_inside_a_line_is_text():
    lines = ["##[error]Wrong", 'assert "##[error]" in text']

    assert clean_log(lines) == ["Error: Wrong"]
    assert clean_log(lines[1:]) == lines[1:]
