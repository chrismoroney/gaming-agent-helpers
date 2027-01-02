"""Turn a Match into findings with plain code, so every claim can be checked.

The thresholds are starting guesses, not established benchmarks. Tune them
against your own matches and record the result as a case in evals/cases.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import Death, Match, clock


@dataclass(frozen=True)
class Thresholds:
    unspent: int = 1600
    objective_window_s: float = 60
    repeat_death_s: float = 120
    outnumbered_by: int = 2


@dataclass(frozen=True)
class Finding:
    code: str
    title: str
    count: int
    evidence: list[str]
    advice: str


# code -> (title, advice, weight used to rank findings against each other)
RULES: dict[str, tuple[str, str, float]] = {
    "death_before_objective": (
        "Deaths shortly before losing an objective",
        "When one of your objectives is under pressure, stay alive first and fight second.",
        1.5,
    ),
    "isolated_death": (
        "Deaths alone against several enemies",
        "Before pushing past your team, check where at least two allies are.",
        1.25,
    ),
    "unspent_death": (
        "Deaths while holding a lot of unspent currency",
        "Shop before you join the next fight once you can afford an item.",
        1.0,
    ),
    "repeat_death": (
        "Deaths soon after the previous one",
        "After respawning, take one safe wave or camp before you contest again.",
        1.0,
    ),
}


# Rules that every match has the data for. The others need details a replay may leave out.
ALWAYS_MEASURED = frozenset({"death_before_objective", "repeat_death"})


def analyze(match: Match, limits: Thresholds | None = None) -> list[Finding]:
    """Return findings with at least one occurrence, in RULES order."""
    limits = limits or Thresholds()
    deaths = sorted(match.deaths, key=lambda d: d.t)
    hits: dict[str, list[str]] = {code: [] for code in RULES}

    for index, death in enumerate(deaths):
        at = clock(death.t)

        lost = [o for o in match.objectives_lost if 0 <= o.t - death.t <= limits.objective_window_s]
        if lost:
            first = min(lost, key=lambda o: o.t)
            hits["death_before_objective"].append(
                f"{at}: died {first.t - death.t:.0f}s before losing a {first.kind}"
            )

        if _isolated(death, limits):
            hits["isolated_death"].append(
                f"{at}: no allies nearby, {death.enemies_near} enemies nearby"
            )

        if death.unspent is not None and death.unspent >= limits.unspent:
            hits["unspent_death"].append(f"{at}: died holding {death.unspent:,}")

        if index and death.t - deaths[index - 1].t <= limits.repeat_death_s:
            gap = death.t - deaths[index - 1].t
            hits["repeat_death"].append(f"{at}: died again {gap:.0f}s after the last death")

    return [
        Finding(code, RULES[code][0], len(evidence), evidence, RULES[code][1])
        for code, evidence in hits.items()
        if evidence
    ]


def measurable(match: Match) -> set[str]:
    """Rules this match has enough data to judge. A gap in the data is not a success."""
    codes = set(ALWAYS_MEASURED)
    if all(d.unspent is not None for d in match.deaths):
        codes.add("unspent_death")
    if all(d.allies_near is not None and d.enemies_near is not None for d in match.deaths):
        codes.add("isolated_death")
    return codes


def rank(findings: list[Finding], history: list[dict[str, int]]) -> list[Finding]:
    """Put the most useful finding first. Habits seen in earlier matches count for more."""

    def score(finding: Finding) -> float:
        seen_before = sum(1 for counts in history if counts.get(finding.code))
        return finding.count * RULES[finding.code][2] + 0.5 * seen_before

    return sorted(findings, key=score, reverse=True)


def _isolated(death: Death, limits: Thresholds) -> bool:
    if death.allies_near is None or death.enemies_near is None:
        return False
    return death.allies_near == 0 and death.enemies_near >= limits.outnumbered_by
