"""Plan the next Overwatch Stadium round, and learn from how the last ones went."""

from __future__ import annotations

from collections import Counter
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
ENOUGH = 5  # rounds against an enemy before the record says much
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


def results(memory: Memory, hero: str = "") -> str:
    """The player's saved results as Markdown: every hero, or one hero in detail."""
    if hero:
        return _hero_results(memory, match(hero, list(load()["opponents"]), "Stadium hero"))
    records = memory.stadium_records()
    if not records:
        return _none_saved()
    lines = ["# Stadium record", ""]
    lines += [f"- {name}: {_tally(wins, rounds)}" for name, (wins, rounds) in records.items()]
    return "\n".join([*lines, "", "For matchups, add a hero: tgc record Winston"])


def _hero_results(memory: Memory, hero: str) -> str:
    rounds = memory.stadium_rounds(hero)
    if not rounds:
        return _none_saved(hero)
    lines = [f"# {hero} in Stadium", "", f"**{_tally(sum(r.won for r in rounds), len(rounds))}.**"]

    faced = Counter(enemy for r in rounds for enemy in r.enemies)
    beaten = Counter(enemy for r in rounds if r.won for enemy in r.enemies)
    # One lost round shouldn't outrank a matchup that keeps going badly, so small samples go last.
    order = sorted(
        faced, key=lambda e: (faced[e] < ENOUGH, beaten[e] / faced[e], beaten[e] - faced[e], e)
    )
    if order:
        lines += ["", "## Matchups, worst first", ""]
    for enemy in order:
        few = " (too few to judge)" if faced[enemy] < ENOUGH else ""
        lines.append(f"- {enemy}: {_tally(beaten[enemy], faced[enemy])}{few}")

    problems = Counter(p for r in rounds if not r.won for p in r.problems)
    if problems:
        lines += ["", "## Problems in lost rounds, most common first", ""]
        ranked = sorted(problems.items(), key=lambda p: (-p[1], p[0]))
        lines += [f"- {name.replace('_', ' ').capitalize()}: {_rounds(n)}" for name, n in ranked]
    elif not all(r.won for r in rounds):
        lines += ["", "You haven't reported any problems in your lost rounds."]
    return "\n".join(lines)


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
