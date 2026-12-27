from decimal import Decimal

import pytest

from factory.config import AGENT_NAMES, InvalidConfig, load_config

TOP = """runner_name = "laptop"
repository = "project"
worktrees = "worktrees"
base_ref = "main"
agent_user = ""
status_page = "status.html"
status_address = "http://localhost"
max_changed_lines = 300
uncounted_files = ["uv.lock"]
"""
COMMANDS = """[commands]
install = ["true"]
test = ["true"]
lint = ["true"]
check_format = ["true"]
warn_about_sizes = ["true"]
fetch = ["true"]
open_pull_request = ["true"]
check_pull_request = ["true"]
merge = ["true"]
time_limit_seconds = 60
"""
AGENTS = "".join(
    f"""[agents.{name}]
tool = "claude"
model = "test"
billing = "subscription"
sign_in = "CLAUDE_CODE_OAUTH_TOKEN"
command = ["true"]
time_limit_seconds = 60
cost_cap_usd = 0.1
can_change = []
cannot_change = []
"""
    for name in AGENT_NAMES
)


def load(tmp_path, text):
    path = tmp_path / "factory.toml"
    path.write_text(text)
    return load_config(path)


def test_paths_start_from_the_settings_file(tmp_path):
    config = load(tmp_path, TOP + COMMANDS + AGENTS)

    assert config.repository == tmp_path / "project"
    assert config.agents["lead"].cost_cap_usd == Decimal("0.1")


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("typo = 1\n" + TOP + COMMANDS + AGENTS, "unknown settings: .'typo'"),
        (TOP.replace("base_ref", "#") + COMMANDS + AGENTS, "missing settings"),
        (TOP + AGENTS, "commands is missing"),
        (TOP + COMMANDS + AGENTS.replace("reviewer", "critic"), "must name exactly"),
    ],
)
def test_settings_that_make_no_sense_are_refused(tmp_path, text, problem):
    with pytest.raises(InvalidConfig, match=problem):
        load(tmp_path, text)
