"""Turns the logs of failed GitHub checks into one short, plain text."""

import re
from dataclasses import dataclass

TIME = r"\ufeff?\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d+)?Z"
# `gh run view --log-failed` prints the job, the step and the line, with tabs between.
LOG_LINE = re.compile(rf"([^\t]+)\t[^\t]*\t{TIME}")
LINE_START = re.compile(rf"{TIME} ?|\ufeff")
# Colours, links and other codes meant for a terminal.
TERMINAL_CODE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[ -/]*[0-~])?"
)
# `gh` prints the escape character as `^[`. Only the usual codes are matched in that
# form, because a pattern that a job prints, such as `^[[:alpha:]]`, looks alike.
VISIBLE_TERMINAL_CODE = re.compile(
    r"(?:\^\[\(B)?\^\[\[[mK]"
    r"|\^\[\[\??\d[\d;:]*[A-HJKSTfhlmnsu]"
    r"|\^\[\]8;[^;]*;.*?(?:\^G|\^\[\\)"
)
ERROR_MARKER = "##[error]"
END_OF_GROUP = "##[endgroup]"
OTHER_MARKER = re.compile(
    r"##\[(?:group|warning|notice|debug|command|section|(?:add|remove)-matcher)\]"
)

EMPTY_LOG = "(GitHub returned an empty log)"
SHORTENED = "(earlier lines left out)"
# Room for the note above and the start of one line.
SMALLEST_BODY = 60


@dataclass
class Part:
    heading: str
    lines: list[str]


def describe_failed_checks(logs: list[tuple[str, str]], limit: int) -> str:
    """Name what failed, then show the end of each job's log.

    Takes the name and log of each check. The text has at most `limit` bytes.
    """
    summary = ""
    parts = []
    for check, log in logs:
        summary += f"Failed: {check}\n"
        for job, lines in split_by_job(log).items():
            summary += f"- {job}\n" if job else ""
            name = f"{check}: {job}" if job else check
            parts.append(Part(f"\n== {name} ==\n", clean_log(lines) or [EMPTY_LOG]))
    # Too long only with a hundred jobs or so. The caller would cut off the start.
    summary = shorten_line(summary.rstrip("\n"), limit - 1) + "\n"
    return summary + show_parts(parts, limit - count_bytes(summary))


def split_by_job(log: str) -> dict[str, list[str]]:
    """Return each job's lines. The name is empty if the log names no job."""
    if not log.strip():
        return {"": []}
    lines = log.removesuffix("\n").split("\n")
    jobs = [found[1] for line in lines if (found := LOG_LINE.match(line))] or [""]
    lines_of: dict[str, list[str]] = {job: [] for job in jobs}
    current = jobs[0]
    for line in lines:
        fields = line.split("\t", 2)
        if len(fields) == 3 and fields[0] in lines_of:
            current, _, line = fields
        # A line in another form belongs with the lines around it.
        lines_of[current].append(line)
    return lines_of


def clean_log(lines: list[str]) -> list[str]:
    """Return the plain lines up to the last error, or all if there is none."""
    plain = [LINE_START.sub("", remove_terminal_codes(line), 1) for line in lines]
    errors = [
        number for number, line in enumerate(plain, 1) if line.startswith(ERROR_MARKER)
    ]
    end = errors[-1] if errors else len(plain)
    return [replace_marker(line) for line in plain[:end] if line != END_OF_GROUP]


def remove_terminal_codes(line: str) -> str:
    return VISIBLE_TERMINAL_CODE.sub("", TERMINAL_CODE.sub("", line))


def replace_marker(line: str) -> str:
    if line.startswith(ERROR_MARKER):
        return f"Error: {line.removeprefix(ERROR_MARKER)}"
    # Only at the start: elsewhere it is text that the job itself printed.
    found = OTHER_MARKER.match(line)
    return line[found.end() :] if found else line


def show_parts(parts: list[Part], room: int) -> str:
    """Show the parts in the given number of bytes, each with a fair share."""
    shown = list(parts)
    note = ""
    while shown and count_smallest(shown) + count_bytes(note) > room:
        shown.pop()
        note = f"\n(No room for {len(parts) - len(shown)} more logs)\n"
    if count_bytes(note) > room:
        return ""
    room -= count_bytes(note) + sum(count_bytes(part.heading) for part in shown)
    bodies = {}
    # The shortest go first, so that the others can use the room they leave.
    by_size = sorted(range(len(shown)), key=lambda n: count_body(shown[n].lines))
    for done, number in enumerate(by_size):
        bodies[number] = show_end(shown[number].lines, room // (len(shown) - done))
        room -= count_bytes(bodies[number])
    texts = [part.heading + bodies[number] for number, part in enumerate(shown)]
    return "".join(texts) + note


def count_smallest(parts: list[Part]) -> int:
    """Count the bytes that the parts need at the very least."""
    return sum(
        count_bytes(part.heading) + min(count_body(part.lines), SMALLEST_BODY)
        for part in parts
    )


def show_end(lines: list[str], room: int) -> str:
    """Show the last lines that fit, and say so if earlier ones don't."""
    if count_body(lines) <= room:
        return join_lines(lines)
    room -= count_body([SHORTENED])
    kept: list[str] = []
    for line in reversed(lines):
        room -= count_body([line])
        if room < 0:
            break
        kept.insert(0, line)
    if not kept:
        kept = [shorten_line(lines[-1], room + count_bytes(lines[-1]))]
    if len(kept) < len(lines):
        kept.insert(0, SHORTENED)
    return join_lines(kept)


def shorten_line(line: str, room: int) -> str:
    if count_bytes(line) <= room:
        return line
    mark = "…"
    # Cutting bytes can split the last character, which is then left out.
    start = line.encode()[: room - count_bytes(mark)].decode(errors="ignore")
    return start + mark


def join_lines(lines: list[str]) -> str:
    return "".join(f"{line}\n" for line in lines)


def count_body(lines: list[str]) -> int:
    return count_bytes(join_lines(lines))


def count_bytes(text: str) -> int:
    return len(text.encode())
