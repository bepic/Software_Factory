"""Plays Claude Code at a limit, behind the factory's own translator for it.

REAL_MESSAGE is the only message about a limit that anyone here has seen. It comes
from the story "A Claude limit is waited out". Nobody has seen a rejected one, so the
ones here are this message with the fields changed that the story names.
"""

import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import psycopg
from project import run_command
from psycopg.rows import dict_row
from test_translators import VERDICT, claude_result, claude_step

REAL_MESSAGE = json.loads(
    '{"status":"allowed","resetsAt":1798615200,"rateLimitType":"five_hour",'
    '"overageStatus":"rejected","overageDisabledReason":"org_level_disabled",'
    '"isUsingOverage":false,"unifiedWindows":{"five_hour":{"utilization":0.01,'
    '"resetsAt":1798615200,"status":"allowed"},"seven_day":{"utilization":0.07,'
    '"resetsAt":1798930800,"status":"allowed"}},"usageScopes":{"others":'
    '{"000000000000":{"utilization":0.02,"resets_at":1798930800,"at_limit":false}}}}'
)
TOKENS = claude_step("step-1", {"type": "text", "text": "Working"})
ANSWER = claude_result(structured_output=VERDICT)
NO_ANSWER = claude_result(
    is_error=True, result="Limit reached", modelUsage={}, total_cost_usd=0
)
HOUR = 3600
DAY = 24 * HOUR
STAND_IN = Path(__file__).parents[1] / "stand_in_agent.py"
# The stand-in's script is written before the run, so it can't know when the limit
# comes. This fills in the time at that moment.
CLAUDE = """#!{python}
import re, subprocess, sys, time
agent = subprocess.Popen(
    [{python!r}, {stand_in!r}, {folder!r}], stdout=subprocess.PIPE, text=True
)
def count_from_now(found):
    return str(int(time.time()) + int(found[1]))
for line in agent.stdout:
    line = re.sub(r'"in (\\d+) seconds"', count_from_now, line)
    print(line, end="", flush=True)
sys.exit(agent.wait())
"""


def use_claude(story, monkeypatch, *agents):
    """Let these agents speak as Claude Code does. Their script holds its events."""
    program = story.folder / "bin/claude"
    program.parent.mkdir()
    program.write_text(
        CLAUDE.format(
            python=sys.executable, stand_in=str(STAND_IN), folder=str(story.folder)
        )
    )
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}:{os.environ['PATH']}")
    translator = str(Path(sys.executable).with_name("factory-claude"))
    command = [translator, "--model", "none", "--instructions", "none"]
    command += ["--cost-cap-usd", "1", "--tools", "Read"]
    for agent in agents:
        story.change_agent(agent, command=command)


def tell_limit(**fields):
    """Return the real message with these fields. None leaves a field out."""
    info = {name: v for name, v in (REAL_MESSAGE | fields).items() if v is not None}
    return {"type": "rate_limit_event", "rate_limit_info": info}


def stop_at_limit(uses_tokens=True, **fields):
    """Return what an agent does that ends without an answer because of a limit.

    The message tells how full the allowance is only if a test gives unifiedWindows.
    """
    limit = tell_limit(**({"status": "rejected", "unifiedWindows": None} | fields))
    return {"say": [*([TOKENS] if uses_tokens else []), limit, NO_ANSWER], "exit": 1}


def find_reset(seconds_ahead):
    """Return a whole minute that is about this far ahead, as Claude writes it."""
    moment = int(time.time()) + seconds_ahead
    return moment - moment % 60


def show_time(moment):
    if not isinstance(moment, datetime):
        moment = datetime.fromtimestamp(moment)
    return moment.astimezone().strftime("%a %b %-d, %H:%M")


def list_times_in_half_an_hour(started):
    """List how a time may be shown that is 30 minutes after something since then."""
    first = started + timedelta(minutes=30)
    passed = datetime.now().astimezone() - started
    minutes = range(int(passed.total_seconds() // 60) + 2)
    return [show_time(first + timedelta(minutes=number)) for number in minutes]


def ask_for_work(story, logins):
    result = run_command(story, logins, "check-work")
    assert result.returncode == 0, result.stderr
    return result.stdout


def list_waits(test_ledger):
    """Return the recorded limits, oldest first."""
    with psycopg.connect(test_ledger.admin_address, row_factory=dict_row) as admin:
        [found] = admin.execute(
            "select to_regclass('factory.limit_wait') is not null as is_there"
        ).fetchall()
        assert found["is_there"], "The ledger has no table limit_wait"
        return admin.execute("select * from factory.limit_wait order by 1").fetchall()
