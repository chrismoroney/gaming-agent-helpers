"""Game-neutral description of one finished match, seen from one player's side.

Adapters produce a Match. Everything after that works on this model only.
None always means "the source didn't record this", never zero.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(frozen=True)
class Player:
    id: str
    name: str
    character: str


@dataclass(frozen=True)
class Death:
    t: float  # match-clock seconds
    killer: str | None = None  # character name, not the person's name
    unspent: int | None = None  # currency held when the player died
    allies_near: int | None = None
    enemies_near: int | None = None


@dataclass(frozen=True)
class ObjectiveLoss:
    t: float
    kind: str


@dataclass(frozen=True)
class Match:
    game: str
    match_id: str
    duration_s: float
    won: bool | None
    player: Player
    deaths: list[Death] = field(default_factory=list)
    objectives_lost: list[ObjectiveLoss] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Match:
        return cls(
            **{
                **data,
                "player": Player(**data["player"]),
                "deaths": [Death(**d) for d in data.get("deaths", [])],
                "objectives_lost": [ObjectiveLoss(**o) for o in data.get("objectives_lost", [])],
            }
        )


def clock(seconds: float) -> str:
    sign = "-" if seconds < 0 else ""
    minutes, secs = divmod(int(abs(seconds)), 60)
    return f"{sign}{minutes}:{secs:02d}"
