import asyncio
from typing import get_args

import pytest

pytest.importorskip("mcp")

from mcp import Client

from team_game_coach.adapters import AdapterError, patch_notes
from team_game_coach.core.memory import Goal, Memory
from team_game_coach.core.patches import Line, Patch
from team_game_coach.core.stadium import PROBLEMS
from team_game_coach.mcp_server import Problem, server

PATCH = Patch(
    "league",
    "Patch 1.2",
    "https://x",
    [
        Line((), "Hello there"),
        Line(("Champions", "Lee Sin", "Q"), "Cooldown: 10 ⇒ 8"),
        Line(("Items", "Big Sword"), "Cost: 1 ⇒ 2"),
    ],
)


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = tmp_path / "h.db"
    monkeypatch.setenv("TGC_DB", str(path))
    monkeypatch.setattr(patch_notes, "latest", lambda game, count: [PATCH] * count)
    return path


def call(name, **arguments):
    async def run():
        async with Client(server) as client:
            return await client.call_tool(name, arguments)

    return asyncio.run(run())


def text(result):
    return "\n".join(block.text for block in result.content)


def test_roster_is_shared_with_the_patch_tool(db):
    assert "only an outline" in text(call("get_patch_notes", game="league"))
    assert not call("update_roster", game="league", add=["Lee Sin", "Nunu"]).is_error
    call("update_roster", game="league", remove=["nunu"])
    assert '"Lee Sin"' in text(call("get_roster")) and "Nunu" not in text(call("get_roster"))
    assert "Champions › Q › Cooldown: 10 ⇒ 8" in text(call("get_patch_notes", game="league"))


def test_roles(db):
    added = call("update_roster", game="overwatch", add=["Ana"], role="support")
    assert added.structured_content == {"Ana": "support"}
    assert call("get_roster").structured_content["overwatch"] == {"Ana": "support"}
    wrong = call("update_roster", game="overwatch", add=["Ana"], role="jungle")
    assert wrong.is_error and "tank" in text(wrong)
    assert call("update_roster", game="overwatch", role="tank").is_error


def test_stadium(db):
    match = {"hero": "Winston", "enemies": ["Reinhardt", "Brigitte", "Juno"]}
    logged = call("log_stadium_round", **match, won=False, problems=["stunned"], note="whipped")
    assert not logged.is_error
    planned = text(call("plan_stadium_round", **match, cash=9000, killed_by=["Brigitte"]))
    assert "whipped" in planned and "earlier loss: stunned" in planned
    assert call("plan_stadium_round", **match, problems=["lag"]).is_error
    assert "healing your team" in text(call("plan_stadium_round", hero="Ana"))
    wrong = call("plan_stadium_round", hero="Hanzo", enemies=["Reinhardt"])
    assert wrong.is_error and "Winston" in text(wrong)  # lists who is in Stadium


def test_problem_choices_match_the_planner():
    assert set(get_args(Problem)) == set(PROBLEMS)


def test_section_returns_only_that_heading(db):
    items = text(call("get_patch_notes", game="league", section="items"))
    assert "Items › Big Sword › Cost: 1 ⇒ 2" in items and "Cooldown" not in items
    assert "Hello there" in text(call("get_patch_notes", game="league", section="General"))
    missing = text(call("get_patch_notes", game="league", section="Runes"))
    assert "Champions" in missing and "Items" in missing  # says what can be asked for


def test_history(db):
    assert not text(call("get_match_history")).strip("[]")
    memory = Memory(db)
    memory.save(
        game="deadlock",
        player_id="76561190000000000",
        match_id="m1",
        character="Haze",
        won=False,
        counts={"isolated_death": 2},
        report="Focus: stay close",
        goal=Goal("isolated_death", 1),
    )
    memory.close()
    short = text(call("get_match_history"))
    assert "loss" in short and "isolated_death" in short and "Focus" not in short
    assert "76561190000000000" not in short
    assert "Focus: stay close" in text(call("get_match_history", include_reports=True))


def test_history_of_one_match(db):
    memory = Memory(db)
    for match_id, player, character in [
        ("101", "7", "Haze"),
        ("102", "76561190000000000", "Lash"),
        ("102", "8", "Abrams"),
    ]:
        memory.save(
            game="deadlock",
            player_id=player,
            match_id=match_id,
            character=character,
            won=None,
            counts={},
            report=f"{character} review",
            goal=None,
        )
    memory.close()

    def reports(**arguments):
        result = call("get_match_history", **arguments)
        assert not result.is_error and "76561190000000000" not in text(result)
        return [(m["character"], m["report"]) for m in result.structured_content["result"]]

    assert reports(match_id="101") == [("Haze", "Haze review")]
    both = [("Abrams", "Abrams review"), ("Lash", "Lash review")]
    assert reports(match_id="102") == both
    assert reports(match_id="last", limit=1) == both  # the limit is only for the list
    missing = call("get_match_history", match_id="999")
    assert missing.is_error and "no saved review of match 999" in text(missing)


def test_errors_reach_the_model(db, monkeypatch):
    def down(game, count):
        raise AdapterError("site down")

    monkeypatch.setattr(patch_notes, "latest", down)
    result = call("get_patch_notes", game="league")
    assert result.is_error and "site down" in text(result)
    assert call("get_patch_notes", game="chess").is_error
    assert call("update_roster", game="league", add=[" "]).is_error


def test_jungler_suggestions(db):
    result = call("suggest_junglers")
    assert result.is_error and "style" in text(result)
    assert call("set_league_style", ganks=0, skirmishes=0, engage=0, easy=0).is_error
    assert call("set_league_style", ganks=9, skirmishes=0, engage=0, easy=0).is_error
    assert not call("set_league_style", ganks=3, skirmishes=2, engage=0, easy=0).is_error
    assert text(call("suggest_junglers")).count("\n## ") == 3


def test_stadium_quiz(db):
    asked = call("ask_stadium_quiz", hero="Ana", enemies=["Reaper"])
    question = asked.structured_content
    assert set(question) == {"question_id", "question", "options"}  # the answer isn't given away
    number = question["question_id"]
    assert not call("answer_stadium_quiz", question_id=number, choice=0).is_error
    assert call("answer_stadium_quiz", question_id=number, choice=1).is_error
    assert not call("dispute_stadium_quiz", question_id=number, reason="He's slow").is_error
    assert "He's slow" in text(call("get_stadium_quiz_results"))
    assert call("ask_stadium_quiz", hero="Hanzo").is_error
