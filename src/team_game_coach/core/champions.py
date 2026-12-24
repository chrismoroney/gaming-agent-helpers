"""League champion facts, and plain scoring of how well one suits a player."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from .patches import mentions

DATA_FILE = Path(__file__).parents[1] / "reference" / "league_champions.json"
STYLES_FILE = DATA_FILE.with_name("league_jungle_styles.json")
MIN_GAMES = 5  # fewer than this says nothing about results

# Quiz questions. Answers are weights from 0 (don't care) to 3 (love it).
STYLE = {
    "ganks": "Ganking lanes before level 6",
    "skirmishes": "Fast, high-damage fights with a lot of movement",
    "engage": "Starting fights as a tough champion with crowd control",
    "easy": "Champions that are simple to learn",
}


@dataclass(frozen=True)
class Champion:
    """Ratings are Riot's own, from 1 to 3. `early_*` list basic abilities, such as "QE"."""

    name: str
    jungle: float  # share of jungle picks, 0 if it isn't normally played there
    damage_type: str
    difficulty: int
    damage: int
    durability: int
    control: int
    mobility: int
    # Only filled in for junglers.
    early_control: str = ""
    early_dash: str = ""
    early_slow: str = ""
    ultimate_control: bool = False
    plan: str | None = None  # "gank" or "farm" if a guide says so

    def trait(self, name: str) -> float:
        """How strongly the champion has a STYLE trait, from 0 to 3."""
        if name == "ganks":
            has = (self.early_control, 1.5), (self.early_dash, 1.0), (self.early_slow, 0.5)
            tools = sum(points for abilities, points in has if abilities)
            # Tools alone aren't enough: some champions have them but would rather farm.
            return (tools + {"gank": 3, None: 1.5, "farm": 0}[self.plan]) / 2
        if name == "skirmishes":
            return (self.damage + self.mobility) / 2
        if name == "engage":
            return (self.durability + self.control) / 2
        if name == "easy":
            return 4 - self.difficulty
        raise KeyError(name)


@dataclass(frozen=True)
class Pick:
    """Each score is 0 to 100, and None when there is nothing to judge it by."""

    champion: Champion
    style: int
    results: int | None
    draft: int | None
    fills: list[str]  # what the pick adds to the team


@cache
def load() -> tuple[str, tuple[Champion, ...]]:
    """The patch the data is from, and every champion."""
    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    plans = json.loads(STYLES_FILE.read_text(encoding="utf-8"))["champions"]
    return data["patch"], tuple(
        Champion(**c, plan=plans.get(c["name"], [None])[0]) for c in data["champions"]
    )


def find(name: str) -> Champion | None:
    """Match a full name, or one word of it, such as Nunu."""
    champions = load()[1]
    exact = [c for c in champions if mentions(name, c.name) and mentions(c.name, name)]
    found = exact or [c for c in champions if mentions(name, c.name)]
    return found[0] if len(found) == 1 else None


def suggest(
    style: dict[str, int],
    known: list[str],
    records: dict[str, tuple[int, int]],
    team: list[Champion],
    count: int = 3,
) -> list[Pick]:
    """The best junglers the player doesn't already play. Records are (wins, games)."""
    skip = {c.name for name in known if (c := find(name))} | {c.name for c in team}
    needs = _needs(team)
    picks = []
    for champion in load()[1]:
        if not champion.jungle or champion.name in skip:
            continue
        wins, games = records.get(champion.name, (0, 0))
        fills = [need for need in needs if _fills(champion, need)]
        picks.append(
            Pick(
                champion,
                style=_style_fit(champion, style),
                results=round(100 * wins / games) if games >= MIN_GAMES else None,
                draft=round(100 * len(fills) / len(needs)) if needs else None,
                fills=fills,
            )
        )
    # Popularity only breaks ties: more played means more guides to learn from.
    picks.sort(key=lambda p: (-_overall(p), -p.champion.jungle))
    return picks[:count]


def _overall(pick: Pick) -> float:
    """Style counts double, so a team's needs can't push a pick the player won't enjoy."""
    others = [score for score in (pick.results, pick.draft) if score is not None]
    return (2 * pick.style + sum(others)) / (2 + len(others))


def _style_fit(champion: Champion, style: dict[str, int]) -> int:
    total = sum(style.values())
    if not total:
        raise ValueError("At least one style answer must be above 0.")
    return round(100 * sum(w * champion.trait(t) for t, w in style.items()) / (3 * total))


def _needs(team: list[Champion]) -> list[str]:
    if not team:
        return []
    needs = []
    for kind in ("magic", "physical"):
        if not any(c.damage_type in (kind, "mixed") for c in team):
            needs.append(f"{kind} damage")
    if not any(c.durability == 3 for c in team):
        needs.append("a frontline")
    if not any(c.control == 3 for c in team):
        needs.append("strong crowd control")
    return needs


def _fills(champion: Champion, need: str) -> bool:
    if need == "a frontline":
        return champion.durability == 3
    if need == "strong crowd control":
        return champion.control == 3
    return champion.damage_type in (need.removesuffix(" damage"), "mixed")
