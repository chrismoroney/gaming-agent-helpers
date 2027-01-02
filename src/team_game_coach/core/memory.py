"""Local SQLite history: reviewed matches and the current focus goal per game."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import roles

DEFAULT_DB = "~/.team-game-coach/history.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS matches (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    game TEXT NOT NULL,
    player_id TEXT NOT NULL,
    match_id TEXT NOT NULL,
    character TEXT NOT NULL,
    won INTEGER,
    counts TEXT NOT NULL,
    report TEXT NOT NULL,
    UNIQUE (game, player_id, match_id)
);
CREATE TABLE IF NOT EXISTS goals (
    game TEXT NOT NULL,
    player_id TEXT NOT NULL,
    code TEXT NOT NULL,
    target INTEGER NOT NULL,
    PRIMARY KEY (game, player_id)
);
CREATE TABLE IF NOT EXISTS roster (
    game TEXT NOT NULL,
    character TEXT NOT NULL COLLATE NOCASE,
    role TEXT,
    PRIMARY KEY (game, character)
);
CREATE TABLE IF NOT EXISTS style (
    game TEXT NOT NULL,
    trait TEXT NOT NULL,
    weight INTEGER NOT NULL,
    PRIMARY KEY (game, trait)
);
CREATE TABLE IF NOT EXISTS stadium_rounds (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    hero TEXT NOT NULL,
    won INTEGER NOT NULL,
    details TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS quiz (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    choice INTEGER,
    disputed TEXT
);
"""


class NoReviewError(LookupError):
    """There is no saved review of the match that was asked for."""


@dataclass(frozen=True)
class Goal:
    code: str
    target: int  # at most this many occurrences in a match


@dataclass(frozen=True)
class StadiumRound:
    hero: str
    enemies: list[str]
    allies: list[str]
    powers: list[str]
    items: list[str]
    won: bool
    problems: list[str]
    note: str = ""


@dataclass(frozen=True)
class QuizRow:
    seq: int
    question: dict[str, Any]
    choice: int | None  # None until answered, -1 for "I don't know"
    disputed: str | None  # why the player thinks the answer is wrong


class Memory:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            path = Path(path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)
        self._upgrade()

    def _upgrade(self) -> None:
        """Add columns that databases from earlier versions don't have."""
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(roster)")}
        if "role" not in columns:
            with self._db:
                self._db.execute("ALTER TABLE roster ADD COLUMN role TEXT")

    def close(self) -> None:
        self._db.close()

    def report(self, game: str, player_id: str, match_id: str) -> str | None:
        row = self._db.execute(
            "SELECT report FROM matches WHERE game=? AND player_id=? AND match_id=?",
            (game, player_id, match_id),
        ).fetchone()
        return row["report"] if row else None

    def recent_counts(self, game: str, player_id: str, limit: int = 5) -> list[dict[str, int]]:
        rows = self._db.execute(
            "SELECT counts FROM matches WHERE game=? AND player_id=? ORDER BY seq DESC LIMIT ?",
            (game, player_id, limit),
        )
        return [json.loads(row["counts"]) for row in rows]

    def reviewed_players(self, game: str) -> dict[str, tuple[int, str]]:
        """Each reviewed player's match count and characters, most recently reviewed first."""
        rows = self._db.execute(
            "SELECT player_id, COUNT(*) AS matches, GROUP_CONCAT(DISTINCT character) AS played"
            " FROM matches WHERE game=? GROUP BY player_id ORDER BY MAX(seq) DESC",
            (game,),
        )
        return {
            row["player_id"]: (row["matches"], ", ".join(sorted(row["played"].split(","))))
            for row in rows
        }

    def recent_results(self, game: str, player_id: str, limit: int) -> list[bool | None]:
        """Whether each of the newest matches was won, or None if unknown. Newest first."""
        rows = self._db.execute(
            "SELECT won FROM matches WHERE game=? AND player_id=? ORDER BY seq DESC LIMIT ?",
            (game, player_id, limit),
        )
        return [None if row["won"] is None else bool(row["won"]) for row in rows]

    def goal(self, game: str, player_id: str) -> Goal | None:
        row = self._db.execute(
            "SELECT code, target FROM goals WHERE game=? AND player_id=?", (game, player_id)
        ).fetchone()
        return Goal(row["code"], row["target"]) if row else None

    def save(
        self,
        *,
        game: str,
        player_id: str,
        match_id: str,
        character: str,
        won: bool | None,
        counts: dict[str, int],
        report: str,
        goal: Goal | None,
    ) -> None:
        """Store the match and the next goal together, or neither."""
        with self._db:
            self._db.execute(
                "INSERT INTO matches (game, player_id, match_id, character, won, counts, report)"
                " VALUES (?,?,?,?,?,?,?)",
                (game, player_id, match_id, character, won, json.dumps(counts), report),
            )
            self._db.execute("DELETE FROM goals WHERE game=? AND player_id=?", (game, player_id))
            if goal:
                self._db.execute(
                    "INSERT INTO goals VALUES (?,?,?,?)",
                    (game, player_id, goal.code, goal.target),
                )

    def history(self, limit: int = 20) -> list[sqlite3.Row]:
        return self._db.execute(
            "SELECT game, match_id, character, won, counts, report"
            " FROM matches ORDER BY seq DESC LIMIT ?",
            (limit,),
        ).fetchall()

    def reviews(self, match_id: str) -> list[sqlite3.Row]:
        """Every review of one match, newest first. "last" means the newest reviewed match."""
        columns = "SELECT game, match_id, character, won, counts, report FROM matches"
        if match_id == "last":
            rows = self._db.execute(
                f"{columns} WHERE (game, match_id) ="
                " (SELECT game, match_id FROM matches ORDER BY seq DESC LIMIT 1)"
                " ORDER BY seq DESC"
            ).fetchall()
            if not rows:
                raise NoReviewError("No matches reviewed yet.")
            return rows
        rows = self._db.execute(
            f"{columns} WHERE match_id=? ORDER BY seq DESC", (match_id,)
        ).fetchall()
        if not rows:
            raise NoReviewError(f"There is no saved review of match {match_id}.")
        return rows

    def records(self, game: str) -> dict[str, tuple[int, int]]:
        """Wins and games per character, leaving out matches with no known result."""
        rows = self._db.execute(
            "SELECT character, SUM(won) AS wins, COUNT(won) AS games FROM matches"
            " WHERE game=? AND won IS NOT NULL GROUP BY character",
            (game,),
        )
        return {row["character"]: (row["wins"], row["games"]) for row in rows}

    def set_style(self, game: str, weights: dict[str, int]) -> None:
        with self._db:
            self._db.execute("DELETE FROM style WHERE game=?", (game,))
            self._db.executemany(
                "INSERT INTO style VALUES (?,?,?)", [(game, t, w) for t, w in weights.items()]
            )

    def style(self, game: str) -> dict[str, int]:
        rows = self._db.execute("SELECT trait, weight FROM style WHERE game=?", (game,))
        return {row["trait"]: row["weight"] for row in rows}

    def save_stadium_round(self, played: StadiumRound, seq: int | None = None) -> int:
        """Store a round and return its number. Pass that number to replace the round."""
        details = asdict(played)
        hero, won = details.pop("hero"), details.pop("won")
        with self._db:
            cursor = self._db.execute(
                "INSERT OR REPLACE INTO stadium_rounds (seq, hero, won, details) VALUES (?,?,?,?)",
                (seq, hero, won, json.dumps(details, ensure_ascii=False)),
            )
        return cursor.lastrowid

    def delete_stadium_round(self, seq: int) -> None:
        with self._db:
            self._db.execute("DELETE FROM stadium_rounds WHERE seq=?", (seq,))

    def flip_stadium_round(self, seq: int) -> None:
        """Change a win to a loss or the reverse, and leave the rest of the round alone."""
        with self._db:
            self._db.execute("UPDATE stadium_rounds SET won = NOT won WHERE seq=?", (seq,))

    def stadium_round(self, seq: int) -> StadiumRound | None:
        row = self._db.execute("SELECT * FROM stadium_rounds WHERE seq=?", (seq,)).fetchone()
        return self._stadium_round(row) if row else None

    def stadium_rounds(self, hero: str) -> list[StadiumRound]:
        """Every saved round on this hero, newest first."""
        rows = self._db.execute(
            "SELECT * FROM stadium_rounds WHERE hero=? ORDER BY seq DESC", (hero,)
        )
        return [self._stadium_round(row) for row in rows]

    def recent_stadium_rounds(self, hero: str = "", limit: int = 20) -> dict[int, StadiumRound]:
        """The newest rounds by number, newest first, on one hero or on all of them."""
        rows = self._db.execute(
            "SELECT * FROM stadium_rounds WHERE ? IN ('', hero) ORDER BY seq DESC LIMIT ?",
            (hero, limit),
        )
        return {row["seq"]: self._stadium_round(row) for row in rows}

    @staticmethod
    def _stadium_round(row: sqlite3.Row) -> StadiumRound:
        return StadiumRound(hero=row["hero"], won=bool(row["won"]), **json.loads(row["details"]))

    def stadium_records(self) -> dict[str, tuple[int, int]]:
        """Wins and rounds for each hero with saved rounds, most played first."""
        rows = self._db.execute(
            "SELECT hero, SUM(won) AS wins, COUNT(*) AS rounds FROM stadium_rounds"
            " GROUP BY hero ORDER BY rounds DESC, hero"
        )
        return {row["hero"]: (row["wins"], row["rounds"]) for row in rows}

    def save_question(self, question: dict[str, Any]) -> int:
        text = json.dumps(question, ensure_ascii=False)
        with self._db:
            cursor = self._db.execute("INSERT INTO quiz (question) VALUES (?)", (text,))
        return cursor.lastrowid

    def quiz_row(self, seq: int) -> QuizRow | None:
        row = self._db.execute("SELECT * FROM quiz WHERE seq=?", (seq,)).fetchone()
        return self._quiz_row(row) if row else None

    def answer_question(self, seq: int, choice: int) -> None:
        with self._db:
            self._db.execute("UPDATE quiz SET choice=? WHERE seq=?", (choice, seq))

    def dispute_question(self, seq: int, reason: str) -> None:
        with self._db:
            self._db.execute("UPDATE quiz SET disputed=? WHERE seq=?", (reason, seq))

    def answered(self) -> list[QuizRow]:
        """Every answered question, newest first."""
        rows = self._db.execute("SELECT * FROM quiz WHERE choice IS NOT NULL ORDER BY seq DESC")
        return [self._quiz_row(row) for row in rows]

    @staticmethod
    def _quiz_row(row: sqlite3.Row) -> QuizRow:
        return QuizRow(row["seq"], json.loads(row["question"]), row["choice"], row["disputed"])

    def add_characters(self, game: str, names: list[str], role: str | None = None) -> None:
        """Save characters. With a role, also set it on any that are already saved."""
        if role is not None:
            role = roles.parse(game, role)
        with self._db:
            self._db.executemany(
                "INSERT INTO roster (game, character, role) VALUES (?,?,?)"
                " ON CONFLICT (game, character) DO UPDATE"
                " SET role=excluded.role WHERE excluded.role IS NOT NULL",
                [(game, name, role) for name in names],
            )

    def remove_characters(self, game: str, names: list[str]) -> None:
        with self._db:
            self._db.executemany(
                "DELETE FROM roster WHERE game=? AND character=?", [(game, name) for name in names]
            )

    def characters(self, game: str) -> list[str]:
        return list(self.roster(game))

    def roster(self, game: str) -> dict[str, str | None]:
        """Each saved character and its role, or None if no role was given."""
        rows = self._db.execute(
            "SELECT character, role FROM roster WHERE game=? ORDER BY character", (game,)
        )
        return {row["character"]: row["role"] for row in rows}
