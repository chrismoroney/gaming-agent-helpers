"""Quiz the player on Stadium matchups, going back to what they miss and who they lose to.

Questions come from the planner and its data file, never from a model. The answers to matchup
questions are the planner's judgement, so the player can disagree with one, which is kept.
"""

from __future__ import annotations

import random
from collections import Counter
from dataclasses import asdict

from ..core.memory import Memory, QuizRow
from ..core.stadium import Situation, StadiumError, load, match, resolve
from ..core.stadium_quiz import ABOUT_TEAM, CASH, KINDS, Question, build, key, powers, random_team

STATUS = "working"
SUMMARY = "Quizzes you on Stadium builds, powers and your hardest matchups"
REST = 3  # how many other answers come before a missed question returns
RECENT = 30  # don't repeat a question answered right this recently
DONT_KNOW = -1


def ask(
    memory: Memory,
    hero: str = "",
    enemies: list[str] | None = None,
    dice: random.Random | None = None,
) -> tuple[int, Question]:
    """Pick and save the next question. Its number is needed to answer it."""
    dice = dice or random.Random()
    enemies = enemies or []
    if hero or enemies:
        checked = resolve(Situation(hero or next(iter(load()["heroes"])), enemies))
        hero, enemies = checked.hero if hero else "", checked.enemies
    if len(enemies) > 5:
        raise StadiumError("Name at most five enemies.")
    done = [r for r in memory.answered() if r.disputed is None]
    question = _missed(done, hero, enemies, dice) or _fresh(memory, done, hero, enemies, dice)
    return memory.save_question(asdict(question)), question


def answer(memory: Memory, seq: int, choice: int) -> tuple[bool, str]:
    """Mark an answer (counted from 0, or DONT_KNOW) and explain it."""
    row = _row(memory, seq)
    if row.choice is not None:
        raise StadiumError("That question is already answered. Ask for a new one.")
    question = Question(**row.question)
    if choice != DONT_KNOW and not 0 <= choice < len(question.options):
        raise StadiumError(f"Pick a number from 1 to {len(question.options)}.")
    memory.answer_question(seq, choice)
    return choice == question.correct, feedback(question, choice)


def dispute(memory: Memory, seq: int, reason: str = "") -> str:
    """Keep the player's objection, and stop counting the question as a miss."""
    if _row(memory, seq).choice is None:
        raise StadiumError("Answer it first, then disagree.")
    memory.dispute_question(seq, reason.strip())
    return "Noted. It won't count, and it's saved so the coach's ratings can be checked."


def feedback(question: Question, choice: int) -> str:
    """Whether it was right, and why, in a few short sentences."""
    number, right = question.correct + 1, question.options[question.correct]
    about = question.about[question.correct]
    if choice == question.correct:
        parts = [f"Right, {right}." if not about else f"Right. {right}: {about}."]
    else:
        opening = "No problem." if choice == DONT_KNOW else "Not quite."
        parts = [f"{opening} It's {number}, {right}" + (f": {about}." if about else ".")]
    if question.why:
        parts.append(question.why)
    if choice not in (question.correct, DONT_KNOW) and question.about[choice]:
        parts.append(f"You picked {question.options[choice]}: {question.about[choice]}.")
    return " ".join(parts)


def results(memory: Memory) -> str:
    """How the player is doing, as Markdown."""
    rows = memory.answered()
    counted = [r for r in rows if r.disputed is None]
    if not rows:
        return "No quiz answers yet. Try: tgc quiz"
    lines = ["# Stadium quiz", ""]
    lines.append(f"**{sum(map(_right, counted))} of {len(counted)} right.**")
    lines.append("")
    for kind, title in KINDS.items():
        mine = [r for r in counted if r.question["kind"] == kind]
        if mine:
            lines.append(f"- {title.capitalize()}: {sum(map(_right, mine))} of {len(mine)}")
    again = [r for r in _latest(counted) if not _right(r)]
    if again:
        lines += ["", "## Still to learn", ""]
        for row in again[:10]:
            q = row.question
            lines.append(f"- {q['text']} **{q['options'][q['correct']]}**")
    hard = [(n, w) for n, w in _hard(memory, _heroes(memory)).most_common(3) if w > 0]
    if hard:
        lines += ["", "## Enemies you lose to most", ""]
        lines += [f"- {name}: {_count(net)} than you've won" for name, net in hard]
    disputed = [r for r in rows if r.disputed is not None]
    if disputed:
        lines += ["", "## Answers you disagreed with", ""]
        for row in disputed:
            q = row.question
            reason = f" You said: {row.disputed}" if row.disputed else ""
            lines.append(f"- {q['text']} The coach said {q['options'][q['correct']]}.{reason}")
    return "\n".join(lines)


def _count(net: int) -> str:
    return f"{net} more round{'s' if net > 1 else ''} lost"


def _right(row: QuizRow) -> bool:
    return row.choice == row.question["correct"]


def _row(memory: Memory, seq: int) -> QuizRow:
    row = memory.quiz_row(seq)
    if not row:
        raise StadiumError(f"There is no question {seq}. Ask for a new one.")
    return row


def _latest(rows: list[QuizRow]) -> list[QuizRow]:
    """The newest answer to each question."""
    seen: dict[tuple[str, ...], QuizRow] = {}
    for row in rows:
        seen.setdefault(Question(**row.question).key, row)
    return list(seen.values())


def _missed(
    done: list[QuizRow], hero: str, enemies: list[str], dice: random.Random
) -> Question | None:
    """The oldest question the player still gets wrong, made again from today's data."""
    resting = {r.seq for r in done[:REST]}
    for row in reversed(_latest(done)):
        old = Question(**row.question)
        fits = old.hero == hero or not hero
        if _right(row) or row.seq in resting or not fits or not set(enemies) <= set(old.enemies):
            continue
        if again := build(old.kind, old.hero, old.enemies, old.subject, old.cash, dice):
            return again
    return None


def _fresh(
    memory: Memory, done: list[QuizRow], hero: str, enemies: list[str], dice: random.Random
) -> Question:
    known = {Question(**r.question).key for r in done[:RECENT] if _right(r)}
    known |= {Question(**r.question).key for r in done[:REST]}
    heroes = [hero] if hero else _heroes(memory) or list(load()["heroes"])
    hard = _hard(memory, heroes)
    hard.update(r.question["subject"] for r in _latest(done) if not _right(r))
    everyone = load()["opponents"]
    weight = {n: 1.0 + max(0, hard[n]) for n in everyone}
    last = done[0].question["kind"] if done else ""
    kinds = [k for k in KINDS if k != last]
    if enemies:  # they asked about these enemies, so leave out general questions
        kinds = [k for k in kinds if k != "effect"] or list(ABOUT_TEAM)
    missed = Counter(r.question["kind"] for r in done[:RECENT] if not _right(r))

    for attempt in range(300):
        me = dice.choice(heroes)
        kind = dice.choices(kinds, [1 + missed[k] for k in kinds])[0]
        subject, cash, team = "", 0, []
        if kind in ABOUT_TEAM:
            team = random_team(me, enemies, weight, dice)
            cash = dice.choice(CASH) if kind == "buy" else 0
        elif kind == "matchup":
            names = enemies or [n for n in everyone if n != me]
            subject = dice.choices(names, [weight[n] for n in names])[0]
            team = [subject]
        else:
            # Half your own powers, half someone else's.
            own = dice.random() < 0.5
            subject = dice.choice([p for p in powers() if p.startswith(f"{me} / ") == own])
        if key(kind, me, team, subject, cash) in known and attempt < 200:
            continue  # after that, everything about these heroes has been asked, so repeat
        if question := build(kind, me, team, subject, cash, dice):
            return question
    raise StadiumError("No clear question fits those heroes. Try naming fewer enemies.")


def _heroes(memory: Memory) -> list[str]:
    """The player's Stadium heroes. Their roster can hold heroes who aren't in Stadium."""
    found = []
    for name in memory.characters("overwatch"):
        try:
            found.append(match(name, list(load()["heroes"]), "Stadium hero"))
        except StadiumError:
            continue
    return found


def _hard(memory: Memory, heroes: list[str]) -> Counter[str]:
    """Rounds lost minus rounds won against each enemy."""
    net: Counter[str] = Counter()
    for hero in heroes or load()["heroes"]:
        for played in memory.stadium_rounds(hero):
            for enemy in played.enemies:
                net[enemy] += -1 if played.won else 1
    return net
