import json

import pytest

from team_game_coach.adapters import AdapterError, league_champions
from team_game_coach.agents.draft_coach import DraftError, recommend
from team_game_coach.cli import main
from team_game_coach.core.champions import MIN_GAMES, STYLES_FILE, find, load, suggest
from team_game_coach.core.memory import Memory

GANKER = {"ganks": 3, "skirmishes": 2, "engage": 0, "easy": 0}


@pytest.fixture
def memory():
    store = Memory(":memory:")
    yield store
    store.close()


def test_data_files_agree():
    junglers = {c.name for c in load()[1] if c.jungle}
    styles = json.loads(STYLES_FILE.read_text(encoding="utf-8"))
    assert len(junglers) > 30
    assert set(styles["champions"]) <= junglers
    for plan, source in styles["champions"].values():
        assert plan in {"gank", "farm"} and source in styles["sources"]


def test_an_early_ganker_is_not_sent_to_farmers():
    ranked = [p.champion.name for p in suggest(GANKER, [], {}, [], count=99)]
    top, bottom = ranked[: len(ranked) // 2], ranked[len(ranked) // 2 :]
    assert "Lee Sin" in top and "Lillia" in bottom and "Karthus" in bottom


def test_find():
    assert find("nunu").name == "Nunu & Willump"
    assert find("Vi").name == "Vi"
    assert find("KhaZix").name == "Kha'Zix"
    assert find("Nobody") is None


def test_known_champions_and_allies_are_left_out():
    names = {p.champion.name for p in suggest(GANKER, ["nunu"], {}, [find("Zac")], count=99)}
    assert not names & {"Nunu & Willump", "Zac"}


def test_draft_and_results_are_scored_separately():
    assert all(p.draft is None and p.results is None for p in suggest(GANKER, [], {}, []))
    team = [find("Jinx"), find("Yasuo")]  # no magic damage, nobody tough
    picks = {p.champion.name: p for p in suggest(GANKER, [], {"Vi": (4, 5)}, team, count=99)}
    assert "magic damage" in picks["Amumu"].fills and "a frontline" in picks["Amumu"].fills
    assert picks["Vi"].results == 80
    alone = {p.champion.name: p for p in suggest(GANKER, [], {}, [], count=99)}
    assert picks["Vi"].style == alone["Vi"].style


def test_report(memory):
    with pytest.raises(DraftError, match="tgc style"):
        recommend(memory)
    memory.set_style("league", GANKER)
    memory.add_characters("league", ["Lee Sin"])
    report = recommend(memory)
    assert report.count("\n## ") == 3
    assert "Lee Sin" in report.split("\n## ")[0]
    assert f"fewer than {MIN_GAMES} games" in report and "no team given" in report
    with pytest.raises(DraftError, match="Nobody"):
        recommend(memory, ["Nobody"])


def test_records_ignore_unknown_results(memory):
    for number, won in enumerate([True, False, None]):
        memory.save(
            game="league",
            player_id="1",
            match_id=str(number),
            character="Vi",
            won=won,
            counts={},
            report="",
            goal=None,
        )
    assert memory.records("league") == {"Vi": (1, 2)}


def test_quiz(tmp_path, capsys, monkeypatch):
    db = ["--db", str(tmp_path / "h.db")]
    assert main([*db, "pick", "league"]) == 1
    answers = iter(["3", "lots", "2", "0", "0"])
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    assert main([*db, "style", "league"]) == 0
    assert main([*db, "pick", "league"]) == 0
    assert "Style fit" in capsys.readouterr().out
    assert main([*db, "style", "league", "--ganks", "0"]) == 1


def champion_page(number, name, **spells):
    return {
        "id": number,
        "name": name,
        "tacticalInfo": {"damageType": "kMagic", "difficulty": 1},
        "playstyleInfo": dict.fromkeys(
            ["damage", "durability", "crowdControl", "mobility", "utility"], 2
        ),
        "spells": [
            {"spellKey": key, "description": text, "dynamicDescription": ""}
            for key, text in spells.items()
        ],
    }


def test_builder_reads_ability_text():
    pages = {
        "content-metadata.json": {"version": "16.24.1+x"},
        "champion-summary.json": [{"id": -1}, {"id": 1}, {"id": 2}, {"id": 66600}],
        "champions/1.json": champion_page(
            1,
            "Test",
            q="<b>Stuns</b> enemies",
            w="She roots herself",
            e="Dashes, slowing",
            r="Fears",
        ),
        "champions/2.json": champion_page(2, "Laner", q="Stuns enemies"),
    }

    def get(url):
        if url.endswith(".js"):
            return 'x={"TOP":{"2":0.1},"JUNGLE":{"1":0.02}}'
        return json.dumps(next(v for k, v in pages.items() if url.endswith("/" + k)))

    data = league_champions.build(get)
    laner, test = data["champions"]
    assert data["patch"] == "16.24"
    assert (test["early_control"], test["early_dash"], test["early_slow"]) == ("Q", "E", "E")
    assert test["ultimate_control"] and test["jungle"] == 0.02
    assert laner["jungle"] == 0 and "early_control" not in laner

    with pytest.raises(AdapterError, match="play rates"):
        league_champions.build(lambda url: "{}" if url.endswith(".js") else get(url))
