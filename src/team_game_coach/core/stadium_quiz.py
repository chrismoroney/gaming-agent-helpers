"""Build multiple-choice questions from the Stadium planner and its data.

Nothing here is written by a model. Facts come from the data file, and matchup answers come from the
planner. A question is only asked when the right answer is well ahead of the others by the planner's
own scoring; near ties make unfair questions, so `build` returns None for those.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass, field

from .stadium import (
    NEEDS,
    Situation,
    compare,
    load,
    note_on,
    plan,
    reasoning,
)

OPTIONS = 3
CASH = (3500, 6000, 9000, 12_000, 16_000)

KINDS = {
    "need": "reading the enemy team",
    "power": "picking powers",
    "buy": "buying items",
    "target": "who to kill first",
    "matchup": "playing into one enemy",
    "effect": "what powers do",
}
ABOUT_TEAM = ("need", "power", "buy", "target")


@dataclass(frozen=True)
class Question:
    kind: str
    hero: str
    enemies: list[str]
    subject: str  # the enemy or power it is about, or "" if it is about the whole team
    cash: int
    text: str
    options: list[str]
    correct: int
    why: str
    about: list[str] = field(default_factory=list)  # what each option is, to explain a miss

    @property
    def key(self) -> tuple[str, ...]:
        """The same for two copies of one question, whatever order the options are in."""
        return key(self.kind, self.hero, self.enemies, self.subject, self.cash)


def key(kind: str, hero: str, enemies: list[str], subject: str, cash: int) -> tuple[str, ...]:
    return (kind, hero, subject, str(cash), *sorted(enemies))


def build(
    kind: str, hero: str, enemies: list[str], subject: str, cash: int, dice: random.Random
) -> Question | None:
    """One question, or None if this situation has no clear answer."""
    made = MAKERS[kind](hero, enemies, subject, cash, dice)
    if not made:
        return None
    text, right, wrong, why, about = made
    options = [right, *wrong]
    dice.shuffle(options)
    return Question(
        kind,
        hero,
        enemies,
        subject,
        cash,
        text,
        options,
        options.index(right),
        why,
        [about.get(o, "") for o in options],
    )


def random_team(
    hero: str, include: list[str], weight: dict[str, float], dice: random.Random
) -> list[str]:
    """An enemy team of one tank, two damage and two support, keeping whoever must be on it."""
    people = load()["opponents"]
    team = list(include)
    for role, size in (("tank", 1), ("damage", 2), ("support", 2)):
        while len(team) < 5 and sum(people[n]["role"] == role for n in team) < size:
            free = [n for n, p in people.items() if p["role"] == role and n not in (*team, hero)]
            team.append(dice.choices(free, [weight.get(n, 1.0) for n in free])[0])
    return team


def powers() -> list[str]:
    """Every power, with its hero because two heroes can share a power's name."""
    return [f"{h} / {p['name']}" for h, kit in load()["heroes"].items() for p in kit["powers"]]


Made = tuple[str, str, list[str], str, dict[str, str]] | None


def _into(hero: str, enemies: list[str]) -> str:
    *most, last = enemies
    return f"You're {hero} into {', '.join(most)}{' and ' if most else ''}{last}."


def _wrong(options: list[str], dice: random.Random, closest: int = 0) -> list[str]:
    """Wrong answers. With `closest`, only from the first few, so they aren't silly."""
    pool = options[:closest] if closest else options
    return dice.sample(pool, OPTIONS - 1) if len(pool) >= OPTIONS - 1 else []


def _need(hero: str, enemies: list[str], _: str, cash: int, dice: random.Random) -> Made:
    result = plan(Situation(hero, enemies))
    # Every support should heal, so that isn't reading the enemy.
    top = [n for n in result.top_needs if n != "heal"]
    if not top:
        return None
    right = top[0]
    weight = result.needs.weight
    wants = load()["heroes"][hero]["styles"][result.style]["wants"]
    skip = {*wants, *load()["heroes"][hero]["ignores"], "tough", "heal"}
    asked = {need for person in load()["opponents"].values() for need in person["threats"]}
    others = sorted(
        (n for n in asked - skip if weight.get(n, 0) <= 0.4 * weight[right]),
        key=lambda n: (-weight.get(n, 0), n),
    )
    wrong = _wrong(others, dice, closest=8)
    if not wrong:
        return None
    because = " and ".join(result.needs.reasons(right, 2))
    text = f"{_into(hero, enemies)} What should your build answer first?"
    names = [NEEDS[n].capitalize() for n in (right, *wrong)]
    return text, names[0], names[1:], f"Mostly because of {because}.", {}


def _power(hero: str, enemies: list[str], _: str, cash: int, dice: random.Random) -> Made:
    situation = Situation(hero, enemies)
    result = plan(situation)
    worth, _items = compare(situation, result)
    best = result.powers[0]
    ranked = sorted(worth, key=lambda n: -worth[n])
    wrong = _wrong([n for n in ranked if worth[n] <= 0.65 * worth[best.name]], dice, closest=6)
    if not wrong:
        return None
    gives = {p["name"]: p["gives"] for p in load()["heroes"][hero]["powers"]}
    text = f"{_into(hero, enemies)} Which power is the best first pick?"
    style = load()["heroes"][hero]["styles"][result.style]["plan"]
    why = f"The plan here: {style[0].lower()}{style[1:]}. {reasoning(best, result.needs)}"
    return text, best.name, wrong, why.strip(), gives


def _buy(hero: str, enemies: list[str], _: str, cash: int, dice: random.Random) -> Made:
    situation = Situation(hero, enemies, cash=cash)
    result = plan(situation)
    if not result.buy:
        return None
    _powers, worth = compare(situation, result)
    best = max(result.buy, key=lambda c: worth[c.name])
    bought = {c.name for c in result.buy}
    items = {i["name"]: i for i in load()["items"]}
    # Dearer items do more, so only compare things that cost about the same.
    fair = [
        n
        for n in sorted(worth, key=lambda n: -worth[n])
        if n not in bought
        and items[n]["cost"] <= cash
        and 0.6 <= items[n]["cost"] / best.cost <= 1.5
        and worth[n] <= 0.6 * worth[best.name]
    ]
    wrong = _wrong(fair, dice, closest=10)
    if not wrong:
        return None
    about = {n: f"{items[n]['gives']}, for {items[n]['cost']:,}" for n in (best.name, *wrong)}
    first = result.powers[0].name
    text = (
        f"{_into(hero, enemies)} You own no items, have {cash:,} cash and are taking {first}."
        " Which item helps most?"
    )
    return text, best.name, wrong, reasoning(best, result.needs), about


def _target(hero: str, enemies: list[str], _: str, cash: int, dice: random.Random) -> Made:
    result = plan(Situation(hero, enemies))
    best = result.targets[0]
    ease = result.ease
    wrong = _wrong([n for n in result.targets if ease[n] <= ease[best] - 0.2], dice)
    if not wrong:
        return None
    text = f"{_into(hero, enemies)} Who is the easiest to kill?"
    return text, best, wrong, "", {n: note_on(n, hero) for n in (best, *wrong)}


def _matchup(hero: str, _: list[str], subject: str, cash: int, dice: random.Random) -> Made:
    wrong = load()["opponents"][subject]["mistakes"]
    text = f"You're {hero}. How should you play into {subject}?"
    return text, note_on(subject, hero), list(wrong), "", {}


def _effect(hero: str, _: list[str], subject: str, cash: int, dice: random.Random) -> Made:
    owner, name = subject.rsplit(" / ", 1)
    kit = load()["heroes"][owner]["powers"]
    gives = {p["name"]: p["gives"] for p in kit}
    if name not in gives:
        return None  # removed by a patch
    wrong = _wrong([g for n, g in gives.items() if n != name], dice)
    about = {g: f"that is {n}" for n, g in gives.items() if g in wrong}
    return f"What does {owner}'s power {name} do?", gives[name], wrong, "", about


MAKERS: dict[str, Callable[..., Made]] = {
    "need": _need,
    "power": _power,
    "buy": _buy,
    "target": _target,
    "matchup": _matchup,
    "effect": _effect,
}
