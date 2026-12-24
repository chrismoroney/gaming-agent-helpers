"""Read a finished Deadlock match from a .dem replay, using the Boon parser."""

from __future__ import annotations

import math
import os
import ssl
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import certifi

from ..core.models import Death, Match, ObjectiveLoss, Player
from . import AdapterError

UNITS_PER_METER = 39.37  # treats one Source unit as one inch
NEARBY_M = 30.0
STANDARD_MODE = 1  # Boon's id for 6v6
SAMPLE_SECONDS = 1.0

Row = dict[str, Any]


def load(path: str | Path, player: str) -> Match:
    """Load a replay. `player` is a Steam ID or an exact in-game name."""
    try:
        import boon
    except ImportError as error:
        raise AdapterError("Install the Deadlock extra: pip install -e '.[deadlock]'") from error

    path = Path(path)
    try:
        demo = boon.Demo(str(path), preload=False)
    except FileNotFoundError as error:
        raise AdapterError(f"Replay not found: {path}") from error
    except (boon.InvalidDemoError, boon.DemoHeaderError, boon.DemoInfoError) as error:
        raise AdapterError(f"Not a readable Deadlock replay: {path} ({error})") from error

    if demo.game_mode != STANDARD_MODE:
        raise AdapterError("Only standard 6v6 matches are supported.")

    notes = []
    if demo.pregame_seconds is None:
        notes.append("No match clock in this replay, so times count from the start of recording.")
        to_seconds = demo.tick_to_seconds
    else:
        to_seconds = demo.tick_to_match_seconds

    _use_certificates()
    try:
        heroes = boon.hero_names()
    except boon.data.DataError:
        heroes = {}
        notes.append("Hero names could not be downloaded, so heroes are shown by number.")

    demo.load("kills", "objectives")
    end_tick = demo.game_over_tick or demo.total_ticks
    return build_match(
        match_id=str(demo.match_id or f"file:{path.stem}"),
        player=player,
        players=demo.players.to_dicts(),
        kills=demo.kills.to_dicts(),
        objectives=demo.objectives.select(
            "tick", "objective_type", "team_num", "health", "entity_id", "entity_serial"
        ).to_dicts(),
        states=demo.snapshots("player_ticks", seconds=SAMPLE_SECONDS)
        .select("tick", "steam_id", "is_alive", "souls", "x", "y", "z")
        .to_dicts(),
        winner=demo.winning_team_num,
        end_tick=end_tick,
        max_state_age=int(demo.tick_rate * SAMPLE_SECONDS * 3),
        to_seconds=to_seconds,
        heroes=heroes,
        notes=notes,
    )


def _use_certificates() -> None:
    """Python from python.org on macOS has no certificates, so Boon's downloads would fail."""
    paths = ssl.get_default_verify_paths()
    if not paths.cafile and not paths.capath:
        os.environ["SSL_CERT_FILE"] = certifi.where()


def build_match(
    *,
    match_id: str,
    player: str,
    players: list[Row],
    kills: Iterable[Row],
    objectives: Iterable[Row],
    states: Iterable[Row],
    winner: int | None,
    end_tick: int,
    max_state_age: int,
    to_seconds: Callable[[int], float],
    heroes: dict[int, str],
    notes: list[str],
) -> Match:
    """Build a Match from plain rows. Kept apart from Boon so it can be tested."""
    me = _find_player(players, player)
    team_of = {p["steam_id"]: p["team_num"] for p in players}

    def hero(hero_id: int) -> str:
        return heroes.get(hero_id, f"Hero {hero_id}")

    my_kills = [k for k in kills if k["victim_hero_id"] == me["hero_id"] and k["tick"] <= end_tick]
    before = _states_before(states, [k["tick"] for k in my_kills], max_state_age)

    deaths = []
    for kill in my_kills:
        others = before.get(kill["tick"], {})
        mine = others.get(me["steam_id"])
        allies = enemies = unspent = None
        if mine:
            unspent = mine["souls"]
            near = [
                sid
                for sid, state in others.items()
                if sid != me["steam_id"] and state["is_alive"] and _meters(mine, state) <= NEARBY_M
            ]
            allies = sum(team_of.get(sid) == me["team_num"] for sid in near)
            enemies = len(near) - allies
        attacker = kill["attacker_hero_id"]
        deaths.append(
            Death(
                t=to_seconds(kill["tick"]),
                killer=hero(attacker) if attacker else None,
                unspent=unspent,
                allies_near=allies,
                enemies_near=enemies,
            )
        )

    return Match(
        game="deadlock",
        match_id=match_id,
        duration_s=to_seconds(end_tick),
        won=None if winner is None else winner == me["team_num"],
        player=Player(str(me["steam_id"]), me["player_name"], hero(me["hero_id"])),
        deaths=deaths,
        objectives_lost=_objectives_lost(objectives, me["team_num"], end_tick, to_seconds),
        notes=notes,
    )


def _find_player(players: list[Row], wanted: str) -> Row:
    found = [p for p in players if str(p["steam_id"]) == wanted]
    found = found or [p for p in players if p["player_name"].casefold() == wanted.casefold()]
    if len(found) == 1:
        return found[0]
    if found:
        raise AdapterError(f"Several players are named {wanted!r}. Use a Steam ID instead.")
    names = ", ".join(sorted(p["player_name"] for p in players))
    raise AdapterError(f"No player {wanted!r} in this match. Players: {names}")


def _states_before(
    states: Iterable[Row], ticks: list[int], max_age: int
) -> dict[int, dict[int, Row]]:
    """For each tick, every player's state in the last sample strictly before it."""
    samples: dict[int, dict[int, Row]] = {}
    for row in states:
        if row["steam_id"] is not None:
            samples.setdefault(row["tick"], {})[row["steam_id"]] = row
    result = {}
    for tick in ticks:
        earlier = [t for t in samples if tick - max_age <= t < tick]
        if earlier:
            result[tick] = samples[max(earlier)]
    return result


def _objectives_lost(
    rows: Iterable[Row], team: int, end_tick: int, to_seconds: Callable[[int], float]
) -> list[ObjectiveLoss]:
    lost: list[ObjectiveLoss] = []
    destroyed = set()
    for row in sorted(rows, key=lambda r: r["tick"]):
        key = (row["entity_id"], row["entity_serial"])
        if (
            row["team_num"] == team
            and row["objective_type"] != "mid_boss"
            and row["health"] <= 0
            and row["tick"] <= end_tick
            and key not in destroyed
        ):
            destroyed.add(key)
            lost.append(ObjectiveLoss(to_seconds(row["tick"]), row["objective_type"]))
    return lost


def _meters(a: Row, b: Row) -> float:
    return math.dist((a["x"], a["y"], a["z"]), (b["x"], b["y"], b["z"])) / UNITS_PER_METER
