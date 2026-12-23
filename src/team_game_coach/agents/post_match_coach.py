"""Review a finished match, pick one focus goal, and check it in the next match."""

from __future__ import annotations

import json

from ..core.analysis import RULES, Finding, analyze, measurable, rank
from ..core.llm import LLM
from ..core.memory import Goal, Memory
from ..core.models import Match, clock

STATUS = "working"
SUMMARY = "Finds recurring mistakes in a finished match and sets one goal"

SYSTEM = """You are a calm, specific coach for a team-game player reviewing a finished match.
Use only the facts in the JSON. Do not add statistics, timestamps, hero abilities, items or
events that are not there. The findings come from simple rules, so treat them as things to check
in the replay, not as proof of a mistake. In under 200 words: say what pattern matters most and
why, ask one question about the decision behind it, and restate next_goal without changing it."""


def review(match: Match, memory: Memory, llm: LLM | None = None) -> str:
    """Return a Markdown report. Reviewing the same match again returns the stored report."""
    who = (match.game, match.player.id)
    stored = memory.report(*who, match.match_id)
    if stored:
        return stored

    findings = rank(analyze(match), memory.recent_counts(*who))
    counts = {f.code: f.count for f in findings}
    old_goal = memory.goal(*who)
    progress, keep = _check(old_goal, counts, measurable(match))
    goal = old_goal if keep else _next_goal(findings)

    report = _report(match, findings, progress, goal)
    if llm:
        report += "\n\n## Coach's notes\n\n" + _coach_notes(llm, match, findings, progress, goal)

    memory.save(
        game=match.game,
        player_id=match.player.id,
        match_id=match.match_id,
        character=match.player.character,
        won=match.won,
        counts=counts,
        report=report,
        goal=goal,
    )
    return report


def _check(goal: Goal | None, counts: dict[str, int], judged: set[str]) -> tuple[str | None, bool]:
    """Describe progress on the last goal, and say whether to keep it."""
    if goal is None:
        return None, False
    if goal.code not in judged:
        return "Couldn't check the last goal: this match is missing the data for it.", True
    actual = counts.get(goal.code, 0)
    met = actual <= goal.target
    label = "Met" if met else "Not yet"
    return f"{label}: {_describe(goal)}. This match: {actual}.", not met


def _next_goal(findings: list[Finding]) -> Goal | None:
    return Goal(findings[0].code, findings[0].count // 2) if findings else None


def _describe(goal: Goal) -> str:
    title = RULES[goal.code][0]
    return f"{title} – at most {goal.target} per match"


def _report(match: Match, findings: list[Finding], progress: str | None, goal: Goal | None) -> str:
    result = {True: "Win", False: "Loss", None: "Result unknown"}[match.won]
    lines = [
        f"# {match.game.title()} match {match.match_id}",
        "",
        f"{match.player.character} · {result} · {clock(match.duration_s)}"
        f" · {len(match.deaths)} deaths",
    ]
    if progress:
        lines += ["", "## Last goal", "", progress]

    lines += ["", "## What stood out", ""]
    if not findings:
        lines.append("None of the current rules flagged anything in this match.")
    for finding in findings[:2]:
        lines.append(f"**{finding.title}** ({finding.count})")
        lines += [f"- {item}" for item in finding.evidence]
        lines.append("")
    if goal:
        lines += ["## Focus for next match", "", f"**{_describe(goal)}.** {RULES[goal.code][1]}"]
    if match.notes:
        lines += ["", "## About the data", "", *(f"- {note}" for note in match.notes)]
    return "\n".join(lines).rstrip()


def _coach_notes(
    llm: LLM, match: Match, findings: list[Finding], progress: str | None, goal: Goal | None
) -> str:
    # Only the reviewed player's character and events are sent: no names or account IDs.
    facts = {
        "game": match.game,
        "character": match.player.character,
        "won": match.won,
        "duration": clock(match.duration_s),
        "deaths": len(match.deaths),
        "findings": [
            {"title": f.title, "count": f.count, "evidence": f.evidence} for f in findings[:2]
        ],
        "last_goal": progress,
        "next_goal": _describe(goal) if goal else None,
    }
    return llm.complete(SYSTEM, json.dumps(facts, indent=2))
