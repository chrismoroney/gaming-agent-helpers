import sqlite3

import pytest

from team_game_coach.adapters import patch_notes
from team_game_coach.cli import main
from team_game_coach.core.memory import Memory
from team_game_coach.core.roles import ROLES, RoleError


@pytest.fixture
def memory():
    store = Memory(":memory:")
    yield store
    store.close()


def test_every_game_has_roles(memory):
    assert set(ROLES) == set(patch_notes.GAMES)
    for game, names in ROLES.items():
        for role in names:
            memory.add_characters(game, [f"{role} main"], role.title())
        assert set(memory.roster(game).values()) == set(names)


def test_adding_again_changes_the_role_but_never_clears_it(memory):
    memory.add_characters("league", ["Jayce"])
    assert memory.roster("league") == {"Jayce": None}
    memory.add_characters("league", ["jayce"], "top")
    memory.add_characters("league", ["Jayce"])
    assert memory.roster("league") == {"Jayce": "top"}
    memory.add_characters("league", ["Jayce"], "mid")
    assert memory.roster("league") == {"Jayce": "mid"}


def test_a_role_from_another_game_saves_nothing(memory):
    with pytest.raises(RoleError, match="tank, damage, support"):
        memory.add_characters("overwatch", ["Ana"], "jungle")
    assert memory.roster("overwatch") == {}


def test_old_databases_keep_their_roster(tmp_path):
    path = tmp_path / "h.db"
    old = sqlite3.connect(path)
    old.execute(
        "CREATE TABLE roster (game TEXT NOT NULL, character TEXT NOT NULL COLLATE NOCASE,"
        " PRIMARY KEY (game, character))"
    )
    old.execute("INSERT INTO roster VALUES ('league', 'Lee Sin')")
    old.commit()
    old.close()
    for _ in range(2):  # upgrading twice must be harmless
        memory = Memory(path)
        assert memory.roster("league") == {"Lee Sin": None}
        memory.close()


def test_cli(tmp_path, capsys):
    db = ["--db", str(tmp_path / "h.db")]
    assert main([*db, "roster", "add", "valorant", "Jett", "--role", "duelist"]) == 0
    assert "Jett (duelist)" in capsys.readouterr().out
    assert main([*db, "roster", "add", "valorant", "Sova", "--role", "tank"]) == 1
    assert "initiator" in capsys.readouterr().err
