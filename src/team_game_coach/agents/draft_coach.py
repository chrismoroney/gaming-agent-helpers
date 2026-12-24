"""Suggest junglers to learn, with reasons. For use between matches.

Always offers several options, never a single "correct" pick, and never looks up
players in a live lobby.
"""

from __future__ import annotations

from ..core.champions import MIN_GAMES, STYLE, Champion, Pick, find, load, suggest
from ..core.memory import Memory

STATUS = "working"
SUMMARY = "Suggests new League junglers that suit your style"
PLANS = {
    "gank": "Guides describe it as good at ganks or early fights",
    "farm": "Guides describe it as wanting to farm or reach level 6 first",
    None: "No source yet on whether it prefers to gank or farm, so check a guide",
}


class DraftError(Exception):
    """Something the user can fix. The message is shown as is."""


def recommend(memory: Memory, team: list[str] | None = None) -> str:
    """Return a Markdown report with three champions the player hasn't saved."""
    style = memory.style("league")
    if not any(style.values()):
        raise DraftError("No play style saved yet. Run `tgc style league` first.")
    allies = []
    for name in team or []:
        champion = find(name)
        if champion is None:
            raise DraftError(f"No single League champion matches {name!r}.")
        allies.append(champion)

    known = memory.characters("league")
    picks = suggest(style, known, memory.records("league"), allies)
    likes = ", ".join(f"{STYLE[t].lower()} ({w}/3)" for t, w in style.items() if w)
    lines = ["# Junglers to try", "", f"You like: {likes}."]
    if known:
        lines.append(f"Left out because you play them: {', '.join(known)}.")
    for number, pick in enumerate(picks, 1):
        lines += ["", f"## {number}. {pick.champion.name}", "", _scores(pick, bool(allies)), ""]
        lines += [f"- {reason}" for reason in _reasons(pick, style)]
    patch = load()[0]
    lines += [
        "",
        f"Champion data: patch {patch}. Ratings are Riot's. These show how a champion plays, not",
        "how strong it is this patch.",
    ]
    return "\n".join(lines)


def _scores(pick: Pick, has_team: bool) -> str:
    results = f"fewer than {MIN_GAMES} games" if pick.results is None else f"{pick.results}% wins"
    if pick.draft is not None:
        draft = f"{pick.draft}/100"
    else:
        draft = "team has no gaps" if has_team else "no team given"
    return f"Style fit **{pick.style}/100** · Your results: {results} · Draft fit: {draft}"


def _reasons(pick: Pick, style: dict[str, int]) -> list[str]:
    champion = pick.champion
    reasons = []
    if style.get("ganks"):
        reasons.append(PLANS[champion.plan])
        reasons.append(_early(champion))
    if style.get("skirmishes"):
        reasons.append(f"Damage {champion.damage}/3 and mobility {champion.mobility}/3")
    if style.get("engage"):
        reasons.append(f"Toughness {champion.durability}/3 and control {champion.control}/3")
    if pick.fills:
        reasons.append(f"Gives your team {' and '.join(pick.fills)}")
    level = {1: "easy", 2: "moderate", 3: "hard"}[champion.difficulty]
    reasons.append(f"Difficulty: {level} ({champion.difficulty}/3)")
    return reasons


def _early(champion: Champion) -> str:
    tools = [
        f"{label} ({', '.join(abilities)})"
        for label, abilities in (
            ("crowd control", champion.early_control),
            ("a dash", champion.early_dash),
            ("a slow", champion.early_slow),
        )
        if abilities
    ]
    text = f"Before level 6 it has {', '.join(tools)}" if tools else "Few tools for early ganks"
    if champion.ultimate_control and not champion.early_control:
        text += ", but its only hard crowd control is its ultimate"
    return text
