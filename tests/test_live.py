import json
import threading
import urllib.error
import urllib.request

import pytest

from team_game_coach.core.memory import Memory
from team_game_coach.core.stadium import PROBLEMS, load
from team_game_coach.core.stadium_talk import SOUNDS_LIKE, TROUBLE, Match, hear, words
from team_game_coach.live import Session, make_server

READY = Match("Winston", ("Reinhardt", "Reaper", "Ashe", "Brigitte", "Juno"))
INTRO = "I'm Winston against Reinhardt, Reaper, Ashe, Brig and Juno"


@pytest.fixture
def db(tmp_path):
    return tmp_path / "h.db"


def saved(db):
    memory = Memory(db)
    rounds = memory.stadium_rounds("Winston")
    memory.close()
    return rounds


@pytest.mark.parametrize(
    "said, amount",
    [
        ("nine thousand five hundred", "9500"),
        ("ninety five hundred", "9500"),
        ("9 thousand 500", "9500"),
        ("9.5k", "9500"),
        ("$9,500", "9500"),
        ("three thousand and fifty", "3050"),
        ("twelve grand", "12000"),
    ],
)
def test_money(said, amount):
    assert words(said) == [amount]
    assert hear(READY, f"I have {said}").match.cash == int(amount)


def test_word_lists_match_the_data():
    assert set(SOUNDS_LIKE) <= set(load()["opponents"])
    assert set(TROUBLE) == set(PROBLEMS)


def test_everyone_in_one_breath():
    said = (
        "I'm playing Winston against rein heart reaper ash bridget and juneau"
        " my team is tracer cassidy anna and lucio"
    )
    match = hear(Match(), said).match
    assert match.hero == "Winston" and match.enemies == READY.enemies
    assert match.allies == ("Tracer", "Cassidy", "Ana", "Lúcio")


@pytest.mark.parametrize("hero", load()["opponents"])
def test_every_hero_is_understood_as_an_enemy(hero):
    assert hear(Match("Winston"), f"they have {hero}").match.enemies == (hero,)


def test_loss_with_everything_at_once():
    before = Match("Winston", READY.enemies, killed_by=("Ashe",), problems=("worn_down",))
    heard = hear(before, "we lost reaper keeps killing me I keep getting stunned I have 9k")
    match = heard.match
    assert heard.round_won is False and (match.won, match.lost) == (0, 1)
    assert match.killed_by == ("Reaper",) and match.problems == ("stunned",)  # old ones cleared
    assert match.cash == 9000


@pytest.mark.parametrize(
    "said, score", [("we're up 2 1", (2, 1)), ("down 0 to 2", (0, 2)), ("it's one two", (1, 2))]
)
def test_score_can_be_set(said, score):
    heard = hear(READY, said)
    assert (heard.match.won, heard.match.lost) == score and heard.round_won is None


@pytest.mark.parametrize("said", ["we need to win this", "we haven't won yet", "nice shot"])
def test_chatter_is_not_a_result(said):
    assert hear(READY, said).match == READY


def test_with_means_my_team_once_theirs_is_full():
    match = hear(Match(), f"{INTRO} with Tracer Cassidy Anna and Lucio").match
    assert match.enemies == READY.enemies and len(match.allies) == 4
    assert hear(Match("Winston"), "against rein with juno").match.enemies == ("Reinhardt", "Juno")


@pytest.mark.parametrize(
    "said",
    [
        "reaper keeps killing me I keep getting stunned",
        "an a plus moment for us",
        "I bought it all and I am ready to go in there",
        "give me a second I need to think about it",
    ],
)
def test_everyday_words_are_not_heroes(said):
    match = hear(READY, said).match
    assert match.enemies == READY.enemies and match.allies == ()


def test_corrections():
    assert "Moira" in hear(READY, "they have Moira instead of Juno").match.enemies
    assert "Juno" not in hear(READY, "it's not Juno it's Kiriko").match.enemies
    assert "Kiriko" in hear(READY, "it's not Juno it's Kiriko").match.enemies
    assert hear(READY, "Genji is on our team").match.allies == ("Genji",)
    assert hear(READY, "they also have Genji").warnings  # already five


def test_buying_and_selling():
    match = Match("Winston", READY.enemies, cash=10_000)
    bought = hear(match, "I bought greaves and smart armor").match
    assert bought.items == ("Repulsion Greaves", "Smart-Armor") and bought.cash == 2_000
    sold = hear(bought, "sold smart armor").match
    assert sold.items == ("Repulsion Greaves",) and sold.cash == 6_000
    assert hear(match, "took lightning rod").match.powers == ("Lightning Rod",)


def test_a_whole_match(db):
    session = Session(db)
    assert "Who are you against" in session.say("Winston")["reply"]
    first = session.say("Reinhardt Reaper Ashe Brig and Juno")
    assert "Buy" in first["reply"] and first["plan"]["buy"]
    bought = session.say("bought it")
    assert set(bought["match"]["items"]) == {c["name"] for c in first["plan"]["buy"]}
    assert bought["plan"]["buy"] == []

    lost = session.say("we lost")
    assert "How much cash" in lost["reply"] and lost["plan"] is None and lost["asking"]
    after = session.say("eleven thousand")
    assert "Buy" in after["reply"] and after["match"]["cash"] == 11_000

    after = session.say("I kept getting stunned")  # which can change the plan
    (played,) = saved(db)
    assert not played.won and played.problems == ["stunned"]
    assert set(played.items) == set(bought["match"]["items"])  # not what was bought after

    power = after["plan"]["powers"][0]["name"]
    assert power in session.say("took the power")["match"]["powers"]
    assert session.say("new match")["match"]["hero"] == ""
    assert len(saved(db)) == 1


def test_undo_takes_back_a_saved_round(db):
    session = Session(db)
    session.say(INTRO)
    session.say("we won, I have 12k")
    assert len(saved(db)) == 1
    assert session.say("undo")["match"]["won"] == 0
    assert saved(db) == []


def test_questions_do_not_change_the_match(db):
    session = Session(db)
    before = session.say(INTRO)["match"]
    assert "whip and bash" in session.say("how do I play into Brig")["reply"]
    assert "Juno" in session.say("who should I kill")["reply"]
    assert "Buy" in session.say("what should I buy")["reply"]
    assert "didn't catch" in session.say("lovely weather")["reply"]
    assert session.view()["match"] == before


@pytest.mark.parametrize("hero", load()["heroes"])
def test_any_hero_can_be_played(db, hero):
    session = Session(db)
    first = session.say(f"I'm playing {hero}")
    assert first["match"]["hero"] == hero and first["plan"]["powers"]
    assert "Who are you against" in first["reply"]
    team = session.say("Reinhardt Reaper Ashe Brig and Juno")
    assert len(team["match"]["enemies"]) == 5 and team["plan"]["notes"]


@pytest.mark.parametrize("hero", load()["heroes"])
def test_every_item_and_power_can_be_said(hero):
    data = load()
    match = Match(hero, READY.enemies, cash=50_000)
    for power in data["heroes"][hero]["powers"]:
        assert hear(match, f"I took {power['name']}").match.powers == (power["name"],)
    for item in data["items"]:
        if item.get("hero") == hero:
            assert hear(match, f"I bought {item['name']}").match.items == (item["name"],)


def test_asking_about_anyone(db):
    session = Session(db)
    before = session.say(INTRO)["match"]
    assert "On Ana: " in session.say("what should I get on Ana")["reply"]
    assert "On Reaper: " in session.say("what should I get on Reaper")["reply"]  # even an enemy
    assert "On Genji: " in session.say("how do I play Genji")["reply"]
    assert "bounce" in session.say("what does lightning rod do")["reply"]
    assert "power for Cassidy" in session.say("what is dead man walkin")["reply"]
    assert "He" in session.say("tell me about Reaper")["reply"]  # an enemy, so how to face him
    assert session.view()["match"] == before


@pytest.mark.parametrize("hero", load()["heroes"])
@pytest.mark.parametrize(
    "said",
    [
        "I have extra cash and a second ultimate charge",
        "we got pushed and they have the high ground",
        "I got caught out of position with no healing",
    ],
)
def test_talk_is_not_shopping(hero, said):
    heard = hear(Match(hero, READY.enemies), said).match
    assert heard.items == () and heard.powers == ()


def test_server_only_answers_this_computer(db):
    server = make_server(db, 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    address = f"http://localhost:{server.server_address[1]}"

    def ask(path, body=None, **headers):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(address + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, response.read().decode()
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode()

    as_json = {"Content-Type": "application/json"}
    try:
        assert "Stadium coach" in ask("/")[1]
        assert "Winston" in ask("/say", {"text": "Winston"}, **as_json)[1]
        assert ask("/state", Host="evil.example")[0] == 403
        assert ask("/say", {"text": "x"}, Host="evil.example", **as_json)[0] == 403
        assert ask("/say", {"text": "x"}, **{"Content-Type": "text/plain"})[0] == 404
        assert ask("/say", {"text": 5}, **as_json)[0] == 400
        assert ask("/say", {"text": "x" * 20_000}, **as_json)[0] == 400
    finally:
        server.shutdown()
        server.server_close()
