"""Plan the next Overwatch Stadium round, and learn from how the last ones went."""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace

from ..core.memory import Memory, StadiumRound
from ..core.stadium import (
    NEEDS,
    Choice,
    Needs,
    Plan,
    Situation,
    StadiumError,
    load,
    match,
    note_on,
    plan,
    reasoning,
    resolve,
)

STATUS = "working"
SUMMARY = "Plans Overwatch Stadium powers and items around both teams"
SHARED = 2  # enemies in common that make an earlier round worth recalling
ENOUGH = 5  # rounds with an enemy, power or item before the record says much
HOW_TO_SAVE = (
    "Say how each round went in tgc live, or save one with:\n"
    "tgc stadium {hero} --enemy Reinhardt Ana --log win"
)


def think(memory: Memory, situation: Situation) -> tuple[Situation, Plan, list[StadiumRound]]:
    """Plan a round. Problems from similar lost rounds count too, but for less."""
    s = resolve(situation)
    past = _similar(memory, s)
    s = replace(s, past_problems=[p for r in past if not r.won for p in r.problems])
    return s, plan(s), past


def advise(memory: Memory, situation: Situation) -> str:
    """Return a plan as Markdown."""
    s, result, past = think(memory, situation)
    data = load()
    kit = data["heroes"][s.hero]
    versus = f" into {', '.join(s.enemies)}" if s.enemies else ""
    lines = [f"# {s.hero}{versus}", ""]
    lines.append(f"**Plan: {result.style}.** {kit['styles'][result.style]['plan']}.")
    if s.won != s.lost:
        lines.append(
            f"You're ahead {s.won}–{s.lost}, so this keeps more of what you have."
            if s.won > s.lost
            else f"You're behind {s.won}–{s.lost}, so this changes more to answer them."
        )

    if result.top_needs or result.combos:
        lines += ["", "## What this match asks for", ""]
    for need in result.top_needs:
        because = ", ".join(result.needs.reasons(need))
        lines.append(f"- {NEEDS[need].capitalize()} ({because})")
    lines += [f"- {note}." for note in result.combos]
    if result.unanswered:
        gaps = " and ".join(NEEDS[n] for n in result.unanswered)
        lines.append(f"- Nothing you can buy helps much with {gaps}, so play around it.")

    if result.powers:
        first, *rest = result.powers
        lines += ["", "## Next power", "", _line(first, result.needs)]
        lines += [f"- Or {_line(other, result.needs)[2:]}" for other in rest]
    lines += ["", f"## Items ({s.cash:,} cash)", ""]
    lines += [f"- Sell **{c.name}** ({c.cost:,} back)" for c in result.sell]
    if result.keep:
        lines.append(f"- Keep {', '.join(c.name for c in result.keep)}")
    lines += [_line(c, result.needs, "Buy ") for c in result.buy]
    if not result.buy:
        lines.append("- Nothing worth buying yet, so save your cash.")
    lines.append(f"- Left over: {result.cash_left:,}")
    lines += [_line(c, result.needs, "Later: ") for c in result.save_for]

    if result.targets:
        lines += ["", "## Enemies, easiest to kill first", ""]
        lines += [f"- **{n}:** {note_on(n, s.hero)}." for n in result.targets]
    else:
        lines += ["", "This is a general plan. It gets much better with the enemy team."]
    if past:
        lines += ["", "## Your earlier rounds against similar teams", ""]
        lines += [_recall(r) for r in past]
    lines += [
        "",
        f"Costs and effects checked against patch notes up to {data['checked']}. The ranking is",
        "this tool's reasoning about the matchup, not measured win rates.",
    ]
    return "\n".join(lines)


def aloud(result: Plan) -> str:
    """The plan in a few short sentences, for listening to between rounds."""
    parts = []
    if result.sell:
        parts.append(f"Sell {_spoken(result.sell)}.")
    if result.buy:
        parts.append(f"Buy {_spoken(result.buy)}.")
    else:
        parts.append("Save your cash.")
    if result.powers:
        parts.append(f"If you have a power pick, take {result.powers[0].name}.")
    if result.save_for:
        parts.append(f"Next, save for {result.save_for[0].name}.")
    if result.targets:
        parts.append(f"Go for {result.targets[0]} first.")
    return " ".join(parts)


def explain(name: str) -> str:
    """What an item or power does, for a quick question."""
    data = load()
    for item in data["items"]:
        if item["name"] == name:
            whose = f" for {item['hero']}" if "hero" in item else ""
            return f"{name}, an item{whose}, costs {item['cost']:,}: {item['gives']}."
    hero, power = next(
        (h, p) for h, kit in data["heroes"].items() for p in kit["powers"] if p["name"] == name
    )
    return f"{name}, a power for {hero}: {power['gives']}."


def _spoken(choices: list[Choice]) -> str:
    *most, last = [c.name for c in choices]
    return f"{', '.join(most)} and {last}" if most else last


def _line(choice: Choice, needs: Needs, start: str = "") -> str:
    cost = f" ({choice.cost:,})" if choice.cost else ""
    return f"- {start}**{choice.name}**{cost}: {choice.gives}. {reasoning(choice, needs)}".rstrip()


def _similar(memory: Memory, s: Situation, limit: int = 3) -> list[StadiumRound]:
    rounds = memory.stadium_rounds(s.hero)
    return [r for r in rounds if len(set(r.enemies) & set(s.enemies)) >= SHARED][:limit]


def _recall(r: StadiumRound) -> str:
    parts = [f"- {'Won' if r.won else 'Lost'} into {', '.join(r.enemies)}"]
    if r.powers or r.items:
        parts.append(f"with {', '.join([*r.powers, *r.items])}")
    text = " ".join(parts) + "."
    if r.problems:
        text += f" Trouble: {', '.join(p.replace('_', ' ') for p in r.problems)}."
    return text + (f" Your note: {r.note}" if r.note else "")


def record(
    memory: Memory, situation: Situation, won: bool, note: str = "", seq: int | None = None
) -> tuple[StadiumRound, int]:
    """Save how a round went, so later plans can use it. With `seq`, correct that round."""
    s = resolve(situation)
    played = StadiumRound(
        s.hero, s.enemies, s.allies, s.powers, s.items, won, s.problems, note.strip()
    )
    return played, memory.save_stadium_round(played, seq)


def results(memory: Memory, hero: str = "", enemies: Sequence[str] = ()) -> str:
    """The player's saved results as Markdown: every hero, or one hero in detail.

    With `enemies`, only rounds where all of them were on the other team count.
    """
    heroes = list(load()["opponents"])
    if hero:
        hero = match(hero, heroes, "Stadium hero")
    enemies = list(dict.fromkeys(match(e, heroes, "Stadium hero") for e in enemies))
    saved = [r for name in memory.stadium_records() for r in memory.stadium_rounds(name)]
    saved = [r for r in saved if hero in ("", r.hero)]
    if not saved:
        return _none_saved(hero)
    kept = [r for r in saved if set(enemies) <= set(r.enemies)]
    limits = []
    if enemies:
        on = f" on {hero}" if hero else ""
        team = " and ".join(enemies) + (" on the same team" if len(enemies) > 1 else "")
        limits = [f"Only rounds against {team}: {len(kept)} of your {_rounds(len(saved))}{on}."]
        if not kept:
            return limits[0]
        limits.append("")
    return "\n".join(_hero_results(hero, kept, limits) if hero else _all_results(kept, limits))


def _all_results(rounds: list[StadiumRound], limits: list[str]) -> list[str]:
    played = Counter(r.hero for r in rounds)
    won = Counter(r.hero for r in rounds if r.won)
    order = sorted(played, key=lambda h: (-played[h], h))
    return [
        "# Stadium record",
        "",
        *limits,
        *(f"- {hero}: {_tally(won[hero], played[hero])}" for hero in order),
        "",
        "For matchups, powers and items, add a hero: tgc record Winston",
    ]


def _hero_results(hero: str, rounds: list[StadiumRound], limits: list[str]) -> list[str]:
    wins = sum(r.won for r in rounds)
    lines = [f"# {hero} in Stadium", "", *limits, f"**{_tally(wins, len(rounds))}.**"]

    faced, beaten = _count(rounds, "enemies")
    # One lost round shouldn't outrank a matchup that keeps going badly, so small samples go last.
    order = sorted(
        faced, key=lambda e: (faced[e] < ENOUGH, beaten[e] / faced[e], beaten[e] - faced[e], e)
    )
    if order:
        lines += ["", "## Matchups, worst first", ""]
    lines += [f"- {e}: {_tally(beaten[e], faced[e])}{_few(faced[e])}" for e in order]

    problems = Counter(p for r in rounds if not r.won for p in r.problems)
    if problems:
        lines += ["", "## Problems in lost rounds, most common first", ""]
        ranked = sorted(problems.items(), key=lambda p: (-p[1], p[0]))
        lines += [f"- {name.replace('_', ' ').capitalize()}: {_rounds(n)}" for name, n in ranked]
    elif wins < len(rounds):
        lines += ["", "You haven't reported any problems in these lost rounds."]

    if any(r.powers or r.items for r in rounds):
        lines += [
            "",
            "The powers and items below show what went together with winning. That is not proof of",
            "the cause: items, for example, are bought more in rounds that are already going well.",
        ]
    lines += _choice_results(rounds, "powers", wins / len(rounds))
    lines += _choice_results(rounds, "items", wins / len(rounds))
    return lines


def _choice_results(rounds: list[StadiumRound], kind: str, overall: float) -> list[str]:
    """How rounds with each power or item went. `kind` is "powers" or "items"."""
    had, won = _count(rounds, kind)
    order = sorted(had, key=lambda c: (had[c] < ENOUGH, -won[c] / had[c], -had[c], c))
    lines = ["", f"## {kind.capitalize()}, highest win rate first", ""]
    lines += [
        f"- {c}: {won[c] / had[c]:.0%} won, {overall:.0%} overall."
        f" {_tally(won[c], had[c])}{_few(had[c])}"
        for c in order
    ]
    missing = sum(not getattr(r, kind) for r in rounds)
    if missing:
        lines += [""] if order else []
        lines.append(f"Left out of this section: {_rounds(missing)} with no {kind} recorded.")
    return lines


def _count(rounds: list[StadiumRound], kind: str) -> tuple[Counter[str], Counter[str]]:
    """For each enemy, power or item: the rounds that had it, and how many of those were won."""
    return (
        Counter(name for r in rounds for name in getattr(r, kind)),
        Counter(name for r in rounds if r.won for name in getattr(r, kind)),
    )


def _few(count: int) -> str:
    return " (too few to judge)" if count < ENOUGH else ""


def rounds(memory: Memory, hero: str = "", limit: int = 20) -> str:
    """The player's newest saved rounds, one per line, with the numbers used to correct them."""
    if hero:
        hero = match(hero, list(load()["opponents"]), "Stadium hero")
    shown = memory.recent_stadium_rounds(hero, limit)
    if not shown:
        return _none_saved(hero)
    lines = [_numbered(number, played) for number, played in shown.items()]
    records = memory.stadium_records()
    total = records[hero][1] if hero else sum(count for _, count in records.values())
    if total > len(shown):
        lines += ["", f"Showing the newest {len(shown)} of {total}. See more with --limit."]
    return "\n".join(lines)


def saved_round(memory: Memory, number: int) -> str:
    """One saved round, as `rounds` lists it."""
    played = memory.stadium_round(number)
    if not played:
        raise StadiumError(f"There is no saved round {number}. To see the numbers: tgc rounds")
    return _numbered(number, played)


def flip(memory: Memory, number: int) -> str:
    """Correct a round saved with the wrong result, and return it as it is now."""
    saved_round(memory, number)
    memory.flip_stadium_round(number)
    return saved_round(memory, number)


def _numbered(number: int, r: StadiumRound) -> str:
    text = f"{number}. {r.hero}, {'win' if r.won else 'loss'}"
    if r.enemies:
        text += f" into {', '.join(r.enemies)}"
    if r.problems:
        text += f". Problems: {', '.join(p.replace('_', ' ') for p in r.problems)}"
    return text + (f". Note: {' '.join(r.note.split())}" if r.note else "")


def _none_saved(hero: str = "") -> str:
    typed = f'"{hero}"' if " " in hero else hero or "Winston"
    on = f" on {hero}" if hero else ""
    return f"No Stadium rounds saved{on} yet. {HOW_TO_SAVE.format(hero=typed)}"


def _tally(wins: int, rounds: int) -> str:
    losses = rounds - wins
    won = f"{wins} win{'' if wins == 1 else 's'}"
    lost = f"{losses} loss{'' if losses == 1 else 'es'}"
    return f"{won}, {lost}, {_rounds(rounds)}"


def _rounds(count: int) -> str:
    return f"{count} round{'' if count == 1 else 's'}"
