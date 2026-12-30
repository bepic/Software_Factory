"""Finds the card "Claude plan left" on the saved page, and says what it should read.

No browser runs here and no script does. The tests expect:

- The card is one element. Its text starts with "Claude plan left" and ends with the
  sentence about Copilot.
- A bar has no words of its own. Its filled part is an element whose `width` is the
  share that is left, such as `width: 92%`, and whose background is green or yellow.
- Each line is in an element that starts a new line: a <div>, a <p>, or something with
  `display: block`, `flex` or `grid`.
"""

import re

from test_open_step import INLINE_TAGS

TITLE = "Claude plan left"
COPILOT = (
    "Copilot: the page can show what was charged, not how much of that plan is left."
)
BARS = {"five_hour": "Next few hours", "seven_day": "This week"}
REFILLED = "Refilled since the last report. No new number yet."
TOO_EARLY = "Too early to say if it lasts until then."
LASTS = "At your pace so far, it lasts until then."
ANY_PACE = (
    rf"(?:{re.escape(TOO_EARLY)}|{re.escape(LASTS)}|"
    r"At your pace so far, it runs out [\w ]+ at about [\d:]+ [AP]M\.)"
)


def find_card(page):
    found = [
        element
        for element in page.elements
        if element.read_text().startswith(TITLE)
        and element.read_text().endswith(COPILOT)
    ]
    assert found, f'The page has no card "{TITLE}"'
    # The elements around it come first.
    return found[-1]


def read_card(page):
    return page.read_shown(within=find_card(page))


def show_clock(moment):
    """Return a time such as "1:40 PM" or "6 PM"."""
    return moment.strftime("%-I:%M %p" if moment.minute else "%-I %p")


def show_refill(moment, now):
    days = (moment.date() - now.date()).days
    if days == 0:
        day = "today"
    else:
        day = moment.strftime("%A" if days <= 6 else "%b %-d")
    return f"Refills {day} at {show_clock(moment)}."


def list_lines(page):
    """List what stands in elements that start a new line."""
    return [
        element.read_text()
        for element in page.shown
        if element.tag not in INLINE_TAGS
        or page.read(element, "display") in ("block", "flex", "grid")
    ]


def find_fill(page, percentage):
    """Return the filled part of the bar that shows this percentage."""
    found = [
        element
        for element in find_card(page).list_elements()
        if element in page.shown
        and re.fullmatch(rf"{percentage}(\.0+)?%", page.read(element, "width") or "")
    ]
    assert len(found) == 1, f"{len(found)} elements are {percentage}% wide, not one"
    return found[0]
