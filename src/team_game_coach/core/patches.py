"""Patch notes as plain lines, each with the headings it sits under."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser


@dataclass(frozen=True)
class Line:
    path: tuple[str, ...]  # headings and parent bullets, outermost first
    text: str
    italic: bool = False  # the whole line is in italics


@dataclass(frozen=True)
class Patch:
    game: str
    title: str
    url: str
    lines: list[Line]


def mentions(name: str, text: str, *, in_sentence: bool = False) -> bool:
    """Match whole words, ignoring case, accents and punctuation.

    With in_sentence, the first letter must be a capital, so the agent Fade
    doesn't match "effects now fade".
    """
    wanted, words = _words(name), _words(text)
    size = len(wanted)
    if not size:
        return False
    for start in range(len(words) - size + 1):
        found = words[start : start + size]
        same = [w.casefold() for w in found] == [w.casefold() for w in wanted]
        if same and (not in_sentence or not found[0][0].islower()):
            return True
    return False


def _words(text: str) -> list[str]:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"['’][sS]\b", "", text)  # Omen's -> Omen
    text = re.sub(r"['’.]", "", text)  # Kai'Sa -> KaiSa, D.Va -> DVa
    return re.findall(r"[^\W_]+", text)


LevelOf = Callable[[int, str], float]
SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer", "button", "blz-button"}
BLOCKS = {"p", "div", "section", "article", "blockquote", "table", "tr", "td", "th", "header"}
HEADINGS = {f"h{n}": n for n in range(1, 7)}
MAX_LABEL = 60


def read_html(html: str, level_of: LevelOf = lambda level, text: level) -> list[Line]:
    reader = _Reader(level_of)
    reader.feed(html)
    reader.close()
    reader.finish()
    return reader.lines


class _Italic(str):
    """Text that was inside <em> or <i>."""


class _Reader(HTMLParser):
    """Relies on headings and lists only, so changes to CSS class names don't matter."""

    def __init__(self, level_of: LevelOf):
        super().__init__(convert_charrefs=True)
        self.lines: list[Line] = []
        self._level_of = level_of
        self._skip: str | None = None
        self._skip_depth = 0
        self._headings: list[tuple[float, str]] = []
        self._heading: int | None = None
        self._heading_text: list[str] = []
        self._labels: list[str] = []  # one per open list
        self._items: list[tuple[int, list[str]]] = []  # open bullets: (list depth, text)
        self._text: list[str] = []  # text outside any bullet
        self._last_was_text = False
        self._italics = 0  # open <em> and <i> tags

    def handle_starttag(self, tag, attrs):
        if self._skip:
            self._skip_depth += tag == self._skip
        elif tag in SKIP:
            self._skip, self._skip_depth = tag, 1
        elif tag in ("em", "i"):
            self._italics += 1
        elif tag in HEADINGS:
            self._flush_text()
            self._italics = 0  # so an unclosed tag can't spread
            self._heading, self._heading_text = HEADINGS[tag], []
        elif tag in ("ul", "ol"):
            self._open_list()
        elif tag == "li":
            if self._items and self._items[-1][0] == len(self._labels):
                self._close_item()  # the previous </li> was left out
            self._items.append((len(self._labels), []))
        elif tag == "br" or tag in BLOCKS:
            self._break()

    def handle_endtag(self, tag):
        if self._skip:
            self._skip_depth -= tag == self._skip
            if self._skip_depth == 0:
                self._skip = None
        elif tag in ("em", "i"):
            self._italics = max(0, self._italics - 1)
        elif tag in HEADINGS and self._heading:
            self._close_heading()
        elif tag in ("ul", "ol") and self._labels:
            if self._items and self._items[-1][0] == len(self._labels):
                self._close_item()
            self._labels.pop()
        elif tag == "li" and self._items and self._items[-1][0] == len(self._labels):
            self._close_item()
        elif tag in BLOCKS:
            self._break()

    def handle_data(self, data):
        if self._skip:
            return
        if self._italics:
            data = _Italic(data)
        if self._heading:
            self._heading_text.append(data)
        elif self._items:
            self._items[-1][1].append(data)
        else:
            self._text.append(data)

    def finish(self):
        while self._items:
            self._close_item()
        self._flush_text()

    def _break(self):
        if self._heading:
            self._heading_text.append(" ")
        elif self._items:
            self._items[-1][1].append(" ")
        else:
            self._flush_text()

    def _open_list(self):
        if self._items:
            parts = self._items[-1][1]
            label = _clean(parts)
            parts.clear()
        else:
            self._flush_text()
            label = ""
            # A short line right before a list names it, e.g. an ability.
            if self._last_was_text and len(self.lines[-1].text) <= MAX_LABEL:
                label = self.lines.pop().text
        self._labels.append(label)
        self._last_was_text = False

    def _close_item(self):
        _, parts = self._items.pop()
        self._add(_clean(parts), _all_italic(parts))
        self._last_was_text = False

    def _close_heading(self):
        text = _clean(self._heading_text)
        level, self._heading = self._heading, None
        if text:
            self._open_heading(self._level_of(level, text), text)

    def _open_heading(self, level: float, text: str):
        self._headings = [h for h in self._headings if h[0] < level] + [(level, text)]
        self._last_was_text = False

    def _flush_text(self):
        text, italic = _clean(self._text), _all_italic(self._text)
        self._text = []
        if not text:
            return
        if section := re.fullmatch(r"\[\s*(.+?)\s*\]", text):  # Deadlock: "[ General ]"
            self._open_heading(3, section[1])
            return
        self._add(text, italic)
        self._last_was_text = True

    def _add(self, text: str, italic: bool):
        text = re.sub(r"^[-–•*]\s+", "", text)
        if text:
            path = [h[1] for h in self._headings] + [label for label in self._labels if label]
            self.lines.append(Line(tuple(path), text, italic))


def _all_italic(parts: list[str]) -> bool:
    return all(isinstance(part, _Italic) for part in parts if part.strip())


def _clean(parts: list[str]) -> str:
    return " ".join("".join(parts).split())
