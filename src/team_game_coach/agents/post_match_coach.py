"""Review a finished match, pick one focus goal, and check it in the next match."""

from __future__ import annotations

import json

from ..core.analysis import ALWAYS_MEASURED, RULES, Finding, analyze, measurable, rank
from ..core.llm import LLM
from ..core.memory import Goal, Memory
from ..core.models import Match, clock

STATUS = "working"
SUMMARY = "Finds recurring mistakes in a finished match and sets one goal"

GROUP = 5  # matches in each half of the progress comparison

SYSTEM = """You are a calm, specific coach for a team-game player reviewing a finished match.
Use only the facts in the JSON. Do not add statistics, timestamps, hero abilities, items or
events that are not there. The findings come from simple rules, so treat them as things to check
in the replay, not as proof of a mistake. In under 200 words: say what pattern matters most and
why, ask one question about the decision behind it, and restate next_goal without changing it."""


class ProgressError(Exception):
    """Something the user can fix. The message is shown as is."""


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


def progress(memory: Memory, game: str, player: str | None = None) -> str:
    """Compare one player's newest GROUP reviewed matches with the GROUP before them."""
    who = (game, _reviewed_player(memory, game, player))
    counts = memory.recent_counts(*who, 2 * GROUP)
    won = memory.recent_results(*who, 2 * GROUP)
    goal = memory.goal(*who)

    lines = [f"# {game.title()} progress", ""]
    if len(memory.reviewed_players(game)) > 1:
        lines += [f"Player {who[1]}", ""]
    lines += [f"**Current goal:** {_describe(goal) if goal else 'none set'}.", ""]

    missing = 2 * GROUP - len(counts)
    if missing:
        lines += [
            f"{_matches(len(counts))} reviewed so far. Review {missing} more to compare your"
            f" newest {GROUP} with the {GROUP} before them.",
            "",
            f"**Wins:** {_wins(won)}",
            "",
            "## Average per match so far",
            "",
        ]
        for code, (title, _, _) in RULES.items():
            lines.append(f"- {title}: {_total(counts, code) / len(counts):.1f}{_mark(code)}")
    else:
        lines += [
            f"Your newest {GROUP} reviewed matches against the {GROUP} before them, in the order"
            " you reviewed them.",
            "",
            f"**Wins:** {_wins(won[GROUP:])} before, {_wins(won[:GROUP])} now",
            "",
            "## Average per match, before → now",
            "",
        ]
        for code, (title, _, _) in RULES.items():
            before, now = _total(counts[GROUP:], code), _total(counts[:GROUP], code)
            verdict = _trend(before, now)
            if code not in ALWAYS_MEASURED:
                verdict = f"maybe {verdict}"
            lines.append(
                f"- {title}: {before / GROUP:.1f} → {now / GROUP:.1f}, {verdict}{_mark(code)}"
            )
        lines += [
            "",
            '"About the same" means the two groups differ by fewer than 3 in total, or by less'
            " than a quarter of the higher one.",
        ]

    lines += [
        "",
        "† Some replays lack the data to measure this, and the saved counts don't say which."
        " Deaths that couldn't be measured are left out, so a low or falling average may be missing"
        " data and not improvement. A rise can also come from gaps in the older matches.",
    ]
    return "\n".join(lines)


def _reviewed_player(memory: Memory, game: str, wanted: str | None) -> str:
    """The player to report on. Never guesses between several, so matches are not mixed."""
    players = memory.reviewed_players(game)
    if not players:
        raise ProgressError(
            f"No {game.title()} matches reviewed yet. Review {2 * GROUP} with tgc coach to compare."
        )
    if wanted is None and len(players) == 1:
        return next(iter(players))
    if wanted in players:
        return wanted
    problem = (
        "You have reviewed matches for more than one player. Add --player with one of these IDs:"
        if wanted is None
        else f"No reviewed matches for player {wanted!r}. Names aren't saved, so use an ID:"
    )
    known = [f"  {id_} ({_matches(n)}: {played})" for id_, (n, played) in players.items()]
    raise ProgressError("\n".join([problem, *known]))


def _trend(before: int, now: int) -> str:
    """Compare the totals of two groups of GROUP matches. Fewer mistakes is better.

    Counts this small move by chance, so a change must pass both tests to be called one:
    - At least 3 in total (0.6 per match). One or two extra deaths can come from a single match.
    - At least a quarter of the higher total. Going from 20 to 17 is 3 fewer, but still small
      next to how often it happens.
    Anything less is "about the same". Like the thresholds in core/analysis.py, these are
    starting guesses. Whole totals are compared, so rounding an average can't change the answer.
    """
    change = abs(now - before)
    if change < 3 or 4 * change < max(before, now):
        return "about the same"
    return "better" if now < before else "worse"


def _total(counts: list[dict[str, int]], code: str) -> int:
    return sum(match.get(code, 0) for match in counts)


def _mark(code: str) -> str:
    return "" if code in ALWAYS_MEASURED else " †"


def _wins(results: list[bool | None]) -> str:
    known = [won for won in results if won is not None]
    unknown = len(results) - len(known)
    if not known:
        return "no known results"
    return f"{sum(known)} of {len(known)}" + (f" ({unknown} unknown)" if unknown else "")


def _matches(count: int) -> str:
    return f"{count} match" if count == 1 else f"{count} matches"
