"""Works out what a browser shows of the status page, from the page's own styles.

No browser runs here and no script does. This reads the saved page and decides which
elements are hidden, for the address "page.html" or "page.html#some-id".

- Only `display: none` and the `hidden` attribute hide something. Text that is only
  made transparent, moved away or covered counts as shown.
- A closed step counts as shown, because the owner can open it.
- Selectors can use tags, classes, ids, attributes, the combinators, and the pseudo
  classes below. Any other one, or nested rules, stops the test with a message, but
  only in a rule that sets `display`.
"""

import re

from test_open_step import AttributeParser
from test_story_path import Element

RULE = re.compile(r"\s*([^{};]+)\{")
DISPLAY = re.compile(
    r"(?:^|;)\s*display\s*:\s*([\w-]+)[^;]*?(!\s*important)?\s*(?=;|$)"
)
BRACKETS = re.compile(r":(not|is|where|has)\(([^()]*)\)|\[([^\[\]]*)\]")
LAST_PART = re.compile(r"(?:(.*?)(\s*[>+~]\s*|\s+))?([^\s>+~]+)")
SIMPLE = re.compile(r"\*|::?[\w-]+|[.#]?[\w-]+")
ATTRIBUTE = re.compile(r"\s*([\w-]+)\s*(?:([~|^$*]?=)\s*[\"']?(.*?)[\"']?\s*)?")
NEVER_SHOWN = {"head", "title", "style", "script", "template"}
NEVER_NOW = {":hover", ":focus", ":focus-visible", ":focus-within", ":active"}
NEVER_NOW |= {":visited", ":target-within"}
COMPARISONS = {
    "=": lambda value, wanted: value == wanted,
    "^=": lambda value, wanted: value.startswith(wanted),
    "$=": lambda value, wanted: value.endswith(wanted),
    "*=": lambda value, wanted: wanted in value,
    "~=": lambda value, wanted: wanted in value.split(),
    "|=": lambda value, wanted: value == wanted or value.startswith(f"{wanted}-"),
}


class ShownPage:
    """A saved page in a browser. An old browser is one that doesn't know :has()."""

    def __init__(self, source, is_old_browser=False):
        parser = AttributeParser()
        parser.feed(source)
        self.root = parser.open_elements[0]
        self.root.attributes = {}
        self.is_old_browser = is_old_browser
        self.elements = self.root.list_elements()
        self.parents = {
            child: element
            for element in self.elements
            for child in element.children
            if isinstance(child, Element)
        }
        # What stood between brackets in the selectors, by its number.
        self.bracketed = []
        self.opened = None
        self.rules = [
            rule
            for element in self.elements
            if element.tag == "style"
            for rule in self._read_rules("".join(element.children))
        ]

    def find(self, element_id):
        """Return the only element with this id."""
        found = [e for e in self.elements if e.attributes.get("id") == element_id]
        assert len(found) == 1, f"{len(found)} elements have the id {element_id!r}"
        return found[0]

    def list_ancestors(self, element):
        ancestors = []
        while element := self.parents.get(element):
            ancestors.append(element)
        return ancestors

    def list_shown(self, element_id=None):
        """List the elements that are shown when the address ends with this id."""
        self.opened = self.find(element_id) if element_id else None
        hidden = {element for element in self.elements if self._is_hidden(element)}
        return [
            element
            for element in self.elements
            if not hidden & {element, *self.list_ancestors(element)}
        ]

    def read_shown(self, element_id=None, within=None):
        """Return the text that is shown, of the page or within one element."""
        shown = set(self.list_shown(element_id))
        return " ".join(" ".join(self._list_texts(within or self.root, shown)).split())

    def _list_texts(self, element, shown):
        for child in element.children:
            if isinstance(child, str) and element in shown:
                yield child
            elif isinstance(child, Element):
                yield from self._list_texts(child, shown)

    def _is_hidden(self, element):
        if element.tag in NEVER_SHOWN:
            return True
        # Styles win over the attribute, as they do in a browser.
        winner = ((False, (-1,), -1), "none" if "hidden" in element.attributes else "")
        for number, (selectors, display, is_important) in enumerate(self.rules):
            weight = self._weigh(element, selectors)
            if weight is not None:
                winner = max(winner, ((is_important, weight, number), display))
        own = DISPLAY.search(element.attributes.get("style") or "")
        if own and (own[2] or not winner[0][0]):
            return own[1] == "none"
        return winner[1] == "none"

    def _read_rules(self, sheet):
        """List the selectors, display and importance of the rules that set display."""
        sheet = re.sub(r"/\*.*?\*/", " ", sheet, flags=re.DOTALL)
        rules, position = [], 0
        while found := RULE.search(sheet, position):
            end = self._find_end(sheet, found.end())
            prelude, block = found[1].strip(), sheet[found.end() : end]
            position = end + 1
            if prelude.startswith("@"):
                rules += self._read_rules(block) if self._applies(prelude) else []
            else:
                assert "{" not in block, f"These tests can't read nested rules: {block}"
                rules += self._read_rule(prelude, block)
        return rules

    def _find_end(self, sheet, position):
        depth = 1
        while depth:
            brace = re.compile(r"[{}]").search(sheet, position)
            assert brace, "The style sheet has a brace that is never closed"
            depth += 1 if brace[0] == "{" else -1
            position = brace.end()
        return position - 1

    def _applies(self, prelude):
        if prelude.startswith("@supports") and ":has" in prelude:
            is_negated = re.match(r"@supports\s*\(?\s*not\b", prelude) is not None
            return self.is_old_browser == is_negated
        return re.match(r"@(supports|layer|media(?!\s+print))\b", prelude) is not None

    def _read_rule(self, selectors, block):
        # A browser drops the whole rule if it doesn't know one of its selectors.
        is_dropped = ":target-within" in selectors
        is_dropped |= self.is_old_browser and ":has(" in selectors
        displays = DISPLAY.findall(block)
        if is_dropped or not displays:
            return []
        display, important = displays[-1]
        return [(self._replace_brackets(selectors), display, important != "")]

    def _replace_brackets(self, text):
        """Replace what is in brackets by a number, from the inside out."""
        while found := BRACKETS.search(text):
            self.bracketed.append(found.groups())
            number = f":number-{len(self.bracketed) - 1}"
            text = text[: found.start()] + number + text[found.end() :]
        return " ".join(text.split())

    def _weigh(self, element, selectors, scope=None):
        """Return the weight of the heaviest selector that matches, or None."""
        weights = [
            self._weigh_selector(selector)
            for selector in selectors.split(",")
            if self._matches(element, selector.strip(), scope)
        ]
        return max(weights, default=None)

    def _weigh_selector(self, selector):
        total = (0, 0, 0)
        for simple in SIMPLE.findall(selector):
            weight = self._weigh_simple(simple)
            total = tuple(map(sum, zip(total, weight, strict=True)))
        return total

    def _weigh_simple(self, simple):
        if simple.startswith(":number-"):
            name, inside, _ = self._look_up(simple)
            if name == "where":
                return (0, 0, 0)
            if name:
                options = self._replace_brackets(inside).split(",")
                return max(map(self._weigh_selector, options))
        if simple == "*":
            return (0, 0, 0)
        is_tag = simple[0] not in "#.:" or simple.startswith("::")
        return (int(simple[0] == "#"), int(simple[0] != "#" and not is_tag), is_tag)

    def _look_up(self, simple):
        return self.bracketed[int(simple.removeprefix(":number-"))]

    def _matches(self, element, selector, scope):
        found = LAST_PART.fullmatch(selector)
        assert found, f"These tests can't read the selector {selector!r}"
        before, link, last = found.groups()
        simples = SIMPLE.findall(last)
        assert "".join(simples) == last, f"These tests can't read {last!r}"
        if not all(self._matches_simple(element, simple, scope) for simple in simples):
            return False
        return link is None or any(
            self._matches(other, before, scope)
            for other in self._list_linked(element, link.strip())
        )

    def _list_linked(self, element, link):
        """List the elements that may stand before a combinator."""
        if link == "":
            return self.list_ancestors(element)
        if link == ">":
            return self.list_ancestors(element)[:1]
        siblings = self._list_siblings(element)
        before = siblings[: siblings.index(element)]
        return before[-1:] if link == "+" else before

    def _list_siblings(self, element):
        parent = self.parents.get(element)
        children = parent.children if parent else [element]
        return [child for child in children if isinstance(child, Element)]

    def _matches_simple(self, element, simple, scope):
        if simple.startswith(":number-"):
            return self._matches_brackets(element, *self._look_up(simple), scope)
        if simple.startswith(":"):
            return self._matches_pseudo_class(element, simple, scope)
        if simple.startswith("."):
            return simple[1:] in (element.attributes.get("class") or "").split()
        if simple.startswith("#"):
            return simple[1:] == element.attributes.get("id")
        return simple in ("*", element.tag)

    def _matches_pseudo_class(self, element, name, scope):
        # A pseudo element, such as ::marker, is never the element itself.
        if name.startswith("::") or name in NEVER_NOW:
            return False
        answers = {
            ":target": lambda: element is self.opened,
            ":scope": lambda: element is scope,
            ":root": lambda: element.tag == "html",
            ":link": lambda: element.tag == "a" and "href" in element.attributes,
            ":first-child": lambda: self._list_siblings(element)[0] is element,
            ":last-child": lambda: self._list_siblings(element)[-1] is element,
        }
        answers[":any-link"] = answers[":link"]
        assert name in answers, f"These tests can't read the pseudo class {name}"
        return answers[name]()

    def _matches_brackets(self, element, name, inside, attribute, scope):
        if attribute is not None:
            return self._matches_attribute(element, attribute)
        inside = self._replace_brackets(inside)
        if name == "has":
            return any(self._has(element, part.strip()) for part in inside.split(","))
        is_match = self._weigh(element, inside, scope) is not None
        return is_match != (name == "not")

    def _has(self, element, selector):
        around = element
        if selector[0] in "+~":
            around = self.parents.get(element, element)
        return any(
            self._matches(other, f":scope {selector}", element)
            for other in around.list_elements()[1:]
        )

    def _matches_attribute(self, element, attribute):
        found = ATTRIBUTE.fullmatch(attribute)
        assert found, f"These tests can't read [{attribute}]"
        name, comparison, wanted = found.groups()
        if name not in element.attributes or comparison is None:
            return name in element.attributes
        return COMPARISONS[comparison](element.attributes[name] or "", wanted)
