"""The status page explains its parts, and is easy to read and tap on a phone.

No browser runs here. styled_page.py works out sizes and colors from the page's own
styles, and says which styles it can read. The whole text of a full page is checked
in test_story_opens_from_the_map.py. The tests here expect:

- A section heading is an <h2>. It, or an element around it that holds no more than
  the heading and its line, has `position: sticky`.
- The link of a story on the map holds everything in the story's row.
- Rows of at least 56 px say so with `min-height`, on the row or on something in it.
- "Back to the map" keeps the row clear of the heading with `scroll-margin-top` on
  the place it leads to, or `scroll-padding-top` on <html>.

Colors, borders and spacing are checked at the demo.
"""

import re

import pytest
from styled_page import StyledPage, measure_brightness, measure_contrast
from test_open_step import claim, start_run
from test_story_explains_itself import TIME
from test_story_opens_from_the_map import (
    BOLD_LINES,
    EFFORT,
    busy_factory,  # noqa: F401
    find_back_id,
    find_entry_id,
    find_row,
    load_page,
)
from test_story_path import move_to
from test_what_we_are_building import (
    TITLE,
    add,
    describe,
    merge_story,
    propose,
    read_between,
    read_part,
)

from factory import ledger
from factory.status_page import write_status_page

LINES = {
    TITLE: "Your goals, the efforts that work toward them, and all their stories. "
    "Tap a story to open it.",
    "Waiting on you": "What needs your answer before it can go on.",
    "Blocked": "What is stuck or doesn't match git, and why.",
    "Running": "What the factory is working on now, or will start next.",
    "Changed so far": "What has happened in the factory, newest first.",
    "Cost by workstream": "What everything has cost so far.",
    "Cost by story": "What each story has cost.",
    "Cost by stage": "What each kind of work has cost.",
}
EXAMPLES_LINE = "How many hidden tests passed for each effort."
COUNTS = (
    r"6 stories in this effort 1 merged, 4 under way, 1 ended without merging\. "
    r"Merged means finished and part of your factory\."
)
PHONE = (360, 740)
PHONE_ON_ITS_SIDE = (740, 360)
COMPUTER = (1280, 900)
LONG_WORD = "Rindfleischetikettierung" * 4
ROW_HEIGHT = 56
SCROLLS = ("auto", "scroll")
DEVICE_FONTS = r"system-ui|-apple-system|ui-sans-serif|sans-serif"


@pytest.fixture
def open_page(busy_factory):  # noqa: F811
    """Give the full page on one screen, with a story opened or not."""
    write_status_page(busy_factory.runner, busy_factory.config.status_page)
    source = busy_factory.config.status_page.read_text()

    def open_on(size=PHONE, opened_id=None, is_dark=False):
        return StyledPage(source, opened_id, size, is_dark)

    return open_on


def list_tags(page, *tags):
    return [element for element in page.shown if element.tag in tags]


def list_steps(page, entry_id):
    [path] = [e for e in page.find(entry_id).list_elements() if e.is_path()]
    return [child for child in path.children if not isinstance(child, str)]


def list_sizes(page, pattern, within=None):
    """List the text sizes of every place that shows this."""
    places = page.find_holders(pattern, within)
    return {page.read_font_size(holder) for place in places for holder in place}


def find_sticky(page, heading):
    """Return what holds a section heading in place while its section scrolls by."""
    for element in page.list_with_ancestors(heading):
        if page.read(element, "position") == "sticky":
            return element
    return None


def test_an_empty_section_still_has_its_line(factory):
    """An empty section has no line, or an empty "Done" is still shown."""
    text = load_page(factory).read_shown()

    for title in (TITLE, "Waiting on you", "Blocked", "Running"):
        assert f"{title} {LINES[title]} Nothing." in text
    # The last one is the list of changes.
    assert text.count("Nothing.") == 5
    assert "Done" not in text


def test_what_is_not_a_story_has_no_story_label(factory):
    """A proposal, a hidden test or a stray branch looks like an approved story."""
    effort_id = add(factory, "epic", "Lantern")
    story_id = add(factory, "story", "Kettle", effort_id)
    example_id = ledger.add_example_outcome(
        factory.owner, effort_id, factory.person_id, "Adding works"
    )
    move_to(factory, "building")
    run_id = start_run(factory, story_id, claim(factory))
    ledger.store_example_test(factory.runner, example_id, run_id, "assert True")
    propose(factory, "story", "Violin", effort_id)
    stray = {"story_id": None, "detail": "Branch story-9 belongs to no story"}
    ledger.record_drift(factory.runner, [stray])

    text = load_page(factory).read_shown()
    waiting = f"Waiting on you {LINES['Waiting on you']}"
    assert f"{waiting} New story: Violin · from" in text
    assert re.search(r'decline p\d+ "reason" Confirm a hidden test · for', text), text
    assert f"Blocked {LINES['Blocked']} Git · doesn't match git" in text
    assert "Story Kettle · by the lead" in text
    examples = f"Hidden examples {EXAMPLES_LINE} Lantern: 0 passed, 0 failed"
    assert examples in text


def test_an_effort_with_one_story_says_1_story(factory):
    """The page says "1 stories", or an effort without stories explains merging."""
    goal_id = add(factory, "goal", "Harbor")
    effort_id = add(factory, "epic", "Lantern", goal_id)
    add(factory, "epic", "Walnut", goal_id)
    add(factory, "story", "Kettle", effort_id)
    merge_story(factory)

    text = read_part(factory).text
    assert read_between(text, describe("Lantern"), "You get kettle.").strip() == (
        "1 story in this effort 1 merged, 0 under way. "
        "Merged means finished and part of your factory. Story merged"
    )
    assert read_between(text, describe("Walnut")).strip() == "No stories yet"


def test_every_text_on_the_page_has_its_size(open_page):
    """A heading or a line is too small, or grey text is as large as the rest."""
    page = open_page()

    assert {page.read_font_size(title) for title in list_tags(page, "h1")} == {28}
    assert {page.read_font_size(title) for title in list_tags(page, "h2")} == {24}
    small = [
        *map(re.escape, LINES.values()),
        COUNTS,
        TIME,
        r"Story merged",
        r"Story Step 5 of 7: Pull request and demo, waiting on you",
        r"still to come",
    ]
    assert {text: list_sizes(page, text) for text in small} == {
        text: {14} for text in small
    }
    assert {page.read_font_size(cell) for cell in list_tags(page, "th", "td")} == {14}
    for name in BOLD_LINES:
        assert list_sizes(page, name, within=find_row(page, name)) == {14}
    for label, name in (("Goal", "Harbor"), ("Effort", "Sums"), ("Story", "Kettle ·")):
        for place in page.find_holders(rf"\b{label} {name}"):
            assert page.read_font_size(place[0]) == 14, f"The label {label}"
            assert page.read_font_size(place[1]) >= 16, f"The name {name}"
    reading = [
        *map(re.escape, BOLD_LINES.values()),
        r"Why harbor matters\.",
        r"Please try it",
        r"Cents are cut off",
        r"Numbers are added",
        r"factory approve j\d+",
        r"factory decline j\d+ \"reason\"",
        r"factory run",
        r"main already has this story's work",
    ]
    for text in reading:
        assert min(list_sizes(page, text)) >= 16, f"{text} is too small"
    sizes = {holder: page.read_font_size(holder) for holder in page.list_text_holders()}
    tiny = [holder.read_text() for holder, size in sizes.items() if size < 14]
    assert not tiny


@pytest.mark.parametrize("name", ["Kettle", "Violin", "Saddle", "Teapot"])
def test_the_name_of_an_opened_story_is_the_title(open_page, name):
    """An opened story has "Factory status" as its title, or loses a label."""
    entry_id = find_entry_id(open_page(), name)
    page = open_page(opened_id=entry_id)

    [[label, title, *_]] = page.find_holders(rf"\bStory {name} ·")
    assert page.read_font_size(label) == 14
    assert page.read_font_size(title) == 28
    assert list_sizes(page, "^Factory status") == {16}
    assert page.find_holders(re.escape(f"Effort: {EFFORT}"))
    assert min(map(page.read_font_size, page.list_text_holders())) >= 14


def test_the_content_is_one_narrow_column(open_page):
    """A part of the page is wider than the rest on a computer."""
    page = open_page(COMPUTER)

    entries = [page.find(find_entry_id(page, name)) for name in BOLD_LINES]
    rows = [find_row(page, name) for name in BOLD_LINES]
    tables = list_tags(page, "table")
    assert len(tables) == 3
    for element in [*list_tags(page, "h1", "h2"), *entries, *rows, *tables]:
        width = page.read_column_width(element)
        assert width <= 560, f"{width} px for {element.read_text()[:100]}"


def test_a_long_word_does_not_make_a_phone_scroll_sideways(factory):
    """A long name pushes the page wider than a phone, or a card scrolls."""
    goal_id = add(factory, "goal", f"Goal{LONG_WORD}")
    effort_id = add(factory, "epic", f"Effort{LONG_WORD}", goal_id)
    story_id = add(factory, "story", f"Story{LONG_WORD}", effort_id)
    move_to(factory, "building")
    start_run(factory, story_id, claim(factory), estimated_cost_usd="0.30")
    write_status_page(factory.runner, factory.config.status_page)
    page = StyledPage(factory.config.status_page.read_text(), size=PHONE)

    tables = list_tags(page, "table")
    in_tables = {element for table in tables for element in table.list_elements()}
    for [holder, *_] in page.find_holders(rf"\S*{LONG_WORD}\S*"):
        can_break = (
            page.read_inherited(holder, "overflow-wrap") in ("anywhere", "break-word")
            or page.read_inherited(holder, "word-break") == "break-word"
        )
        where = [e.tag for e in page.list_with_ancestors(holder)]
        assert can_break or holder in in_tables, f"A long word can't break in {where}"
    scrolling = [e for e in page.shown if page.read(e, "overflow-x") in SCROLLS]
    assert len(tables) == 3
    for table in tables:
        assert set(page.list_with_ancestors(table)) & set(scrolling)
    for element in scrolling:
        assert set(element.list_elements()) & set(tables), "Something else scrolls"


def test_a_section_heading_stays_while_its_section_scrolls_by(open_page):
    """The heading scrolls away, or fills a phone that lies on its side."""
    page = open_page()
    headings = list_tags(page, "h2")
    assert len(headings) == len(LINES)
    for heading in headings:
        title = heading.read_text()
        sticky = find_sticky(page, heading)
        assert sticky, f"{title} scrolls away"
        assert page.read_length(sticky, "top") == 0
        only_heading = (title, f"{title} {LINES[title]}")
        assert sticky.read_text() in only_heading, "More than the heading stays"
        # It leaves together with the element around it.
        around = page.parents[sticky]
        assert around.read_text() not in only_heading, f"{title} leaves too early"
        for element in page.list_ancestors(sticky):
            if element.tag not in ("html", "body", "page"):
                for side in ("overflow-x", "overflow-y"):
                    assert page.read(element, side) in (None, "visible", "clip")

    low_page = open_page(PHONE_ON_ITS_SIDE)
    for heading in list_tags(low_page, "h2"):
        assert not find_sticky(low_page, heading), "The heading fills a low screen"


def test_back_to_the_map_keeps_the_row_clear_of_the_heading(open_page):
    """The section heading covers the row that the owner came from."""
    for name in BOLD_LINES:
        page = open_page()
        back_id = find_back_id(page, find_entry_id(page, name))
        page = open_page(opened_id=back_id)
        room = page.read_length(page.find(back_id), "scroll-margin-top") or 0
        room += page.read_length(page.html, "scroll-padding-top") or 0
        # The heading of the map needs two lines of 24 px on this screen.
        assert room >= 2 * 24, f"{name} has {room} px for the heading above it"


def test_the_whole_row_of_a_story_on_the_map_can_be_tapped(open_page):
    """Only the name can be tapped, or the row is too low for a thumb."""
    page = open_page()

    for name in BOLD_LINES:
        row = find_row(page, name)
        [link] = [element for element in row.list_elements() if element.tag == "a"]
        assert link.read_text() == row.read_text(), "A part of the row is no link"
        displays = {page.read(link, "display"), page.read(row, "display")}
        assert displays & {"block", "flex", "grid"}, "The link is only its text"
        assert page.read_least_height(row) >= ROW_HEIGHT
        [holder] = page.find_holders(rf"{name}\s*$", within=row)[0]
        between = page.list_with_ancestors(holder)
        for element in between[: between.index(link) + 1]:
            # A browser underlines a link unless the page says otherwise.
            line = page.read(element, "text-decoration") or (
                "underline" if element is link else "none"
            )
            assert "underline" not in line, f"{name} is underlined"


def test_steps_are_high_rows_only_in_an_opened_story(open_page):
    """The steps are hard to tap, or make every card on the page long."""
    home = open_page()

    for name in ("Kettle", "Anchor", "Opener"):
        entry_id = find_entry_id(home, name)
        opened = open_page(opened_id=entry_id)
        for step in list_steps(opened, entry_id):
            assert opened.read_least_height(step) >= ROW_HEIGHT, step.read_text()
        # Home shows no steps of Opener, because it is finished.
        for step in list_steps(home, entry_id) if name != "Opener" else ():
            assert home.read_least_height(step) < ROW_HEIGHT, step.read_text()


def test_the_font_is_the_devices_own_without_ibm_plex_sans(open_page):
    """A part of the page has another font, or the page brings a font along."""
    page = open_page()

    for holder in page.list_text_holders():
        # The story doesn't say whether commands keep their own font.
        if holder.tag != "code":
            fonts = page.read_inherited(holder, "font-family") or ""
            first, *others = [font.strip(" \"'") for font in fonts.split(",")]
            assert first == "IBM Plex Sans", f"{fonts!r}: {holder.read_text()[:100]}"
            assert any(re.fullmatch(DEVICE_FONTS, font) for font in others), fonts
    sheets = [" ".join(e.children) for e in page.elements if e.tag == "style"]
    assert not re.search(r"@font-face|@import|url\(", " ".join(sheets))


@pytest.mark.parametrize("is_dark", [False, True], ids=["light", "dark"])
@pytest.mark.parametrize("name", [None, "Kettle"], ids=["home", "opened"])
def test_all_text_stands_out_in_light_and_dark(open_page, name, is_dark):
    """Grey or blue text is too faint, or the page ignores the dark setting."""
    opened_id = find_entry_id(open_page(), name) if name else None
    page = open_page(opened_id=opened_id, is_dark=is_dark)

    # The new words are there to be checked too.
    new_words = r"\bStory Kettle ·" if name else COUNTS
    assert page.find_holders(new_words)
    body = page.find_holders("Factory status")[0][0]
    text, ground = page.read_text_color(body), page.read_background_color(body)
    is_light_on_dark = measure_brightness(text) > measure_brightness(ground)
    assert is_light_on_dark == is_dark
    for heading in list_tags(page, "h2"):
        assert page.read_text_color(heading) == text, "A heading has another color"
    for holder in page.list_text_holders():
        colors = page.read_text_color(holder), page.read_background_color(holder)
        contrast = measure_contrast(*colors)
        shown = f"{holder.tag}: {holder.read_text()[:100]}"
        assert contrast >= 4.5, f"{contrast:.2f} to 1 for {shown}"
        for element in page.list_with_ancestors(holder):
            assert page.read(element, "opacity") in (None, "1"), f"Faded: {shown}"
