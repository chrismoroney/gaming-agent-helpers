"""Plan an Overwatch Stadium round from both teams, the score and what is going wrong.

There are no fixed builds. Enemies, allies and feedback each add weight to a list of needs, such as
"cut healing". Powers and items are then chosen to cover those needs within the player's cash.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

DATA_FILE = Path(__file__).parents[1] / "reference" / "overwatch_stadium.json"
SLOTS = 6
STARTING_CASH = 3500
USUAL_PICK = 0.6  # how easy the easiest kill on a team tends to be
MAIN_STYLE = 0.05  # head start for the way a hero is mostly played, which is listed first
HEAL_DUTY = 1.0  # how much every support owes its team in healing
OWN_ITEM = 0.03  # per 1,000 cash: hero items do more for that hero than their tags can say

NEEDS = {
    "weapon": "weapon damage",
    "ability": "ability damage",
    "melee": "melee damage",
    "multi_hit": "hitting several enemies at once",
    "ult": "faster ultimates",
    "tough": "staying alive",
    "self_heal": "healing yourself",
    "protect": "protecting teammates",
    "heal": "healing your team",
    "escape": "getting away from divers",
    "catch": "catching slippery targets",
    "reach_air": "dealing with fliers",
    "keep_distance": "keeping brawlers off you",
    "break_barrier": "breaking barriers",
    "pierce_armor": "getting through armor",
    "anti_heal": "cutting enemy healing",
    "strip_overhealth": "stripping overhealth",
    "burst_guard": "surviving big hits",
    "crit_guard": "surviving headshots",
    "shotgun_guard": "surviving shotguns",
    "beam_guard": "surviving beams",
    "rapid_guard": "surviving rapid fire",
    "melee_guard": "surviving melee",
    "cc_guard": "dealing with stuns",
    "anchor": "not getting pushed around",
    "cleanse": "removing debuffs",
}

# What the player says is going wrong -> the needs it raises.
PROBLEMS = {
    "dying_fast": {"burst_guard": 0.7, "tough": 0.7},
    "worn_down": {"self_heal": 0.8, "tough": 0.4},
    "stunned": {"cc_guard": 1.1},
    "pushed_around": {"anchor": 1.1},
    "cant_finish_kills": {"anti_heal": 0.7, "strip_overhealth": 0.2, "multi_hit": 0.2},
    "cant_reach_targets": {"catch": 1.0},
    "team_dies_first": {"protect": 1.1},
    "losing_tank_duel": {"keep_distance": 0.4, "tough": 0.3},
    "blocked_by_barrier": {"break_barrier": 1.1},
}

NICKNAMES = {
    "ball": "Wrecking Ball",
    "brig": "Brigitte",
    "cass": "Cassidy",
    "cat": "Jetpack Cat",
    "doom": "Doomfist",
    "hog": "Roadhog",
    "jq": "Junker Queen",
    "queen": "Junker Queen",
    "monke": "Winston",
    "zen": "Zenyatta",
}


# How each role splits its cash: how much it answers enemy tanks and everyone else, how tough it has
# to be, and how much goes into its own plan. A tank stands in front, so it answers the enemy most.
ROLES = {
    "tank": {"tanks": 1.25, "others": 0.8, "tough": 1.6, "own": 1.7},
    "damage": {"tanks": 0.5, "others": 0.6, "tough": 0.9, "own": 3.6},
    "support": {"tanks": 0.5, "others": 0.6, "tough": 1.0, "own": 3.0},
}


class StadiumError(ValueError):
    """Something the user can fix. The message is shown as is."""


@dataclass(frozen=True)
class Situation:
    hero: str
    enemies: list[str]
    allies: list[str] = field(default_factory=list)
    cash: int = STARTING_CASH
    items: list[str] = field(default_factory=list)
    powers: list[str] = field(default_factory=list)
    won: int = 0
    lost: int = 0
    problems: list[str] = field(default_factory=list)
    killed_by: list[str] = field(default_factory=list)
    past_problems: list[str] = field(default_factory=list)  # from lost rounds like this one


@dataclass
class Needs:
    weight: dict[str, float] = field(default_factory=lambda: defaultdict(float))
    why: dict[str, dict[str, float]] = field(default_factory=lambda: defaultdict(dict))

    def add(self, need: str, amount: float, why: str) -> None:
        self.weight[need] += amount
        self.why[need][why] = self.why[need].get(why, 0) + amount

    def reasons(self, need: str, count: int = 3) -> list[str]:
        """The biggest causes first, leaving out anything that lowered the need."""
        causes = [(w, a) for w, a in self.why[need].items() if a > 0]
        return [why for why, _ in sorted(causes, key=lambda c: -c[1])[:count]]


@dataclass(frozen=True)
class Choice:
    """One power or item, with the needs it covers best here."""

    name: str
    gives: str
    cost: int
    covers: list[str]


@dataclass(frozen=True)
class Plan:
    style: str
    needs: Needs
    top_needs: list[str]
    unanswered: list[str]
    powers: list[Choice]
    keep: list[Choice]
    buy: list[Choice]
    sell: list[Choice]
    save_for: list[Choice]
    cash_left: int
    targets: list[str]
    ease: dict[str, float]  # how easy each enemy is to kill, from 0 to 1
    combos: list[str]


@cache
def load() -> dict[str, Any]:
    return json.loads(DATA_FILE.read_text(encoding="utf-8"))


def _plain(name: str) -> str:
    folded = unicodedata.normalize("NFKD", name.casefold())
    return "".join(c for c in folded if c.isalnum())


def match(name: str, options: list[str], what: str) -> str:
    """Find a name, ignoring case, accents and punctuation. The start of a name is enough."""
    wanted = _plain(NICKNAMES.get(_plain(name), name))
    exact = [o for o in options if _plain(o) == wanted]
    found = exact or [o for o in options if wanted and _plain(o).startswith(wanted)]
    if len(found) != 1:
        raise StadiumError(f"No single {what} matches {name!r}. Options: {', '.join(options)}.")
    return found[0]


def resolve(s: Situation) -> Situation:
    """Turn typed names into official ones, and reject what can't be planned."""
    data = load()
    heroes = list(data["opponents"])
    hero = match(s.hero, heroes, "Stadium hero")
    if min(s.cash, s.won, s.lost) < 0:
        raise StadiumError("Cash and rounds can't be negative.")
    unknown = [p for p in [*s.problems, *s.past_problems] if p not in PROBLEMS]
    if unknown:
        raise StadiumError(f"Unknown problem {unknown[0]!r}. Use: {', '.join(PROBLEMS)}.")
    items = [i["name"] for i in _items(hero)]
    powers = [p["name"] for p in data["heroes"][hero]["powers"]]
    enemies = _unique(match(n, heroes, "Stadium hero") for n in s.enemies)
    killers = _unique(match(n, heroes, "Stadium hero") for n in s.killed_by)
    absent = [k for k in killers if k not in enemies]
    if absent:
        raise StadiumError(f"{absent[0]} is in killed_by but not on the enemy team.")
    owned = _unique(match(n, items, "item") for n in s.items)
    if len(owned) > SLOTS:
        raise StadiumError(f"You can only hold {SLOTS} items.")
    return Situation(
        hero=hero,
        enemies=enemies,
        allies=[n for n in _unique(match(n, heroes, "Stadium hero") for n in s.allies)],
        cash=s.cash,
        items=owned,
        powers=_unique(match(n, powers, "power") for n in s.powers),
        won=s.won,
        lost=s.lost,
        problems=_unique(s.problems),
        killed_by=killers,
        past_problems=[p for p in _unique(s.past_problems) if p not in s.problems],
    )


def note_on(enemy: str, hero: str) -> str:
    """How to play against an enemy, for whoever is asking."""
    person = load()["opponents"][enemy]
    in_front = not hero or load()["opponents"][hero]["role"] == "tank"
    return person["note" if in_front else "note_back"]


def _unique(names: Any) -> list[str]:
    return list(dict.fromkeys(names))


def plan(situation: Situation) -> Plan:
    s = resolve(situation)
    kit = load()["heroes"][s.hero]
    needs, combos, picks = _read(s)
    style = _style(s, kit, needs, max(picks.values(), default=USUAL_PICK))
    # Ahead, lean into the plan that is working. Behind, answer the enemy harder instead.
    lead = max(-2, min(2, s.won - s.lost))
    own = ROLES[load()["opponents"][s.hero]["role"]]["own"]
    for need, amount in kit["styles"][style]["wants"].items():
        needs.add(need, amount * (own + 0.15 * lead), f"your {style} plan")

    taken = [p for p in kit["powers"] if p["name"] in s.powers]
    open_powers = [p for p in kit["powers"] if p["name"] not in s.powers]
    ranked = sorted(
        open_powers,
        key=lambda p: -_power_worth(needs, taken, p, style),
    )
    # Items should fill what the powers leave open, so count the power about to be taken.
    base = [*taken, *ranked[:1]] if len(taken) < 4 else taken
    shop = [
        i for i in _items(s.hero) if i["name"] in s.items or style in i.get("styles", kit["styles"])
    ]
    worth = s.cash + sum(i["cost"] for i in shop if i["name"] in s.items)
    loyalty = 0.12 + 0.04 * lead  # selling is free, but don't churn a build that is winning
    now = _shop(needs, base, shop, worth, s.items, loyalty)
    names = [i["name"] for i in now]
    later = _shop(needs, base, shop, worth + 12_000, names, 0.12)

    goals = sorted((i for i in later if i not in now), key=lambda i: -i["cost"])

    threats = [n for n in needs.weight if n not in kit["styles"][style]["wants"] and n != "tough"]
    can = {tag for option in [*shop, *kit["powers"]] for tag in option["tags"]}
    if "melee_guard" not in can:  # staying out of reach is the answer instead
        threats = [n for n in threats if n != "melee_guard"]
    top = sorted(threats, key=lambda n: -needs.weight[n])[:4]
    ordered = sorted(now, key=lambda i: -_marginal(needs, [*base, *now], i))
    return Plan(
        style=style,
        needs=needs,
        top_needs=[n for n in top if needs.weight[n] >= 0.3],
        unanswered=[n for n in top if n not in can and needs.weight[n] >= 0.3],
        powers=[_choice(needs, p) for p in ranked[:2]] if len(taken) < 4 else [],
        keep=[_choice(needs, i) for i in ordered if i["name"] in s.items],
        buy=[_choice(needs, i) for i in ordered if i["name"] not in s.items],
        sell=[_choice(needs, i) for i in shop if i["name"] in s.items and i not in now],
        save_for=[_choice(needs, i) for i in goals[:2]],
        cash_left=worth - sum(i["cost"] for i in now),
        targets=sorted(s.enemies, key=lambda e: -picks[e]),
        ease=picks,
        combos=combos,
    )


def compare(situation: Situation, result: Plan) -> tuple[dict[str, float], dict[str, float]]:
    """How much each open power, and each single item bought next to the first one, would help."""
    s = resolve(situation)
    kit = load()["heroes"][s.hero]["powers"]
    taken = [p for p in kit if p["name"] in s.powers]
    powers = {
        p["name"]: _power_worth(result.needs, taken, p, result.style)
        for p in kit
        if p["name"] not in s.powers
    }
    base = [*taken, *(p for p in kit if p["name"] in [c.name for c in result.powers[:1]])]
    items = {i["name"]: _marginal(result.needs, [*base, i], i) for i in _items(s.hero)}
    return powers, items


def reasoning(choice: Choice, needs: Needs) -> str:
    """The needs a choice covers and who causes them, or "" if nothing stands out."""
    reasons = []
    for need in choice.covers:
        because = needs.reasons(need, 1)
        reasons.append(NEEDS[need] + (f" ({because[0]})" if because else ""))
    return f"For {' and '.join(reasons)}." if reasons else ""


def choose_style(situation: Situation) -> str:
    """Just the way to play, without the shopping."""
    s = resolve(situation)
    needs, _, picks = _read(s)
    kit = load()["heroes"][s.hero]
    return _style(s, kit, needs, max(picks.values(), default=USUAL_PICK))


def _read(s: Situation) -> tuple[Needs, list[str], dict[str, float]]:
    """What this match demands, what the enemy pairings mean, and who is easiest to kill."""
    people = load()["opponents"]
    needs = Needs()
    role = people[s.hero]["role"]
    needs.add("tough", ROLES[role]["tough"], f"you play {role}")
    picks = {}
    harder = 1 + 0.1 * max(0, min(2, s.lost - s.won))
    for name in s.enemies:
        enemy = people[name]
        picks[name] = enemy["pick"]
        scale = harder
        if name in s.killed_by:
            scale *= 1.75
        if enemy["role"] == "tank" and "losing_tank_duel" in s.problems:
            scale *= 1.4
        for need, amount in _threats(s.hero, name).items():
            needs.add(need, amount * scale, name)

    combos = []
    for combo in load()["combos"]:
        if set(combo["all"]) <= set(s.enemies):
            combos.append(combo["note"])
            for need, amount in combo["adds"].items():
                if need == "pick":  # one of the pair guards the other
                    for name in combo["all"]:
                        picks[name] += amount
                else:
                    needs.add(need, amount, " with ".join(combo["all"]))

    brawlers = [n for n in s.enemies if people[n]["shape"] == "brawl"]
    if len(brawlers) >= 2:
        needs.add("multi_hit", 0.2 * len(brawlers), "they fight close together")

    healers = [n for n in s.allies if people[n].get("heal")]
    healing = sum(people[n]["heal"] for n in healers)
    if role == "support":
        needs.add("heal", HEAL_DUTY, "you keep your team alive")
        if healers and healing < 0.6:
            needs.add("heal", 0.4, f"{healers[0]} heals lightly")
    if len(healers) >= 2 and healing < 1.0:
        needs.add("self_heal", 0.6, f"{' and '.join(healers)} heal lightly")
    if "Ana" in s.allies:
        needs.add("anti_heal", -0.3, "your Ana")
    divers = [n for n in s.enemies if people[n]["shape"] == "dive"]
    fragile = [n for n in s.allies if people[n].get("fragile", 0) >= 0.6]
    if divers and fragile:
        needs.add("protect", 0.3 * len(divers), f"{divers[0]} can jump your {fragile[0]}")
    partners = [n for n in s.allies if people[n]["shape"] == "dive"]
    if partners:
        needs.add("catch", 0.2 * len(partners), f"{partners[0]} can dive with you")

    for problem in s.problems:
        for need, amount in PROBLEMS[problem].items():
            needs.add(need, amount, f"you said: {problem.replace('_', ' ')}")
        if problem == "team_dies_first" and role == "support":
            needs.add("heal", 0.7, "you said: team dies first")
    for problem in s.past_problems:
        for need, amount in PROBLEMS[problem].items():
            needs.add(need, 0.4 * amount, f"earlier loss: {problem.replace('_', ' ')}")
    for need in load()["heroes"][s.hero]["ignores"]:
        needs.weight.pop(need, None)
    return needs, combos, picks


@cache
def _threats(hero: str, enemy: str) -> dict[str, float]:
    """What one enemy demands of whoever plays this hero."""
    people = load()["opponents"]
    me, them = people[hero], people[enemy]
    scale = ROLES[me["role"]]["tanks" if them["role"] == "tank" else "others"]
    found = {need: amount * scale for need, amount in them["threats"].items()}
    if me["role"] == "damage" and "protect" in found:
        found["protect"] *= 0.5  # mostly the tank's and supports' job
    if me["role"] != "tank":
        if me["shape"] == "poke":  # already far away
            found |= {n: found[n] * 0.5 for n in ("keep_distance", "anchor") if n in found}
            if them["shape"] == "brawl" and "cc_guard" in found:
                found["cc_guard"] *= 0.5
        if them["shape"] == "dive":
            found["escape"] = 0.75 * scale
    return found


@cache
def _usual(hero: str, role: str) -> dict[str, float]:
    """What an average enemy of this role demands."""
    peers = [n for n, p in load()["opponents"].items() if p["role"] == role]
    total: dict[str, float] = defaultdict(float)
    for peer in peers:
        for need, amount in _threats(hero, peer).items():
            total[need] += amount / len(peers)
    return total


def _style(s: Situation, kit: dict[str, Any], needs: Needs, pick: float) -> str:
    """The style this team rewards more than a usual team would."""
    people = load()["opponents"]
    usual: dict[str, float] = defaultdict(float)
    if people[s.hero]["role"] == "support":
        usual["heal"] = HEAL_DUTY
    for enemy in s.enemies:
        for need, amount in _usual(s.hero, people[enemy]["role"]).items():
            usual[need] += amount

    def score(name: str) -> float:
        into = kit["styles"][name]["into"]
        fit = sum(w * (needs.weight.get(n, 0) - usual[n]) for n, w in into.items() if n != "pick")
        fit += into.get("pick", 0) * (pick - USUAL_PICK)
        lead = MAIN_STYLE if name == next(iter(kit["styles"])) else 0
        owned = sum(name in p["styles"] for p in kit["powers"] if p["name"] in s.powers)
        return (
            fit / sum(w for w in into.values() if w > 0) + lead + 0.4 * owned
        )  # powers can't be swapped later

    return max(kit["styles"], key=score)


def _items(hero: str) -> list[dict[str, Any]]:
    role = load()["opponents"][hero]["role"]
    return [
        i for i in load()["items"] if i.get("hero", hero) == hero and i.get("role", role) == role
    ]


def _value(needs: Needs, options: list[dict[str, Any]]) -> float:
    """How well the options cover the needs. Covering the same need twice adds less each time."""
    open_part: dict[str, float] = {}
    for option in options:
        for tag, strength in option["tags"].items():
            open_part[tag] = open_part.get(tag, 1.0) * (1 - strength)
    return sum(max(0.0, needs.weight.get(t, 0)) * (1 - part) for t, part in open_part.items())


def _power_worth(
    needs: Needs, taken: list[dict[str, Any]], power: dict[str, Any], style: str
) -> float:
    return _value(needs, [*taken, power]) * (1.25 if style in power["styles"] else 0.6)


def _marginal(needs: Needs, options: list[dict[str, Any]], one: dict[str, Any]) -> float:
    return _value(needs, options) - _value(needs, [o for o in options if o is not one])


def _shop(
    needs: Needs,
    base: list[dict[str, Any]],
    shop: list[dict[str, Any]],
    budget: int,
    owned: list[str],
    loyalty: float,
    width: int = 40,
) -> list[dict[str, Any]]:
    """The best set of items for the budget, found by growing the most promising sets."""

    weights = [w for w in needs.weight.values() if w > 0]
    place = {need: k for k, need in enumerate(n for n, w in needs.weight.items() if w > 0)}
    tags = [[(place[t], v) for t, v in i["tags"].items() if t in place] for i in shop]
    extra = [
        loyalty * (i["name"] in owned) + OWN_ITEM * ("hero" in i) * i["cost"] / 1000 for i in shop
    ]
    # A set is its score, its cost, and how much of each need is still open.
    left = [1.0] * len(weights)
    for option in base:
        for tag, strength in option["tags"].items():
            if tag in place:
                left[place[tag]] *= 1 - strength

    best: tuple[int, ...] = ()
    best_score = 0.0
    sets = {best: (0.0, 0, left)}
    for _ in range(SLOTS):
        grown: dict[tuple[int, ...], tuple[float, int, tuple[int, ...], int]] = {}
        for chosen, (score, spent, left) in sets.items():
            gadget = any(shop[i].get("gadget") for i in chosen)
            for i, item in enumerate(shop):
                if i in chosen or spent + item["cost"] > budget or gadget and item.get("gadget"):
                    continue
                bigger = tuple(sorted((*chosen, i)))
                if bigger not in grown:
                    gain = extra[i] + sum(weights[k] * left[k] * v for k, v in tags[i])
                    grown[bigger] = (score + gain, spent + item["cost"], chosen, i)
        if not grown:
            break
        top = max(grown, key=lambda c: grown[c][0])
        if grown[top][0] > best_score + 1e-9:
            best, best_score = top, grown[top][0]
        # Half by score and half by value for money, so cheap starts aren't lost.
        by_score = sorted(grown, key=lambda c: -grown[c][0])[:width]
        by_cost = sorted(grown, key=lambda c: -grown[c][0] / grown[c][1])[:width]
        following = {}
        for chosen in _unique([*by_score, *by_cost]):
            score, spent, parent, i = grown[chosen]
            left = list(sets[parent][2])
            for k, v in tags[i]:
                left[k] *= 1 - v
            following[chosen] = (score, spent, left)
        sets = following
    return [shop[i] for i in best]


def _choice(needs: Needs, option: dict[str, Any]) -> Choice:
    share = {t: s * needs.weight.get(t, 0) for t, s in option["tags"].items()}
    covers = [t for t in sorted(share, key=lambda t: -share[t]) if share[t] >= 0.08][:2]
    return Choice(option["name"], option["gives"], option.get("cost", 0), covers)
