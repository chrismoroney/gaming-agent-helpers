"""Download official patch notes. Only public pages, and only when you ask."""

from __future__ import annotations

import re
import ssl
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import replace
from urllib.parse import urljoin

import certifi

from ..core.patches import Line, Patch, read_html
from . import AdapterError

Get = Callable[[str], str]

LISTINGS = {
    "league": "https://www.leagueoflegends.com/en-us/news/tags/patch-notes/",
    "valorant": "https://playvalorant.com/en-us/news/tags/patch-notes/",
}
OVERWATCH = "https://overwatch.blizzard.com/en-us/news/patch-notes/"
DEADLOCK = "https://store.steampowered.com/feeds/news/app/1422450/"
GAMES = ("league", "valorant", "overwatch", "deadlock")


def download(url: str) -> str:
    request = urllib.request.Request(
        url, headers={"User-Agent": "gaming-agent-helpers/0.2 (personal patch reader)"}
    )
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=30, context=context) as response:
            return response.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, TimeoutError) as error:
        raise AdapterError(f"Couldn't download {url} ({error})") from error


def latest(game: str, count: int = 1, get: Get = download) -> list[Patch]:
    """Return up to `count` patches, newest first."""
    if game in LISTINGS:
        patches = _riot(game, count, get)
    elif game == "overwatch":
        patches = _overwatch(count, get)
    elif game == "deadlock":
        patches = _deadlock(count, get)
    else:
        raise AdapterError(f"Unknown game: {game}")
    if not patches:
        raise AdapterError(f"No {game} patch notes found. The site's layout may have changed.")
    return patches


def _riot(game: str, count: int, get: Get) -> list[Patch]:
    listing = LISTINGS[game]
    found = re.findall(r"/en-us/news/[a-z0-9/-]*patch[a-z0-9-]*", get(listing))
    links = dict.fromkeys(f for f in found if "/tags/" not in f and "notes" in f)
    patches = []
    for link in list(links)[:count]:
        url = urljoin(listing, link)
        html = get(url)
        title = re.search(r"<h1[^>]*>(.*?)</h1>", html, re.S)
        name = " ".join(re.sub(r"<[^>]+>", "", title[1]).split()) if title else link
        lines = []
        for line in read_html(html):
            if "Related Articles" in line.path:
                break
            if line.path:  # text before the first heading is site navigation
                path = line.path[1:] if line.path[0] == name else line.path
                lines.append(Line(path, line.text))
        if not lines:
            raise AdapterError(f"Couldn't read {url}. The site's layout may have changed.")
        patches.append(Patch(game, name, url, lines))
    return patches


def _overwatch(count: int, get: Get) -> list[Patch]:
    # On the page, "6v6 Hero Updates" and "Tank" are both h4. Lift everything
    # except roles, so each hero keeps the mode its changes apply to.
    def level_of(level: int, text: str) -> float:
        return 3.5 if level == 4 and text.casefold() not in {"tank", "damage", "support"} else level

    grouped: dict[str, list[Line]] = {}
    for line in read_html(get(OVERWATCH), level_of):
        # The next patch's date sits above its title, so it would land in this patch.
        if re.fullmatch(r"[A-Z][a-z]+ \d{1,2}, 20\d\d", line.text):
            continue
        for index, part in enumerate(line.path):
            if re.search(r"\b20\d\d\b", part):  # each patch title carries its date
                grouped.setdefault(part, []).append(replace(line, path=line.path[index + 1 :]))
                break
    return [
        Patch("overwatch", title, OVERWATCH, _label_shared(lines))
        for title, lines in list(grouped.items())[:count]
    ]


def _label_shared(lines: list[Line]) -> list[Line]:
    """Spell out what italics mean, in patches that say they mark changes to both modes."""
    if not any(re.search(r"\bboth 5v5 and 6v6\b.*\bitalic", line.text, re.I) for line in lines):
        return lines
    return [
        replace(line, text=f"{line.text} (applies to both 5v5 and 6v6)") if line.italic else line
        for line in lines
    ]


def _deadlock(count: int, get: Get) -> list[Patch]:
    try:
        items = ET.fromstring(get(DEADLOCK)).findall("./channel/item")
    except ET.ParseError as error:
        raise AdapterError(f"Couldn't read the Deadlock news feed ({error})") from error
    patches = []
    for item in items:
        title = (item.findtext("title") or "").strip()
        # The feed also carries event posts, such as holiday greetings.
        if not re.search(r"update|hotfix|patch|\d\d-\d\d-\d{4}", title, re.I):
            continue
        html = re.sub(
            r'<div class="bb_h(\d)"[^>]*>(.*?)</div>',
            r"<h\1>\2</h\1>",
            item.findtext("description") or "",
            flags=re.S,
        )
        patches.append(Patch("deadlock", title, item.findtext("link") or DEADLOCK, read_html(html)))
        if len(patches) == count:
            break
    return patches
