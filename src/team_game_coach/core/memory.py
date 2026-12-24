"""Local SQLite history: reviewed matches and the current focus goal per game."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path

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
    PRIMARY KEY (game, character)
);
"""


@dataclass(frozen=True)
class Goal:
    code: str
    target: int  # at most this many occurrences in a match


class Memory:
    def __init__(self, path: str | Path):
        if str(path) != ":memory:":
            path = Path(path).expanduser()
            path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path)
        self._db.row_factory = sqlite3.Row
        self._db.executescript(SCHEMA)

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

    def add_characters(self, game: str, names: list[str]) -> None:
        with self._db:
            self._db.executemany(
                "INSERT OR IGNORE INTO roster VALUES (?,?)", [(game, name) for name in names]
            )

    def remove_characters(self, game: str, names: list[str]) -> None:
        with self._db:
            self._db.executemany(
                "DELETE FROM roster WHERE game=? AND character=?", [(game, name) for name in names]
            )

    def characters(self, game: str) -> list[str]:
        rows = self._db.execute(
            "SELECT character FROM roster WHERE game=? ORDER BY character", (game,)
        )
        return [row["character"] for row in rows]
