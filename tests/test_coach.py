import ast
import json
from pathlib import Path

import pytest

from team_game_coach.agents.post_match_coach import review
from team_game_coach.core.analysis import analyze, rank
from team_game_coach.core.memory import Goal, Memory
from team_game_coach.core.models import Death, Match, Player, clock

ROOT = Path(__file__).parents[1]
CASES = sorted((ROOT / "evals/cases").glob("*.json"))


@pytest.fixture
def memory():
    store = Memory(":memory:")
    yield store
    store.close()


def match(match_id, deaths):
    return Match("deadlock", match_id, 1800, False, Player("7", "SecretName", "Haze"), deaths)


def solo(*times):
    return [Death(t, "Infernus", 0, 0, 3) for t in times]


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_eval_cases(path):
    case = json.loads(path.read_text(encoding="utf-8"))
    findings = rank(analyze(Match.from_dict(case["match"])), [])
    assert {f.code: f.count for f in findings} == case["expected"]
    assert (findings[0].code if findings else None) == case["expected_focus"]


def test_goal_is_kept_until_met(memory):
    review(match("a", solo(300, 700, 1100, 1500)), memory)
    assert memory.goal("deadlock", "7") == Goal("isolated_death", 2)

    assert "Not yet" in review(match("b", solo(300, 700, 1100)), memory)
    assert memory.goal("deadlock", "7") == Goal("isolated_death", 2)

    assert "Met" in review(match("c", solo(300)), memory)
    assert memory.goal("deadlock", "7") == Goal("isolated_death", 0)


def test_missing_data_does_not_meet_a_goal(memory):
    review(match("a", solo(300, 700)), memory)
    report = review(match("b", [Death(500)]), memory)
    assert "Couldn't check" in report
    assert memory.goal("deadlock", "7") == Goal("isolated_death", 1)


def test_same_match_is_only_counted_once(memory):
    first = review(match("a", solo(300, 700)), memory)
    assert review(match("a", solo(300, 700)), memory) == first
    assert len(memory.history()) == 1


def test_llm_gets_facts_without_identity(memory):
    class Fake:
        def complete(self, system, prompt):
            self.prompt = prompt
            return "Watch the 5:00 death."

    fake = Fake()
    report = review(match("a", solo(300)), memory, fake)
    assert "Watch the 5:00 death." in report
    assert "SecretName" not in fake.prompt
    assert "5:00" in fake.prompt


def test_failed_llm_call_saves_nothing(memory):
    class Broken:
        def complete(self, system, prompt):
            raise RuntimeError("offline")

    with pytest.raises(RuntimeError):
        review(match("a", solo(300)), memory, Broken())
    assert memory.history() == []


def test_clock():
    assert clock(65) == "1:05"
    assert clock(-12) == "-0:12"


def test_agents_do_not_import_each_other():
    folder = ROOT / "src/team_game_coach/agents"
    names = {p.stem for p in folder.glob("*.py")} - {"__init__"}
    for path in folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ImportFrom):
                used = {*(node.module or "").split("."), *(a.name for a in node.names)}
                assert not used & names, f"{path.name} imports another agent"
