import random
from collections import Counter

import pytest

from team_game_coach.agents.matchup_tutor import DONT_KNOW, REST, answer, ask, dispute, results
from team_game_coach.cli import main
from team_game_coach.core.memory import Memory, StadiumRound
from team_game_coach.core.stadium import Situation, StadiumError, compare, load, note_on, plan
from team_game_coach.core.stadium_quiz import ABOUT_TEAM, CASH, KINDS, build, powers, random_team
from team_game_coach.core.stadium_talk import quiz_reply, quiz_request
from team_game_coach.live import Session

HEROES = list(load()["heroes"])


@pytest.fixture
def memory():
    store = Memory(":memory:")
    yield store
    store.close()


def make(kind, hero, dice):
    team, subject = random_team(hero, [], {}, dice), ""
    if kind == "matchup":
        subject = dice.choice([h for h in HEROES if h != hero])
        team = [subject]
    if kind == "effect":
        subject, team = dice.choice(powers()), []
    return build(kind, hero, team, subject, dice.choice(CASH), dice)


@pytest.mark.parametrize("hero", HEROES)
def test_questions_are_fair(hero):
    dice = random.Random(hero)
    for kind in KINDS:
        made = [q for q in (make(kind, hero, dice) for _ in range(4)) if q]
        assert made, kind
        for q in made:
            assert len(set(q.options)) == 3 and 0 <= q.correct < 3
            right, situation = q.options[q.correct], Situation(hero, q.enemies, cash=q.cash)
            wrong = [o for o in q.options if o != right]
            result = plan(situation) if kind in ABOUT_TEAM else None
            if kind == "power":
                worth = compare(situation, result)[0]
                assert right == result.powers[0].name == max(worth, key=worth.get)
                assert all(worth[w] <= 0.65 * worth[right] for w in wrong)
            elif kind == "buy":
                bought = [c.name for c in result.buy]
                assert right in bought and not set(wrong) & set(bought)
            elif kind == "target":
                assert all(result.ease[right] - result.ease[w] >= 0.2 for w in wrong)
            elif kind == "matchup":
                assert right == note_on(q.subject, hero)
            elif kind == "need":
                assert "Healing your team" != right


def test_wrong_answers_do_not_stand_out():
    for name, person in load()["opponents"].items():
        assert len(person["mistakes"]) == 2, name
        notes = [person["note"], person["note_back"], *person["mistakes"]]
        assert len(set(notes)) == 4 and not any(n.endswith(".") for n in notes), name


def test_the_right_answer_moves_around():
    dice = random.Random(3)
    places = Counter(make("matchup", "Winston", dice).correct for _ in range(150))
    assert min(places.values()) > 30


def test_a_team_is_whole_and_keeps_who_was_asked_for():
    people = load()["opponents"]
    for include in ([], ["Reaper"], ["Reaper", "Ana", "Juno"]):
        team = random_team("Winston", include, {}, random.Random(1))
        assert len(set(team)) == 5 and set(include) <= set(team) and "Winston" not in team
        assert Counter(people[n]["role"] for n in team) == {"tank": 1, "damage": 2, "support": 2}


def test_a_missed_question_comes_back_until_it_is_right(memory):
    dice = random.Random(1)
    seq, missed = ask(memory, "Winston", dice=dice)
    answer(memory, seq, (missed.correct + 1) % 3)
    for _ in range(REST):
        seq, other = ask(memory, "Winston", dice=dice)
        assert other.key != missed.key
        answer(memory, seq, other.correct)
    seq, again = ask(memory, "Winston", dice=dice)
    assert again.key == missed.key and "Still to learn" in results(memory)
    assert answer(memory, seq, again.correct)[0]
    assert "Still to learn" not in results(memory)
    for _ in range(REST + 1):
        seq, other = ask(memory, "Winston", dice=dice)
        assert other.key != missed.key
        answer(memory, seq, other.correct)


def test_disagreeing_drops_the_miss_and_keeps_the_reason(memory):
    seq, question = ask(memory, "Ana")
    with pytest.raises(StadiumError, match="Answer it first"):
        dispute(memory, seq, "no")
    answer(memory, seq, DONT_KNOW)
    dispute(memory, seq, "Lúcio outruns that")
    shown = results(memory)
    assert "0 of 0 right" in shown and "Lúcio outruns that" in shown
    assert "Still to learn" not in shown


def test_an_answer_counts_once(memory):
    seq, question = ask(memory, "Ana")
    with pytest.raises(StadiumError, match="1 to 3"):
        answer(memory, seq, 3)
    answer(memory, seq, question.correct)
    with pytest.raises(StadiumError, match="already answered"):
        answer(memory, seq, 0)
    with pytest.raises(StadiumError, match="no question"):
        answer(memory, 99, 0)


def test_it_favours_your_heroes_and_who_beats_you(memory):
    memory.add_characters("overwatch", ["winston", "Lucio", "Emre"])  # Emre isn't in Stadium
    for _ in range(12):
        lost = StadiumRound("Winston", ["Reaper"], [], [], [], False, [])
        memory.save_stadium_round(lost)
    seen = [ask(memory, dice=random.Random(n))[1] for n in range(120)]
    assert {q.hero for q in seen} == {"Winston", "Lúcio"}
    teams = [q for q in seen if q.kind in ABOUT_TEAM]
    assert sum("Reaper" in q.enemies for q in teams) > len(teams) / 2  # by chance, about a fifth
    seq, question = ask(memory)
    answer(memory, seq, question.correct)
    assert "Reaper: 12 more rounds lost" in results(memory)


def test_asking_for_enemies(memory):
    for n in range(20):
        _, question = ask(memory, "ana", ["rein", "Reaper"], random.Random(n))
        assert question.hero == "Ana"
        assert set(question.enemies) & {"Reinhardt", "Reaper"}
    with pytest.raises(StadiumError):
        ask(memory, "Hanzo")
    with pytest.raises(StadiumError, match="five"):
        ask(memory, "Ana", ["Rein", "Reaper", "Ashe", "Juno", "Brig", "Moira"])


def test_one_matchup_can_be_practised_for_a_long_time(memory):
    dice = random.Random(5)
    team = ["Reinhardt", "Reaper", "Ashe", "Brigitte", "Juno"]
    seen = []
    for _ in range(30):  # more than there are questions about it
        seq, question = ask(memory, "Winston", team, dice)
        answer(memory, seq, question.correct)
        seen.append(question.key)
    assert len(set(seen)) >= 10 and len(set(seen[:8])) == 8


@pytest.mark.parametrize(
    "said, meant",
    [
        ("quiz me", ("", [])),
        ("quiz me on winston", ("Winston", [])),
        ("quiz me on anna into rein and reaper", ("Ana", ["Reinhardt", "Reaper"])),
        ("test me against reaper", ("", ["Reaper"])),
        ("we lost to reaper", None),
    ],
)
def test_asking_for_a_quiz_out_loud(said, meant):
    assert quiz_request(said) == meant


@pytest.mark.parametrize(
    "said, meant",
    [
        ("one", 0),
        ("won", 0),
        ("number two", 1),
        ("I think it's to", 1),
        ("the third one", 2),
        ("Lightning Rod", 1),
        ("I'd say anna", None),
        ("anna", 2),
        ("I don't know", -1),
        ("next", "next"),
        ("skip", "next"),
        ("next one", "next"),
        ("stop the quiz", "stop"),
        ("I disagree because he outranges me", "disagree"),
        ("say that again", "again"),
        ("we won", None),
        ("we lost I have nine thousand", None),
        ("bought it", None),
    ],
)
def test_answering_out_loud(said, meant):
    assert quiz_reply(said, ["Smart Armor", "Lightning Rod", "Ana"]) == meant


def test_quiz_on_the_page_leaves_the_match_alone(tmp_path):
    session = Session(tmp_path / "h.db")
    before = session.say("I'm Winston against Reinhardt, Reaper, Ashe, Brig and Juno")["match"]
    state = session.say("quiz me")
    quiz = state["quiz"]
    assert quiz["correct"] is None and quiz["picked"] is None and state["asking"]
    assert "Three: " in state["reply"]
    state = session.say("two")
    assert state["quiz"]["picked"] == 1 and state["quiz"]["total"] == 1
    assert "already" in session.say("one")["reply"] or "answered" in session.say("one")["reply"]
    assert "Noted" in session.say("I disagree, Reaper is faster")["reply"]
    assert session.view()["quiz"]["total"] == 0
    assert session.say("next")["quiz"]["picked"] is None
    assert "one, two or three" in session.say("banana")["reply"]
    assert session.say("how do I play into Brig")["quiz"]  # a side question
    assert session.view()["match"] == before
    assert session.say("stop")["quiz"] is None
    assert session.say("quiz me on Ana")["quiz"]
    after = session.say("we lost I have nine thousand")  # the match carries on
    assert after["quiz"] is None and after["match"]["lost"] == 1


def test_quiz_in_the_terminal(tmp_path, monkeypatch, capsys):
    db = ["--db", str(tmp_path / "h.db")]
    typed = iter(["7", "1", "", "?", "d", "too slow", "q"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(typed))
    assert main([*db, "quiz", "Winston", "--enemy", "Reaper"]) == 0
    out = capsys.readouterr().out
    assert "Please type one of" in out and "of 1 right" in out
    assert main([*db, "quiz", "--results"]) == 0
    assert "too slow" in capsys.readouterr().out
    assert main([*db, "quiz", "Hanzo"]) == 1
