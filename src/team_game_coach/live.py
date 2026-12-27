"""A local page for talking to the Stadium coach during a match: `tgc live`.

The browser turns speech into text and reads answers out. This keeps track of the match and only
listens on this computer. It never sees the game itself, only what the player says.
"""

from __future__ import annotations

import json
import threading
import webbrowser
from dataclasses import asdict, dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .agents import matchup_tutor, stadium_coach
from .core.memory import Memory
from .core.stadium import Choice, Plan, Situation, StadiumError, load, note_on
from .core.stadium_quiz import Question
from .core.stadium_talk import RESET, Heard, Match, hear, quiz_reply, quiz_request, words

PORT = 8765
PAGE = Path(__file__).with_name("live.html")
MAX_BODY = 10_000


@dataclass(frozen=True)
class Moment:
    """Everything that "undo" has to bring back."""

    match: Match = Match()
    plan: Plan | None = None
    waiting_for: str = "hero"
    needs_cash: bool = False
    round: tuple[int, Situation, bool] | None = None  # the saved round, to add problems to


@dataclass
class Quiz:
    """Questions between matches. Kept apart from the match, so practice can't change it."""

    hero: str
    enemies: list[str]
    seq: int = 0
    question: Question | None = None
    picked: int | None = None
    feedback: str = ""
    right: int = 0
    total: int = 0


class Session:
    """One match, updated by what the player says."""

    def __init__(self, db: str | Path):
        self._db = db
        self._now = Moment()
        self._before: list[Moment] = []
        self._quiz: Quiz | None = None
        self._lock = threading.Lock()

    def say(self, text: str) -> dict[str, Any]:
        with self._lock:
            memory = Memory(self._db)
            try:
                return self._view(self._answer(memory, text))
            finally:
                memory.close()

    def view(self) -> dict[str, Any]:
        with self._lock:
            return self._view("")

    def _answer(self, memory: Memory, text: str) -> str:
        now = self._now
        if (request := quiz_request(text)) is not None:
            hero, enemies = request
            if not hero and not enemies:  # practise the match they are in
                hero, enemies = now.match.hero, list(now.match.enemies)
            return self._ask(memory, Quiz(hero, enemies))
        if self._quiz:
            if reply := self._quizzed(memory, self._quiz, text):
                return reply
        heard = hear(now.match, text, now.waiting_for)
        if self._quiz:
            asked = heard.action in ("tip", "explain", "build")  # a side question, so carry on
            changed = heard.match != now.match or heard.new_cash or heard.round_won is not None
            if not asked and not changed and not heard.action:
                return "Say one, two or three, or stop."
            if not asked:
                self._quiz = None  # the match is on again
        if heard.action == "undo":
            return self._undo(memory)
        if heard.action == "reset":
            self._go(Moment())
            return "New match. Who are you playing?"
        if heard.action == "tip":
            return f"{note_on(heard.about, now.match.hero)}."
        if heard.action == "explain":
            return stadium_coach.explain(heard.about)
        if heard.action == "build":
            other = Situation(heard.about, list(now.match.enemies), cash=now.match.cash)
            result = stadium_coach.think(memory, other)[1]
            return f"On {heard.about}: {stadium_coach.aloud(result)}"
        if heard.action == "focus":
            known = now.plan and now.plan.targets
            return f"Go for {known[0]} first." if known else self._question(now)
        if heard.action == "again":
            if not now.plan or now.needs_cash:
                return self._question(now)
            return stadium_coach.aloud(now.plan)
        if heard.action == "bought_all" or heard.power_taken:
            return self._take(heard)
        if heard.match == now.match and not heard.new_cash and heard.round_won is None:
            return " ".join(heard.warnings) or "Sorry, I didn't catch that."
        return self._update(memory, heard)

    def _ask(self, memory: Memory, quiz: Quiz) -> str:
        quiz.seq, quiz.question = matchup_tutor.ask(memory, quiz.hero, quiz.enemies)
        quiz.picked, quiz.feedback = None, ""
        self._quiz = quiz
        return _read_out(quiz.question)

    def _quizzed(self, memory: Memory, quiz: Quiz, text: str) -> str:
        """Handle an answer or a word to the quiz. Returns "" for anything else."""
        if RESET.search(" ".join(words(text))):
            return ""
        question = quiz.question
        reply = quiz_reply(text, question.options)
        if reply is None:
            return ""
        if reply == "stop":
            self._quiz = None
            return f"You got {quiz.right} of {quiz.total}." if quiz.total else "Quiz over."
        if reply == "next":
            return self._ask(memory, quiz)
        if reply == "again":
            return quiz.feedback or _read_out(question)
        if reply == "disagree":
            if quiz.picked is None:
                return "Answer it first, then tell me why you disagree."
            said = matchup_tutor.dispute(memory, quiz.seq, text)
            if quiz.total and not quiz.feedback.startswith("Noted"):
                quiz.total -= 1
                quiz.right -= quiz.picked == question.correct
            quiz.feedback = said
            return said
        if quiz.picked is not None:
            return "You've answered that one. Say next, or stop."
        right, quiz.feedback = matchup_tutor.answer(memory, quiz.seq, reply)
        quiz.picked = reply
        quiz.total += 1
        quiz.right += right
        return quiz.feedback

    def _update(self, memory: Memory, heard: Heard) -> str:
        now, match = self._now, heard.match
        saved = now.round
        if heard.round_won is not None and now.match.hero and now.match.enemies:
            # Save the build the round was played with, not anything bought since.
            played = _situation(now.match, problems=match.problems)
            _, seq = stadium_coach.record(memory, played, heard.round_won)
            saved = (seq, played, heard.round_won)
        elif heard.problems_added and saved:
            seq, played, won = saved
            played = _situation(match, base=played)
            stadium_coach.record(memory, played, won, seq=seq)
            saved = (seq, played, won)

        needs_cash = not heard.new_cash and (heard.round_won is not None or now.needs_cash)
        plan = None
        if match.hero:
            plan = stadium_coach.think(memory, _situation(match))[1]
        waiting = "" if match.hero and match.enemies else "enemies" if match.hero else "hero"
        self._go(Moment(match, plan, waiting, needs_cash, saved))

        said = list(heard.warnings)
        if heard.round_won is not None:
            said.append(f"{'Nice' if heard.round_won else 'Okay'}, {match.won} {match.lost}.")
        if waiting == "enemies" and match.hero != now.match.hero:  # something to start with
            said.append(f"{match.hero}. {stadium_coach.aloud(plan)} Who are you against?")
        elif waiting or needs_cash:
            said.append(self._question(self._now))
        elif heard.bought and not heard.new_cash:
            said.append(f"Got it. {match.cash:,} left.")
        elif plan:
            said.append(stadium_coach.aloud(plan))
        return " ".join(said)

    def _take(self, heard: Heard) -> str:
        """Mark what was just suggested as bought."""
        now = self._now
        if not now.plan or now.needs_cash:
            return self._question(now)
        match, said = heard.match, []
        if heard.action == "bought_all":
            items = tuple(c.name for c in [*now.plan.keep, *now.plan.buy])
            match = Match(**{**asdict(match), "items": items, "cash": now.plan.cash_left})
            said.append(f"{match.cash:,} left.")
        if heard.power_taken and now.plan.powers:
            power = now.plan.powers[0].name
            match = Match(**{**asdict(match), "powers": (*now.match.powers, power)})
            said.append(f"{power} added.")
        self._go(Moment(match, now.plan, now.waiting_for, False, now.round))
        return " ".join(["Got it.", *said, "Good luck."])

    def _go(self, moment: Moment) -> None:
        self._before = [*self._before[-19:], self._now]
        self._now = moment

    def _undo(self, memory: Memory) -> str:
        if not self._before:
            return "There's nothing to undo."
        gone, self._now = self._now, self._before.pop()
        kept = self._now.round
        if gone.round and (not kept or kept[0] != gone.round[0]):
            memory.delete_stadium_round(gone.round[0])
        elif kept:
            stadium_coach.record(memory, kept[1], kept[2], seq=kept[0])
        return "Undone."

    @staticmethod
    def _question(now: Moment) -> str:
        if not now.match.hero:
            return "Who are you playing?"
        if not now.match.enemies:
            return f"{now.match.hero}. Who are you against?"
        return "How much cash do you have?"

    def _quiz_view(self) -> dict[str, Any] | None:
        quiz = self._quiz
        if not quiz or not quiz.question:
            return None
        done = quiz.picked is not None
        return {
            "text": quiz.question.text,
            "options": quiz.question.options,
            "picked": quiz.picked,
            "correct": quiz.question.correct if done else None,
            "right": quiz.right,
            "total": quiz.total,
        }

    def _view(self, reply: str) -> dict[str, Any]:
        now = self._now
        view: dict[str, Any] = {
            "reply": reply,
            "match": asdict(now.match),
            "asking": bool(self._quiz or now.waiting_for or now.needs_cash),
            "quiz": self._quiz_view(),
            "plan": None,
            "heroes": sorted(load()["heroes"]),
        }
        if now.plan and not now.needs_cash:
            kit = load()["heroes"][now.match.hero]
            view["plan"] = {
                "style": kit["styles"][now.plan.style]["plan"],
                "powers": [_card(c) for c in now.plan.powers],
                "buy": [_card(c) for c in now.plan.buy if c.name not in now.match.items],
                "sell": [_card(c) for c in now.plan.sell if c.name in now.match.items],
                "later": [_card(c) for c in now.plan.save_for],
                "notes": [
                    *now.plan.combos,
                    *(f"{n}: {note_on(n, now.match.hero)}" for n in now.plan.targets),
                ],
            }
        return view


def _read_out(question: Question) -> str:
    numbers = ("One", "Two", "Three")
    options = [f"{n}: {o}." for n, o in zip(numbers, question.options, strict=True)]
    return " ".join([question.text, *options])


def _card(choice: Choice) -> dict[str, Any]:
    return {"name": choice.name, "cost": choice.cost, "gives": choice.gives}


def _situation(
    match: Match, problems: tuple[str, ...] | None = None, base: Situation | None = None
) -> Situation:
    """The match as the planner wants it. With `base`, only its problems are updated."""
    if base:
        return Situation(**{**asdict(base), "problems": list(match.problems)})
    return Situation(
        hero=match.hero,
        enemies=list(match.enemies),
        allies=list(match.allies),
        cash=match.cash,
        items=list(match.items),
        powers=list(match.powers),
        won=match.won,
        lost=match.lost,
        problems=list(match.problems if problems is None else problems),
        killed_by=list(match.killed_by),
    )


def make_server(db: str | Path, port: int = PORT) -> ThreadingHTTPServer:
    session = Session(db)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if not self._is_local():
                return
            if self.path == "/":
                self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif self.path == "/state":
                self._json(200, session.view())
            else:
                self._json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            if not self._is_local():
                return
            # Browsers won't send JSON here from another site without asking first.
            if self.path != "/say" or self.headers.get_content_type() != "application/json":
                self._json(404, {"error": "Not found"})
                return
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= MAX_BODY:
                    raise ValueError
                text = json.loads(self.rfile.read(size))["text"]
                if not isinstance(text, str):
                    raise ValueError
            except (ValueError, KeyError, TypeError):
                self._json(400, {"error": "Send JSON with some text."})
                return
            try:
                self._json(200, session.say(text))
            except StadiumError as error:
                self._json(200, {**session.view(), "reply": str(error)})

        def _is_local(self) -> bool:
            """Refuse other host names, so a website can't point its own name at this page."""
            port = self.server.server_address[1]
            if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
                return True
            self._json(403, {"error": "Open this on the computer it runs on."})
            return False

        def _json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data, ensure_ascii=False).encode()
            self._send(status, body, "application/json; charset=utf-8")

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve(db: str | Path, port: int = PORT, open_browser: bool = True) -> None:
    address = f"http://localhost:{port}"
    try:
        server = make_server(db, port)
    except OSError as error:
        raise RuntimeError(
            f"Port {port} is in use. The coach may already be open at {address}, "
            "or pick another with --port."
        ) from error
    print(f"Stadium coach: {address}\nLeave this window open. Press Ctrl+C to stop.", flush=True)
    if open_browser:
        webbrowser.open(address)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        server.server_close()
