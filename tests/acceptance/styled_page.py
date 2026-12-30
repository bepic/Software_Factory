"""Works out sizes and colors on the status page, from the page's own styles.

No browser runs here. This builds on shown_page.py, and reads the page for one screen
size, in light or dark, at the address "page.html" or "page.html#some-id".

- It reads only the properties in PROPERTIES, by these names or the shorthands in
  _expand. Other ones, such as max-inline-size, count as not set.
- Lengths can use px, rem, em, %, vw, vh, calc(), min(), max() and clamp().
- Colors can be hexadecimal or rgb(), and can come from var() and light-dark(). The
  page has to set its text, link and background colors itself.
- @media can ask for the width, height, orientation and color scheme.
- Anything else stops the test with a message that says what can't be read.
"""

import operator
import re

from shown_page import ShownPage

PROPERTIES = {
    "background",
    "box-sizing",
    "color",
    "color-scheme",
    "display",
    "font-family",
    "font-size",
    "height",
    "max-width",
    "min-height",
    "min-width",
    "opacity",
    "overflow-wrap",
    "overflow-x",
    "overflow-y",
    "padding-left",
    "padding-right",
    "position",
    "scroll-margin-top",
    "scroll-padding-top",
    "text-decoration",
    "top",
    "width",
    "word-break",
}
OTHER_NAMES = {
    "background-color": "background",
    "text-decoration-line": "text-decoration",
    "word-wrap": "overflow-wrap",
}
DECLARATION = re.compile(r"(?:^|;)\s*([\w-]+)\s*:\s*([^;]+)")
FONT = re.compile(r"(?:.*?\s)?((?:[\d.]+[a-z%]+|\w+\(.*?\)))(?:\s*/\s*\S+)?\s+(\D.*)")
VARIABLE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,((?:[^()]|\([^()]*\))*))?\)")
ONE_COLOR = r"((?:[^(),]|\([^()]*\))+)"
LIGHT_DARK = re.compile(rf"light-dark\({ONE_COLOR},{ONE_COLOR}\)")
LENGTH = re.compile(r"(\d*\.?\d+)(px|rem|em|%|[ds]?vw|[ds]?vh)")
ARITHMETIC = re.compile(r"(?:[\d.\s()+*/,-]|\bmin\b|\bmax\b|\bclamp\b)+")
HEXADECIMAL = re.compile(r"#([0-9a-f]{6}|[0-9a-f]{3})(?![0-9a-f])", re.IGNORECASE)
RGB = re.compile(r"rgb\(\s*(\d+)[\s,]+(\d+)[\s,]+(\d+)\s*\)")
COMPARED_SIZE = re.compile(r"(width|height)\s*([<>]=?)\s*(\S+)")
SIZE_COMPARISONS = {
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
NO_LENGTH = (None, "none", "auto", "fit-content", "max-content", "min-content")
# What a browser does when the page doesn't set a size.
BROWSER_SIZE = 16
BROWSER_CODE_SIZE = 13
TAG_SIZES = {"h1": "2em", "h2": "1.5em", "h3": "1.17em", "small": "0.83em"}
KEEPS_PARENT = (None, "inherit", "unset", "currentcolor", "currentColor")


def split_values(value):
    """Split at the spaces that are not between brackets."""
    return re.findall(r"(?:[^\s()]|\((?:[^()]|\([^()]*\))*\))+", value)


def measure_brightness(color):
    """Return the relative luminance, as WCAG 2 defines it."""
    shares = [part / 255 for part in color]
    red, green, blue = (
        share / 12.92 if share <= 0.04045 else ((share + 0.055) / 1.055) ** 2.4
        for share in shares
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def measure_contrast(first, second):
    darker, lighter = sorted(map(measure_brightness, (first, second)))
    return (lighter + 0.05) / (darker + 0.05)


def parse_color(value):
    assert "gradient" not in value, f"These tests can't read the color {value!r}"
    if found := HEXADECIMAL.search(value):
        digits = found[1] if len(found[1]) == 6 else "".join(d * 2 for d in found[1])
        return tuple(int(digits[start : start + 2], 16) for start in (0, 2, 4))
    found = RGB.search(value)
    assert found, f"These tests can't read the color {value!r}"
    return tuple(map(int, found.groups()))


class StyledPage(ShownPage):
    """A saved page on one screen."""

    def __init__(self, source, opened_id=None, size=(360, 740), is_dark=False):
        self.width, self.height = size
        self.is_dark = is_dark
        self.styles = []
        self.cascaded = {}
        super().__init__(source)
        self.shown = self.list_shown(opened_id)
        self.html = next(e for e in self.elements if e.tag == "html")

    def list_with_ancestors(self, element):
        return [element, *self.list_ancestors(element)]

    def find_holders(self, pattern, within=None):
        """List the elements that hold the words of each place that matches."""
        words = list(self._list_words(within or self.root, set(self.shown)))
        text, starts = "", []
        for word, _ in words:
            starts.append(len(text))
            text += f"{word} "
        found = [
            [
                holder
                for start, (word, holder) in zip(starts, words, strict=True)
                if start < match.end() and start + len(word) > match.start()
            ]
            for match in re.finditer(pattern, text)
        ]
        assert found, f"{pattern!r} is not shown in: {text[:1500]}"
        return found

    def list_text_holders(self):
        """List the elements that show text of their own."""
        return list(
            dict.fromkeys(e for _, e in self._list_words(self.root, set(self.shown)))
        )

    def read(self, element, name):
        """Return what the page sets for this element itself, or None."""
        if element not in self.cascaded:
            self.cascaded[element] = self._cascade(element)
        found = self.cascaded[element].get(name)
        return self._fill_in(element, found[1]) if found else None

    def read_inherited(self, element, name):
        for holder in self.list_with_ancestors(element):
            value = self.read(holder, name)
            if value not in KEEPS_PARENT:
                return value
        return None

    def read_length(self, element, name):
        """Return a length in px. A percentage is taken from the screen's width."""
        value = self.read(element, name)
        if value in NO_LENGTH:
            return None
        return self._measure(value, self.read_font_size(element), self.width)

    def read_font_size(self, element):
        parent = self.parents.get(element)
        inherited = self.read_font_size(parent) if parent else BROWSER_SIZE
        value = self.read(element, "font-size")
        if value is None and element.tag == "code" and not self._sets_size(element):
            return BROWSER_CODE_SIZE
        if value in KEEPS_PARENT:
            value = TAG_SIZES.get(element.tag, "1em")
        is_root = element.tag in ("page", "html")
        root_size = BROWSER_SIZE if is_root else self.read_font_size(self.html)
        return round(self._measure(value, inherited, inherited, root_size), 2)

    def read_column_width(self, element):
        """Return the most room this element can have, in px."""
        widths = [self.width]
        for holder in self.list_with_ancestors(element):
            for name in ("max-width", "width"):
                width = self.read_length(holder, name)
                if width is not None:
                    widths.append(width - self._read_inner_padding(holder))
        return min(widths)

    def read_least_height(self, row):
        """Return the largest height that the row, or something in it, asks for."""
        heights = [
            self.read_length(element, name) or 0
            for element in row.list_elements()
            if element in self.shown
            for name in ("min-height", "height")
        ]
        return max(heights)

    def read_text_color(self, element):
        for holder in self.list_with_ancestors(element):
            value = self.read(holder, "color")
            if value not in KEEPS_PARENT:
                return parse_color(value)
            is_link = holder.tag == "a" and "href" in holder.attributes
            assert value or not is_link, "The page sets no color for a link"
        raise AssertionError("The page sets no text color")

    def read_background_color(self, element):
        for holder in self.list_with_ancestors(element):
            value = self.read(holder, "background")
            if value not in (None, "none", "transparent"):
                return parse_color(value)
        raise AssertionError("The page sets no background color")

    def _list_words(self, element, shown):
        for child in element.children:
            if not isinstance(child, str):
                yield from self._list_words(child, shown)
            elif element in shown:
                yield from ((word, element) for word in child.split())

    def _sets_size(self, element):
        holders = self.list_with_ancestors(element)
        return any(self.read(holder, "font-size") for holder in holders)

    def _read_inner_padding(self, element):
        if self.read(element, "box-sizing") != "border-box":
            return 0
        sides = ("padding-left", "padding-right")
        return sum(self.read_length(element, side) or 0 for side in sides)

    def _read_rule(self, selectors, block):
        # A browser drops the whole rule if it doesn't know one of its selectors.
        declared = self._list_declarations(block)
        if declared and ":target-within" not in selectors:
            self.styles.append((self._replace_brackets(selectors), declared))
        return super()._read_rule(selectors, block)

    def _list_declarations(self, block):
        """List the name, value and importance of what this file can read."""
        declared = []
        for name, text in DECLARATION.findall(block):
            value, important, _ = text.partition("!")
            for real_name, real_value in self._expand(name, value.strip()).items():
                if real_name in PROPERTIES or real_name.startswith("--"):
                    declared.append((real_name, real_value, important != ""))
        return declared

    def _expand(self, name, value):
        """Split a shorthand into the properties that this file reads."""
        parts = split_values(value) or [""]
        if name == "font":
            found = FONT.fullmatch(value)
            if not found:
                return {"font-size": value, "font-family": value}
            return {"font-size": found[1], "font-family": found[2]}
        if name == "overflow":
            return {"overflow-x": parts[0], "overflow-y": parts[-1]}
        if name == "padding":
            right = parts[1] if len(parts) > 1 else parts[0]
            left = parts[3] if len(parts) > 3 else right
            return {"padding-left": left, "padding-right": right}
        if name == "padding-inline":
            return {"padding-left": parts[0], "padding-right": parts[-1]}
        if name in ("scroll-margin", "scroll-padding"):
            return {f"{name}-top": parts[0]}
        if name == "inset":
            return {"top": parts[0]}
        return {OTHER_NAMES.get(name, name): value}

    def _cascade(self, element):
        """Return the winning value of each property, with its weight."""
        winners = {}
        own = self._list_declarations(element.attributes.get("style") or "")
        matches = [
            (self._weigh(element, selectors), declared)
            for selectors, declared in self.styles
        ]
        # Styles on the element itself win from every selector.
        for weight, declared in [*matches, ((9, 0, 0), own)]:
            for name, value, is_important in declared if weight is not None else ():
                rank = (is_important, weight)
                if name not in winners or rank >= winners[name][0]:
                    winners[name] = (rank, value)
        return winners

    def _fill_in(self, element, value):
        """Replace var() and light-dark() by what they stand for here."""

        def read_variable(found):
            variable = self.read_inherited(element, found[1]) or found[2]
            assert variable, f"The page uses {found[1]} without setting it"
            return variable

        while VARIABLE.search(value):
            value = VARIABLE.sub(read_variable, value)
        if "light-dark(" in value:
            number = 2 if self._is_dark_at(element) else 1
            value = LIGHT_DARK.sub(lambda found: found[number].strip(), value)
        return value.strip()

    def _is_dark_at(self, element):
        schemes = (self.read_inherited(element, "color-scheme") or "light").split()
        return "dark" in schemes and (self.is_dark or "light" not in schemes)

    def _measure(self, value, em, whole, rem=None):
        sizes = {
            "px": 1,
            "em": em,
            "rem": self.read_font_size(self.html) if rem is None else rem,
            "%": whole / 100,
        }

        def convert(found):
            unit = found[2][-2:] if found[2].endswith(("vw", "vh")) else found[2]
            screen = {"vw": self.width / 100, "vh": self.height / 100}
            return f"{float(found[1]) * (sizes | screen)[unit]:f}"

        sum_to_do = LENGTH.sub(convert, value).replace("calc(", "(")
        is_readable = ARITHMETIC.fullmatch(sum_to_do)
        assert is_readable, f"These tests can't read the length {value!r}"
        names = {"min": min, "max": max, "clamp": lambda a, b, c: max(a, min(b, c))}
        return eval(sum_to_do, {"__builtins__": {}}, names)

    def _applies(self, prelude):
        if prelude.startswith("@supports") and re.search(r"\bnot\b", prelude):
            return False
        if not prelude.startswith("@media"):
            return super()._applies(prelude)
        is_readable = not re.search(r"\b(not|or)\b", prelude)
        assert is_readable, f"These tests can't read {prelude!r}"
        return any(
            "print" not in query
            and all(map(self._has_feature, re.findall(r"\(([^()]*)\)", query)))
            for query in prelude.split(",")
        )

    def _has_feature(self, feature):
        sizes = {"width": self.width, "height": self.height}
        if found := COMPARED_SIZE.fullmatch(feature.strip()):
            limit = self._measure_screen(found[3])
            return SIZE_COMPARISONS[found[2]](sizes[found[1]], limit)
        name, _, value = (part.strip() for part in feature.partition(":"))
        limit, _, side = name.partition("-")
        if limit in ("min", "max") and side in sizes:
            wanted = self._measure_screen(value)
            return sizes[side] >= wanted if limit == "min" else sizes[side] <= wanted
        if name == "prefers-color-scheme":
            return value == ("dark" if self.is_dark else "light")
        if name == "orientation":
            return value == ("landscape" if self.width > self.height else "portrait")
        assert name.startswith("prefers-"), f"These tests can't read ({feature})"
        return value == "no-preference"

    def _measure_screen(self, value):
        return self._measure(value, BROWSER_SIZE, self.width, BROWSER_SIZE)
