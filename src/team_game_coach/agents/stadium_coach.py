"""Plan the next Overwatch Stadium round, and learn from how the last ones went."""

from __future__ import annotations

from dataclasses import replace

from ..core.memory import Memory, StadiumRound
from ..core.stadium import NEEDS, Choice, Needs, Plan, Situation, load, note_on, plan, resolve

STATUS = "working"
SUMMARY = "Plans Overwatch Stadium powers and items around both teams"
SHARED = 2  # enemies in common that make an earlier round worth recalling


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
    reasons = []
    for need in choice.covers:
        because = needs.reasons(need, 1)
        reasons.append(NEEDS[need] + (f" ({because[0]})" if because else ""))
    why = f" For {' and '.join(reasons)}." if reasons else ""
    return f"- {start}**{choice.name}**{cost}: {choice.gives}.{why}"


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
