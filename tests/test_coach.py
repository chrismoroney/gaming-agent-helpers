import ast
import json
from pathlib import Path

import pytest

from team_game_coach.agents.post_match_coach import progress, review
from team_game_coach.cli import main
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


@pytest.fixture
def saved(tmp_path):
    """A database where match "b" was reviewed for two players, and "c" is the newest."""
    path = tmp_path / "h.db"
    store = Memory(path)
    for match_id, player, character in [
        ("a", "7", "Haze"),
        ("b", "7", "Haze"),
        ("b", "8", "Abrams"),
        ("c", "7", "Lash"),
    ]:
        save(store, match_id, player, character)
    store.close()
    return path


def save(store, match_id, player, character):
    store.save(
        game="deadlock",
        player_id=player,
        match_id=match_id,
        character=character,
        won=True,
        counts={},
        report=f"# Match {match_id}\n\n{character}'s full review – done",
        goal=None,
    )


def test_history_prints_one_saved_review(saved, capsys):
    assert main(["--db", str(saved), "history", "a"]) == 0
    assert capsys.readouterr().out == "# Match a\n\nHaze's full review – done\n"
    assert main(["--db", str(saved), "history", "last"]) == 0
    assert capsys.readouterr().out == "# Match c\n\nLash's full review – done\n"


def test_history_shows_each_player_of_a_match(saved, capsys):
    assert main(["--db", str(saved), "history", "b"]) == 0
    out = capsys.readouterr().out
    assert "Review 1 of 2: Abrams" in out and "Review 2 of 2: Haze" in out
    assert "Abrams's full review" in out and "Haze's full review" in out
    store = Memory(saved)
    save(store, "c", "8", "Abrams")
    store.close()
    assert main(["--db", str(saved), "history", "last"]) == 0
    out = capsys.readouterr().out
    assert "Lash's full review" in out and "Abrams's full review" in out


def test_history_without_such_a_match(saved, tmp_path, capsys):
    assert main(["--db", str(saved), "history", "99"]) == 1
    said = capsys.readouterr()
    assert "There is no saved review of match 99." in said.err and not said.out
    empty = ["--db", str(tmp_path / "empty.db"), "history"]
    assert main([*empty, "last"]) == 1
    assert "No matches reviewed yet." in capsys.readouterr().err
    assert main(empty) == 0  # an empty list is not an error


def test_history_limit(tmp_path, capsys):
    path = tmp_path / "h.db"
    store = Memory(path)
    for number in range(25):
        save(store, f"m{number}", "7", "Haze")
    store.close()

    def listed(*options):
        assert main(["--db", str(path), "history", *options]) == 0
        return capsys.readouterr().out.splitlines()

    assert len(listed()) == 20
    assert listed("--limit", "2") == [
        "deadlock m24 Haze win: clean",
        "deadlock m23 Haze win: clean",
    ]
    assert len(listed("--limit", "50")) == 25
    with pytest.raises(SystemExit) as stopped:
        listed("--limit", "0")
    assert stopped.value.code != 0


def played(store, counts, won=None, player="7", goal=None):
    """Save one match per entry in `counts`, oldest first."""
    start = len(store.history(1000))
    for number, found in enumerate(counts, start):
        store.save(
            game="deadlock",
            player_id=player,
            match_id=f"m{number}",
            character="Haze",
            won=won[number - start] if won else None,
            counts=found,
            report="",
            goal=goal,
        )


def test_progress_compares_the_newest_five_with_the_five_before(memory):
    ignored = [{"repeat_death": 50}]  # an eleventh match is too old to count
    before = [{"repeat_death": 2, "death_before_objective": 1, "isolated_death": 3}] * 5
    now = [{"repeat_death": 1, "death_before_objective": 2, "unspent_death": 1}] * 5
    won = [True, True, False, None, False, False, True, True, True, True, None]
    played(memory, ignored + before + now, won, goal=Goal("repeat_death", 1))
    text = progress(memory, "deadlock")
    assert "Deaths soon after the previous one: 2.0 → 1.0, better\n" in text
    assert "Deaths shortly before losing an objective: 1.0 → 2.0, worse\n" in text
    assert "**Wins:** 1 of 4 (1 unknown) before, 4 of 4 (1 unknown) now" in text
    assert "**Current goal:** Deaths soon after the previous one – at most 1 per match." in text
    # These two may be missing from a replay, so a change is never stated as certain.
    assert "Deaths alone against several enemies: 3.0 → 0.0, maybe better †" in text
    assert "unspent currency: 0.0 → 1.0, maybe worse †" in text
    assert "may be missing data and not improvement" in text


@pytest.mark.parametrize(
    "before, now, expected",
    [
        (0, 0, "about the same"),
        (2, 0, "about the same"),
        (3, 0, "better"),
        (0, 3, "worse"),
        (12, 9, "better"),  # exactly a quarter
        (13, 10, "about the same"),
        (9, 12, "worse"),
        (10, 13, "about the same"),
    ],
)
def test_progress_rule_for_about_the_same(memory, before, now, expected):
    spread = [{"repeat_death": before}, *[{}] * 4, {"repeat_death": now}, *[{}] * 4]
    played(memory, spread)
    line = f"{before / 5:.1f} → {now / 5:.1f}, {expected}\n"
    assert f"Deaths soon after the previous one: {line}" in progress(memory, "deadlock")


@pytest.mark.parametrize("count, more", [(1, 9), (4, 6), (9, 1)])
def test_progress_with_too_few_matches(memory, count, more):
    played(memory, [{"repeat_death": 2}] * count, [True] * count)
    text = progress(memory, "deadlock")
    assert f"Review {more} more to compare" in text
    assert "Deaths soon after the previous one: 2.0\n" in text
    assert f"**Wins:** {count} of {count}\n" in text
    assert "**Current goal:** none set." in text
    assert "may be missing data and not improvement" in text
    assert "→" not in text and "better" not in text and "worse" not in text


def test_progress_without_known_results(memory):
    played(memory, [{}] * 10)
    text = progress(memory, "deadlock")
    assert "**Wins:** no known results before, no known results now" in text


def test_progress_keeps_players_apart(tmp_path, capsys):
    path = tmp_path / "h.db"
    store = Memory(path)
    played(store, [{"repeat_death": 1}] * 10, goal=Goal("repeat_death", 0))
    command = ["--db", str(path), "progress"]
    assert main(command) == 0  # one player needs no --player
    assert "1.0 → 1.0, about the same" in capsys.readouterr().out

    played(store, [{"repeat_death": 9}] * 2, player="8", goal=Goal("isolated_death", 4))
    store.close()
    assert main(command) == 1
    said = capsys.readouterr()
    assert "--player" in said.err and not said.out
    assert "7 (10 matches: Haze)" in said.err and "8 (2 matches: Haze)" in said.err

    assert main([*command, "--player", "7"]) == 0
    out = capsys.readouterr().out
    assert "1.0 → 1.0, about the same" in out and "at most 0 per match" in out
    assert main([*command, "--player", "8"]) == 0
    out = capsys.readouterr().out
    assert "Review 8 more" in out and ": 9.0\n" in out and "at most 4 per match" in out

    assert main([*command, "--player", "SecretName"]) == 1
    assert "Names aren't saved" in capsys.readouterr().err


def test_progress_ignores_other_games_and_needs_a_review(tmp_path, capsys):
    path = tmp_path / "h.db"
    store = Memory(path)
    store.save(
        game="other",
        player_id="7",
        match_id="x",
        character="Haze",
        won=True,
        counts={},
        report="",
        goal=None,
    )
    store.close()
    assert main(["--db", str(path), "progress"]) == 1
    assert "No Deadlock matches reviewed yet." in capsys.readouterr().err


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
