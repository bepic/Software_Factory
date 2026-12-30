"""Finds the parts of the card "Factory health" on the saved page.

No browser runs here and no script does. shown_page.py works out what is shown. The
tests expect:

- The card is one element. Its text starts with "Factory health", and "Which part
  breaks" is in it.
- A box is a link, whose address is "#" and the id of its description in the card.
- The marks are the characters ✓ and ! in the text of the page.
- The text of a box is in it, or in its aria-label or title.
- "Which part breaks" is the <summary> of a <details> element.
"""

from dataclasses import dataclass

from shown_page import ShownPage
from test_story_path import SEVEN_STEPS, STEPS, Element

from factory.status_page import write_status_page

TITLE = "Factory health"
FOLD = "Which part breaks"


@dataclass(frozen=True)
class Box:
    link: Element
    label: str
    mark: str
    description_id: str

    def has_trouble(self):
        assert "trouble" in self.label, f"The box only says {self.label!r}"
        return "no trouble" not in self.label


def load_source(factory):
    write_status_page(factory.runner, factory.config.status_page)
    return factory.config.status_page.read_text()


def load_page(factory, is_old_browser=False):
    return ShownPage(load_source(factory), is_old_browser)


def find_card(page):
    found = [
        element
        for element in page.elements
        if element.read_text().startswith(TITLE) and FOLD in element.read_text()
    ]
    assert found, f'The page has no card "{TITLE}" with "{FOLD}"'
    # The elements around it come first.
    return found[-1]


def list_boxes(page):
    """List the boxes of the stories, from left to right."""
    inside = find_card(page).list_elements()
    ids = {element.attributes.get("id") for element in inside} - {None}
    boxes = [
        read_box(element)
        for element in inside
        if element.tag == "a" and element.attributes.get("href", "")[1:] in ids
    ]
    assert boxes, "No link in the card leads to a description in it"
    return boxes


def read_box(link):
    names = [
        element.attributes.get(name) or ""
        for element in link.list_elements()
        for name in ("aria-label", "title")
    ]
    label = " ".join([link.read_text(), *names])
    marks = [mark for mark in "✓!" if mark in link.read_text()]
    assert len(marks) == 1, f"A box has the marks {marks}: {label}"
    return Box(link, label, marks[0], link.attributes["href"][1:])


def list_shown_descriptions(page, opened_id=None):
    """List the ids of the descriptions in view, from the oldest story's on."""
    shown = page.list_shown(opened_id)
    ids = [box.description_id for box in list_boxes(page)]
    return [found for found in ids if page.find(found) in shown]


def read_description(page, position=-1):
    """Tap the box at this place, and return what its description says."""
    opened_id = list_boxes(page)[position].description_id
    return page.read_shown(opened_id, within=page.find(opened_id))


def read_card(page):
    return page.read_shown(within=find_card(page))


def find_fold(page):
    folds = [e for e in find_card(page).list_elements() if e.tag == "details"]
    assert len(folds) == 1, f"The card has {len(folds)} folds, not one"
    return folds[0]


def read_fold(page):
    """Return what the fold says about each step."""
    text = find_fold(page).read_text()
    found = SEVEN_STEPS.search(text)
    assert found, f"The seven steps are not there in order: {text}"
    details = [detail.strip(" :") for detail in found.groups()]
    return dict(zip(STEPS.values(), details, strict=True))
