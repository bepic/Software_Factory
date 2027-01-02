"""With two or more projects, the page says which project a piece of work belongs to.

No browser runs here. shown_page.py works out what is shown.

These tests need no case of their own where other tests already compare the words:

- All words with one project: test_story_opens_from_the_map.py.
- The card for the final yes with two projects: test_final_yes_in_one_project.py.
- The task of each agent: the tests of the planner and of each step.
"""

import re

import psycopg
import pytest
from shown_page import ShownPage
from test_interruption_documents import ROOT
from test_open_step import start_run
from test_step_line import load_source
from test_story_explains_itself import TIME
from test_story_opens_from_the_map import find_entry_id, shorten
from test_story_path import STEPS
from test_what_we_are_building import add, promise, propose

from factory import ledger
from factory.ledger import NextJob, Result

STRAY = "Branch story-999 belongs to no story"
MOVED = "It has moved"
# Worded as in src/factory/ledger.py, which tells it from a mismatch by these words.
REPO_PROBLEM = 'The repo of "GARDEN" can\'t be used yet. It lacks: docs/.'
# All words of the page while no story is opened, as test_story_opens_from_the_map.py
# shortens them. GARDEN stands for the name of the second project.
WHOLE_PAGE = """
Factory status Written TIME
1 story is running. 1 story is queued.
5 questions wait for you. 6 things are blocked.
Factory health ! Needs a look 2 of your last 2 stories ran without trouble.
6 things are blocked now. ✓ ✓ older newest Which part breaks
Check against decisions no trouble Write tests no trouble Build no trouble
Review no trouble Pull request and demo no trouble Merge no trouble
Record what changed no trouble
What we are building and why
Your goals, the efforts that work toward them, and all their stories.
Tap a story to open it.
Goal in GARDEN Meadow Why meadow matters.
Effort in GARDEN Lantern Why lantern matters.
4 stories in this effort
1 merged, 3 under way. Merged means finished and part of your factory.
Story in GARDEN merged You get opener. Opener
Story in GARDEN Step 5 of 7: Pull request and demo, waiting on you You get kettle.
Kettle
Story in GARDEN Step 3 of 7: Build, running You get saddle. Saddle
Story in GARDEN Step 1 of 7: Check against decisions, blocked You get deeper pond.
Deeper pond
What this effort has cost so far
Claude plan: about $0.30
You pay nothing extra for this. Your plan covers it.
The amount is an estimate of what the work would cost without the plan.
This counts all work on the stories above, also on unfinished ones, and on this
effort's hidden tests. Planning comes on top. It is recorded only for the whole
workstream: see "Cost by workstream" at the bottom.
Goal in Factory Harbor Why harbor matters.
Effort in Factory Copper Why copper matters.
2 stories in this effort
1 merged, 1 under way. Merged means finished and part of your factory.
Story in Factory merged You get anchor. Anchor
Story in Factory Step 1 of 7: Check against decisions, blocked You get violin. Violin
What this effort has cost so far No cost recorded
Efforts without a goal
Effort in GARDEN Walnut Why walnut matters. No stories yet
Stories without an effort
Story in Factory Step 1 of 7: Check against decisions, queued You get ribbon. Ribbon
Waiting on you
What needs your answer before it can go on.
Story in GARDEN Kettle · since TIME Because
factory approve jN factory decline jN "reason" Declining ends the story. STEPS
New goal in Factory: Island · from Test owner, TIME Needed Text Why island matters.
factory approve pN factory decline pN "reason"
Change goal in GARDEN: Meadow · from Test owner, TIME Needed Text New text
It replaces: Text Why meadow matters.
factory approve pN factory decline pN "reason"
New epic in GARDEN: Shore · from Test owner, TIME Needed Text Why shore matters.
factory approve pN factory decline pN "reason"
Confirm a hidden test · for Lantern Read it with factory show eN
factory approve eN factory decline eN "reason"
Blocked
What is stuck or doesn't match git, and why.
Story in Factory Violin · since TIME Because
factory approve jN factory decline jN "reason" Declining ends the story. STEPS
Git · doesn't match git, found TIME, in Factory Branch story-999 belongs to no story
Story in GARDEN Kettle · doesn't match git, found TIME It has moved STEPS
Story in GARDEN Deeper pond · doesn't match git, found TIME It has moved STEPS
Git · doesn't match git, found TIME, in GARDEN Branch story-999 belongs to no story
Repo · can't be used yet, found TIME
The repo of "GARDEN" can't be used yet. It lacks: docs/.
When this is solved, start it with: factory run
Running
What the factory is working on now, or will start next.
The runner is off. Start it with factory run
Story in GARDEN Saddle · by the lead, since TIME STEPS
Story in Factory Ribbon · queued STEPS
Changed so far
What has happened in the factory, newest first.
Only the newest 40 are shown.
Hidden examples
How many hidden tests passed for each effort.
Lantern: 0 passed, 0 failed, 1 not checked
Cost by workstream
What everything has cost so far.
Tokens Claude plan (est.) In progress None 0 $0.30 $0.30
Cost by story
What each story has cost.
The total of an effort stands below its stories on the map: Lantern , Copper
Tokens Claude plan (est.) In progress Saddle 0 $0.30 $0.30
Cost by stage
What each kind of work has cost.
Tokens Claude plan (est.) In progress Building 0 $0.30 $0.30
"""
# What the page says about work of Factory while it is the only project, and with two.
WORDS = {
    "Goal Harbor": "Goal in Factory Harbor",
    "Effort Copper": "Effort in Factory Copper",
    "Story Step 1 of 7": "Story in Factory Step 1 of 7",
    "Story Kettle · queued": "Story in Factory Kettle · queued",
    "New story: Violin": "New story in Factory: Violin",
    "Change goal: Harbor": "Change goal in Factory: Harbor",
    f"found TIME {STRAY}": f"found TIME, in Factory {STRAY}",
}


def add_project(test_ledger, name):
    """Add a project as the admin, because the factory can't add a second one yet."""
    with psycopg.connect(test_ledger.admin_address) as admin:
        admin.execute(
            "insert into factory.entity (kind, name) values ('project', %s)", [name]
        )


@pytest.fixture(params=["Garden", "Garden <b>& co</b>"], ids=["plain", "markup"])
def garden(request, logins, test_ledger):  # noqa: ARG001
    """The name of a second project."""
    add_project(test_ledger, request.param)
    return request.param


def claim(factory, project):
    return ledger.claim_job(factory.runner, "test runner", project=project)


def finish(factory, project, result, **what_follows):
    """End the oldest queued step of this project."""
    outcome = Result(result, "Because", **what_follows)
    job_id = claim(factory, project)
    ledger.record_result(factory.runner, job_id, outcome, run_id=None)


def move_to(factory, project, stage):
    stages = list(STEPS)
    for next_stage in stages[1 : stages.index(stage) + 1]:
        finish(factory, project, "passed", next_job=NextJob(next_stage, 0))


def merge(factory, project):
    move_to(factory, project, "architecture_record")
    finish(factory, project, "passed")


def add_work_of_garden(factory, garden, effort_id):
    """Add a story of Garden in each state, and everything that can go wrong there."""
    add(factory, "story", "Opener", effort_id)
    merge(factory, garden)
    kettle_id = add(factory, "story", "Kettle", effort_id)
    move_to(factory, garden, "demo")
    finish(factory, garden, "waiting_on_owner", stage_if_approved="merging")
    saddle_id = add(factory, "story", "Saddle", effort_id)
    move_to(factory, garden, "building")
    job_id = claim(factory, garden)
    start_run(factory, saddle_id, job_id, estimated_cost_usd="0.30")
    pond_id = add(factory, "story", "Deeper pond", effort_id)
    found = [
        (kettle_id, MOVED),
        (pond_id, MOVED),
        (None, STRAY),
        (None, REPO_PROBLEM.replace("GARDEN", garden)),
    ]
    flags = [{"story_id": story_id, "detail": detail} for story_id, detail in found]
    ledger.record_drift(factory.runner, flags, garden)


def add_work_of_factory(factory, effort_id, project_id):
    add(factory, "story", "Anchor", effort_id)
    merge(factory, "Factory")
    add(factory, "story", "Violin", effort_id)
    finish(factory, "Factory", "blocked", stage_if_approved="building")
    add(factory, "story", "Ribbon", project_id)
    stray = {"story_id": None, "detail": STRAY}
    ledger.record_drift(factory.runner, [stray], "Factory")


def add_hidden_test(factory, effort_id):
    example_id = ledger.add_example_outcome(
        factory.owner, effort_id, factory.person_id, "1 + 2 = 3"
    )
    run_id = start_run(factory, effort_id, None)
    ledger.store_example_test(factory.runner, example_id, run_id, "A test")


@pytest.fixture
def busy_factory(factory, garden):
    """Work of both projects, approved in turns."""
    garden_id, factory_id = (
        ledger.find_entity(factory.owner, "project", name)
        for name in (garden, "Factory")
    )
    meadow_id = add(factory, "goal", "Meadow", garden_id)
    harbor_id = add(factory, "goal", "Harbor", factory_id)
    lantern_id = add(factory, "epic", "Lantern", meadow_id)
    copper_id = add(factory, "epic", "Copper", harbor_id)
    add(factory, "epic", "Walnut", garden_id)
    add_work_of_factory(factory, copper_id, factory_id)
    add_work_of_garden(factory, garden, lantern_id)
    add_hidden_test(factory, lantern_id)
    propose(factory, "goal", "Island", factory_id)
    propose(factory, "goal", "Meadow", body={"text": "New text"})
    propose(factory, "epic", "Shore", meadow_id)
    return factory


def load_page(factory):
    return ShownPage(load_source(factory))


def read_home(factory):
    """Return what home shows, without times, numbers and the rows under "Changed"."""
    return re.sub(r"\be\d+\b", "eN", shorten(load_page(factory)))


def test_the_page_names_the_project_of_all_work(busy_factory, garden):
    """A name is missing, wrong, markup, or added where the words should stay."""
    expected = " ".join(WHOLE_PAGE.split()).replace("GARDEN", garden)
    assert read_home(busy_factory) == expected


def test_a_finished_story_names_its_project_when_it_is_opened(busy_factory, garden):
    """A finished story, which only shows when it is opened, lacks the name."""
    page = load_page(busy_factory)

    for name, project, effort in (
        ("Opener", garden, "Lantern"),
        ("Anchor", "Factory", "Copper"),
    ):
        shown = re.sub(TIME, "TIME", page.read_shown(find_entry_id(page, name)))
        assert (
            f"Story in {project} {name} · merged TIME Back to the map "
            f"{promise(name)} Effort: {effort} Merged means finished"
        ) in shown


def test_what_has_changed_keeps_its_words(busy_factory, garden):
    """The rows under "Changed" get the name too, which the story leaves out."""
    page = load_page(busy_factory)
    assert f"Story in {garden} Kettle" in page.read_shown()

    _, _, after = page.read_shown().partition("Changed so far")
    changed = after.partition("Hidden examples")[0]
    assert 'story "Kettle": demo waiting on owner: Because' in changed
    assert 'goal "Meadow": proposed by Test owner' in changed
    for project in (garden, "Factory"):
        assert f" in {project}" not in changed


def test_the_names_come_with_the_second_project(factory, test_ledger):
    """One project gets a name that says nothing, or the older work never gets one."""
    harbor_id = add(factory, "goal", "Harbor")
    copper_id = add(factory, "epic", "Copper", harbor_id)
    add(factory, "story", "Kettle", copper_id)
    propose(factory, "story", "Violin", copper_id)
    propose(factory, "goal", "Harbor", body={"text": "New text"})
    stray = {"story_id": None, "detail": STRAY}
    ledger.record_drift(factory.runner, [stray], "Factory")

    alone = read_home(factory)
    assert "in Factory" not in alone
    for words in WORDS:
        assert words in alone

    add_project(test_ledger, "Garden")
    garden_id = ledger.find_entity(factory.owner, "project", "Garden")
    add(factory, "goal", "Meadow", garden_id)
    together = read_home(factory)
    for words in WORDS.values():
        assert words in together


def test_the_design_says_when_the_page_names_projects():
    """The design is silent about it, so a later change could take it away."""
    design = " ".join((ROOT / "docs/v1.md").read_text().lower().split())
    needed = (
        r"\bpage\b",
        r"\bprojects?\b",
        r"\b(two|second|several|multiple|more than one)\b",
        r"\b(names?|named|labels?|which project)\b",
    )
    sentences = re.split(r"(?<=\.)\s+", design)
    assert any(
        all(re.search(words, sentence) for words in needed) for sentence in sentences
    ), "No sentence says that the page names projects if there are several"
