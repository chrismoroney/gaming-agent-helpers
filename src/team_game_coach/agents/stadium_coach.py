"""Plan the next Overwatch Stadium round, and learn from how the last ones went."""

from __future__ import annotations

from dataclasses import replace

from ..core.memory import Memory, StadiumRound
from ..core.stadium import NEEDS, Choice, Needs, Situation, load, plan, resolve

STATUS = "working"
SUMMARY = "Plans Overwatch Stadium powers and items around both teams"
SHARED = 2  # enemies in common that make an earlier round worth recalling


def advise(memory: Memory, situation: Situation) -> str:
    """Return a Markdown plan. Problems from similar lost rounds count too, but for less."""
    s = resolve(situation)
    past = _similar(memory, s)
    s = replace(s, past_problems=[p for r in past if not r.won for p in r.problems])
    result = plan(s)
    data = load()
    kit = data["heroes"][s.hero]
    versus = ", ".join(s.enemies)
    lines = [f"# {s.hero} into {versus}", ""]
    lines.append(f"**Plan: {result.style}.** {kit['styles'][result.style]['plan']}.")
    if s.won != s.lost:
        lines.append(
            f"You're ahead {s.won}–{s.lost}, so this keeps more of what you have."
            if s.won > s.lost
            else f"You're behind {s.won}–{s.lost}, so this changes more to answer them."
        )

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

    lines += ["", "## Enemies, easiest to kill first", ""]
    lines += [f"- **{n}:** {data['opponents'][n]['note']}." for n in result.targets]
    if past:
        lines += ["", "## Your earlier rounds against similar teams", ""]
        lines += [_recall(r) for r in past]
    lines += [
        "",
        f"Costs and effects checked against patch notes up to {data['checked']}. The ranking is",
        "this tool's reasoning about the matchup, not measured win rates.",
    ]
    return "\n".join(lines)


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


def record(memory: Memory, situation: Situation, won: bool, note: str = "") -> StadiumRound:
    """Save how a round went, so later plans can use it."""
    s = resolve(situation)
    played = StadiumRound(
        s.hero, s.enemies, s.allies, s.powers, s.items, won, s.problems, note.strip()
    )
    memory.save_stadium_round(played)
    return played
