"""Adapter tests. Rows follow Boon's documented columns; no real replay is included."""

import pytest

from team_game_coach.adapters import AdapterError, deadlock
from team_game_coach.cli import main

PLAYERS = [
    {"steam_id": 1, "player_name": "Me", "hero_id": 13, "team_num": 2},
    {"steam_id": 2, "player_name": "Ally", "hero_id": 1, "team_num": 2},
    {"steam_id": 3, "player_name": "Foe", "hero_id": 21, "team_num": 3},
    {"steam_id": 4, "player_name": "Foe", "hero_id": 57, "team_num": 3},
]


def state(tick, sid, x, souls=0, alive=True):
    return {
        "tick": tick,
        "steam_id": sid,
        "is_alive": alive,
        "souls": souls,
        "x": x,
        "y": 0.0,
        "z": 0.0,
    }


def objective(tick, team=2, kind="walker", health=0, entity=9):
    return {
        "tick": tick,
        "objective_type": kind,
        "team_num": team,
        "health": health,
        "entity_id": entity,
        "entity_serial": 1,
    }


def build(**changes):
    values = {
        "match_id": "m",
        "player": "Me",
        "players": PLAYERS,
        "kills": [{"tick": 1000, "victim_hero_id": 13, "attacker_hero_id": 21}],
        "objectives": [],
        "states": [
            state(980, 1, 0.0, souls=2000),
            state(980, 2, 100 * 39.37),  # ally is 100 m away
            state(980, 3, 10 * 39.37),
            state(980, 4, 5 * 39.37, alive=False),
            state(1000, 1, 0.0, souls=0, alive=False),  # already dead: must not be used
        ],
        "winner": 3,
        "end_tick": 5000,
        "max_state_age": 200,
        "to_seconds": lambda tick: tick / 10,
        "heroes": {13: "Haze", 21: "Kali"},
        "notes": [],
    }
    return deadlock.build_match(**{**values, **changes})


def test_death_uses_state_from_before_the_kill():
    match = build()
    [death] = match.deaths
    assert (death.t, death.killer, death.unspent) == (100, "Kali", 2000)
    assert (death.allies_near, death.enemies_near) == (0, 1)
    assert match.won is False
    assert match.player.character == "Haze"


def test_old_state_is_unknown_rather_than_zero():
    [death] = build(max_state_age=10).deaths
    assert death.unspent is death.allies_near is death.enemies_near is None


def test_only_own_destroyed_structures_count_once():
    match = build(
        objectives=[
            objective(1100, health=50),
            objective(1200),
            objective(1300),  # same walker reported again
            objective(1400, team=3, entity=10),
            objective(1500, kind="mid_boss", entity=11),
            objective(6000, entity=12),  # after the match ended
        ]
    )
    assert [(o.t, o.kind) for o in match.objectives_lost] == [(120, "walker")]


def test_player_lookup():
    assert build(player="1").player.name == "Me"
    assert build(player="me").player.id == "1"
    with pytest.raises(AdapterError, match="Several players"):
        build(player="Foe")
    with pytest.raises(AdapterError, match="No player"):
        build(player="Nobody")


@pytest.mark.parametrize("exists", [True, False])
def test_cli_reports_bad_replays(tmp_path, capsys, exists):
    pytest.importorskip("boon")
    replay = tmp_path / "bad.dem"
    if exists:
        replay.write_bytes(b"not a replay")
    code = main(["--db", str(tmp_path / "h.db"), "coach", str(replay), "--player", "Me"])
    assert code == 1
    assert capsys.readouterr().err.startswith("Error: ")
