import random
from dataclasses import replace

import pytest

from team_game_coach.agents.stadium_coach import advise, record, results, rounds
from team_game_coach.cli import main
from team_game_coach.core.memory import Memory
from team_game_coach.core.stadium import (
    NEEDS,
    PROBLEMS,
    ROLES,
    Situation,
    StadiumError,
    choose_style,
    load,
    note_on,
    plan,
)

BRIG_JUNO = Situation("Winston", ["Reinhardt", "Brigitte", "Juno"], cash=10_000)
LUCIO_MERCY = Situation("Winston", ["Reinhardt", "Lúcio", "Mercy"], cash=10_000)


@pytest.fixture
def memory():
    store = Memory(":memory:")
    yield store
    store.close()


def names(choices):
    return [c.name for c in choices]


def test_data_is_consistent():
    data = load()
    people = data["opponents"]
    options = [*data["items"], *(p for h in data["heroes"].values() for p in h["powers"])]
    for option in options:
        assert set(option["tags"]) <= set(NEEDS), option["name"]
        assert all(0 < strength < 1 for strength in option["tags"].values()), option["name"]
    assert all(set(p["threats"]) <= set(NEEDS) for p in people.values())
    assert all(set(fix) <= set(NEEDS) for fix in PROBLEMS.values())
    assert all(set(c["all"]) <= set(people) for c in data["combos"])
    assert len({i["name"] for i in data["items"]}) == len(data["items"])
    for hero, kit in data["heroes"].items():
        used = {s for p in kit["powers"] for s in p["styles"]}
        used |= {s for i in data["items"] if i.get("hero") == hero for s in i.get("styles", [])}
        assert used == set(kit["styles"])
        assert len(kit["styles"]) >= 2 and len(kit["powers"]) >= 10
    assert set(data["heroes"]) == set(people)
    assert all(p["note"] and p["note_back"] for p in people.values())


def test_every_way_to_play_comes_up():
    """Each style has to be the answer to some team, or it is dead weight."""
    people = load()["opponents"]
    by_role = {r: [n for n, p in people.items() if p["role"] == r] for r in ROLES}
    dice = random.Random(1)
    teams = [
        [
            dice.choice(by_role["tank"]),
            *dice.sample(by_role["damage"], 2),
            *dice.sample(by_role["support"], 2),
        ]
        for _ in range(150)
    ]
    for hero, kit in load()["heroes"].items():
        chosen = {choose_style(Situation(hero, team)) for team in teams}
        assert chosen == set(kit["styles"]), hero


def test_roles_shop_differently():
    team = ["Reinhardt", "Genji", "Ashe", "Ana", "Lúcio"]
    ana, ashe = plan(Situation("Ana", team)), plan(Situation("Ashe", team))
    assert "heal" in ana.needs.weight and "heal" not in ashe.needs.weight
    assert "escape" in ashe.needs.weight  # Genji can jump her
    assert "escape" not in plan(Situation("Sigma", team)).needs.weight
    for hero, person in load()["opponents"].items():
        healing = {i["name"] for i in load()["items"] if i.get("role") == "support"}
        bought = names(plan(Situation(hero, team, cash=80_000)).buy)
        assert person["role"] == "support" or not healing & set(bought)
    assert note_on("Reaper", "Ana") != note_on("Reaper", "Winston")


def test_supports_change_the_plan_even_with_the_same_tank():
    stuns, runners = plan(BRIG_JUNO), plan(LUCIO_MERCY)
    assert stuns.style != "leap" and runners.style == "leap"  # Brigitte stops dives
    assert stuns.powers[0] != runners.powers[0]
    assert "cc_guard" in stuns.top_needs and "cc_guard" not in runners.top_needs
    assert stuns.targets[0] == "Juno" and runners.targets[0] == "Mercy"


@pytest.mark.parametrize("hero", load()["heroes"])
@pytest.mark.parametrize("cash", [0, 3_500, 12_000, 80_000])
def test_plans_can_always_be_bought(hero, cash):
    result = plan(replace(BRIG_JUNO, hero=hero, cash=cash, items=["Compensator"]))
    held = [*result.keep, *result.buy]
    costs = {i["name"]: i["cost"] for i in load()["items"]}
    gadgets = {i["name"] for i in load()["items"] if i.get("gadget")}
    assert len(held) <= 6 and len(gadgets & set(names(held))) <= 1
    assert sum(costs[c.name] for c in held) + result.cash_left == cash + costs["Compensator"]
    assert result.cash_left >= 0


def test_feedback_changes_what_is_bought():
    enemies = ["Zarya", "Ana", "Moira", "Ashe", "Cassidy"]
    before = Situation("Winston", enemies, cash=10_500)
    after = replace(before, problems=["cant_finish_kills"], lost=1)
    cuts = {i["name"] for i in load()["items"] if "anti_heal" in i["tags"]}
    assert plan(after).needs.weight["anti_heal"] > plan(before).needs.weight["anti_heal"]
    assert cuts & set(names(plan(after).buy))
    blamed = replace(before, killed_by=["Ana"])
    assert plan(blamed).needs.weight["cleanse"] > plan(before).needs.weight["cleanse"]


def test_teammates_matter():
    def need(name, allies):
        return plan(replace(LUCIO_MERCY, allies=allies)).needs.weight[name]

    assert need("self_heal", ["Lúcio", "Mercy"]) > need("self_heal", ["Ana", "Moira"])
    dive = replace(BRIG_JUNO, enemies=["Winston", "Tracer", "Juno"])
    guarded = plan(replace(dive, allies=["Zenyatta"])).needs.weight["protect"]
    assert guarded > plan(dive).needs.weight["protect"]


def test_winning_keeps_more_of_the_build():
    owned = ["Compensator", "Weapon Grease", "Electrolytes"]
    base = replace(LUCIO_MERCY, items=owned, cash=2_000)
    ahead, behind = plan(replace(base, won=2)), plan(replace(base, lost=2))
    assert len(ahead.keep) >= len(behind.keep)
    assert ahead.needs.weight["keep_distance"] < behind.needs.weight["keep_distance"]


def test_powers_already_taken_hold_the_plan():
    result = plan(replace(BRIG_JUNO, powers=["Primal Slam", "Moon Landing"]))
    assert result.style == "leap"
    assert not {"Primal Slam", "Moon Landing"} & set(names(result.powers))
    four = ["Primal Slam", "Moon Landing", "Lunar Leap", "Primal Punch"]
    assert plan(replace(BRIG_JUNO, powers=four)).powers == []


@pytest.mark.parametrize(
    "change, message",
    [
        ({"hero": "D.Mon"}, "D.Mon"),
        ({"killed_by": ["Ana"]}, "not on the enemy team"),
        ({"items": ["Plot Armor"]}, "item"),
        ({"problems": ["lag"]}, "lag"),
        ({"cash": -1}, "negative"),
    ],
)
def test_bad_input_is_explained(change, message):
    with pytest.raises(StadiumError, match=message):
        plan(replace(BRIG_JUNO, **change))


def test_names_are_forgiving():
    loose = plan(Situation("winston", ["rein", "brig", "juno", "soldier", "torbjorn"]))
    assert set(loose.targets) == {"Reinhardt", "Brigitte", "Juno", "Soldier: 76", "Torbjörn"}


def test_lost_rounds_shape_later_plans(memory):
    fresh = advise(memory, BRIG_JUNO)
    assert "earlier rounds" not in fresh
    record(memory, replace(BRIG_JUNO, problems=["pushed_around"]), won=False, note="booped off")
    again = advise(memory, replace(BRIG_JUNO, enemies=["Reinhardt", "Juno", "Mercy"]))
    assert "booped off" in again and "Trouble: pushed around" in again
    assert "booped off" not in advise(memory, replace(BRIG_JUNO, enemies=["Sigma", "Juno"]))


def test_cli(tmp_path, capsys):
    db = ["--db", str(tmp_path / "h.db")]
    team = ["stadium", "Winston", "--enemy", "Rein", "Brig", "Juno"]
    assert main([*db, *team, "--problem", "stunned", "--lost", "1"]) == 0
    assert "you said: stunned" in capsys.readouterr().out
    assert main([*db, *team, "--log", "loss", "--note", "slept"]) == 0
    assert main([*db, *team]) == 0
    assert "slept" in capsys.readouterr().out
    assert main([*db, "stadium", "Ana"]) == 0
    assert "general plan" in capsys.readouterr().out
    assert main([*db, "stadium", "Ana", "--log", "win"]) == 1
    assert "Add --enemy" in capsys.readouterr().err


def log(memory, hero, enemies, wins, losses, problems=()):
    for won in [True] * wins + [False] * losses:
        record(memory, Situation(hero, enemies, problems=list(problems)), won)


def bullets(text):
    return [line[2:] for line in text.splitlines() if line.startswith("- ")]


def test_record_lists_each_hero(memory):
    log(memory, "Ana", ["Reaper"], 1, 0)
    log(memory, "Winston", ["Reaper", "Ana"], 1, 2)
    assert bullets(results(memory)) == [
        "Winston: 1 win, 2 losses, 3 rounds",
        "Ana: 1 win, 0 losses, 1 round",
    ]


def test_record_ranks_matchups_and_marks_small_samples(memory):
    log(memory, "Winston", ["Juno"], 4, 1)
    log(memory, "Winston", ["Reaper"], 1, 4)
    log(memory, "Winston", ["Brigitte"], 0, 4)
    log(memory, "Winston", ["Ana"], 1, 0)
    log(memory, "Sigma", ["Juno"], 0, 9)  # another hero's rounds stay out of it
    text = results(memory, "winst")
    assert "**6 wins, 9 losses, 15 rounds.**" in text
    assert bullets(text) == [
        "Reaper: 1 win, 4 losses, 5 rounds",
        "Juno: 4 wins, 1 loss, 5 rounds",
        "Brigitte: 0 wins, 4 losses, 4 rounds (too few to judge)",
        "Ana: 1 win, 0 losses, 1 round (too few to judge)",
    ]
    assert "haven't reported any problems" in text


def test_record_counts_problems_from_lost_rounds_only(memory):
    log(memory, "Winston", ["Reaper"], 0, 1, ["stunned"])
    log(memory, "Winston", ["Reaper"], 0, 2, ["dying_fast"])
    log(memory, "Winston", ["Reaper"], 5, 0, ["worn_down"])
    assert bullets(results(memory, "Winston"))[1:] == ["Dying fast: 2 rounds", "Stunned: 1 round"]


def section(text, heading):
    return text.split(f"## {heading}")[1].split("##")[0]


def log_build(memory, wins, losses, powers=(), items=(), enemies=("Reaper",)):
    for won in [True] * wins + [False] * losses:
        played = Situation("Winston", list(enemies), powers=list(powers), items=list(items))
        record(memory, played, won)


def test_record_rates_powers_and_items_next_to_the_overall_rate(memory):
    log_build(memory, 1, 4, ["Primal Slam"], ["Compensator"])
    log_build(memory, 4, 1, ["Moon Landing"], ["Compensator", "Electrolytes"])
    log_build(memory, 4, 0, ["Lunar Leap"])
    log_build(memory, 0, 1, items=["Weapon Grease"])
    log_build(memory, 1, 4)
    log(memory, "Sigma", ["Reaper"], 0, 9)  # another hero's rounds stay out of it
    text = results(memory, "Winston")
    powers, items = section(text, "Powers"), section(text, "Items")
    assert bullets(powers) == [
        "Moon Landing: 80% won, 50% overall. 4 wins, 1 loss, 5 rounds",
        "Primal Slam: 20% won, 50% overall. 1 win, 4 losses, 5 rounds",
        "Lunar Leap: 100% won, 50% overall. 4 wins, 0 losses, 4 rounds (too few to judge)",
    ]
    assert bullets(items) == [
        "Electrolytes: 80% won, 50% overall. 4 wins, 1 loss, 5 rounds",
        "Compensator: 50% won, 50% overall. 5 wins, 5 losses, 10 rounds",
        "Weapon Grease: 0% won, 50% overall. 0 wins, 1 loss, 1 round (too few to judge)",
    ]
    assert "6 rounds with no powers recorded" in powers
    assert "9 rounds with no items recorded" in items
    assert "not proof" in text and "already going well" in text


def test_record_only_mentions_missing_builds_when_there_are_some(memory):
    log_build(memory, 1, 0, ["Primal Slam"], ["Compensator"])
    assert "Left out" not in results(memory, "Winston")


def test_record_without_any_builds_says_so(memory):
    log_build(memory, 2, 0)
    text = results(memory, "Winston")
    assert "2 rounds with no powers recorded" in text
    assert "2 rounds with no items recorded" in text
    assert "not proof" not in text  # there is nothing to warn about


def test_record_enemy_limits_the_whole_report(memory):
    log_build(memory, 3, 2, ["Primal Slam"], ["Compensator"], ["Reaper", "Ana"])
    log_build(memory, 5, 0, ["Primal Slam"], ["Electrolytes"], ["Reaper", "Juno"])
    log_build(memory, 1, 0, enemies=["Ana"])
    lost = Situation("Winston", ["Juno"], problems=["stunned"])
    record(memory, lost, won=False)
    log(memory, "Sigma", ["Ana"], 1, 0)

    text = results(memory, "Winston", ["reaper", "ana", "Reaper"])
    assert "against Reaper and Ana on the same team: 5 of your 12 rounds on Winston." in text
    assert "**3 wins, 2 losses, 5 rounds.**" in text
    assert bullets(section(text, "Powers")) == [
        "Primal Slam: 60% won, 60% overall. 3 wins, 2 losses, 5 rounds"
    ]
    assert not any(other in text for other in ("Juno", "Electrolytes", "Stunned", "Left out"))

    one = results(memory, "Winston", ["Ana"])
    assert "Only rounds against Ana: 6 of your 12 rounds on Winston." in one
    assert "1 round with no powers recorded" in one
    everyone = results(memory, enemies=["Ana"])
    assert "Only rounds against Ana: 7 of your 13 rounds." in everyone
    assert bullets(everyone) == [
        "Winston: 4 wins, 2 losses, 6 rounds",
        "Sigma: 1 win, 0 losses, 1 round",
    ]
    assert results(memory, "Winston", ["Mercy"]) == (
        "Only rounds against Mercy: 0 of your 12 rounds on Winston."
    )
    assert "No Stadium rounds saved on Ana yet" in results(memory, "Ana", ["Mercy"])
    with pytest.raises(StadiumError, match="No single Stadium hero"):
        results(memory, "Winston", ["Nobody"])


def test_win_rates_do_not_change_the_plan(memory):
    before = advise(memory, BRIG_JUNO)
    log_build(memory, 0, 9, names(plan(BRIG_JUNO).powers), names(plan(BRIG_JUNO).buy))
    assert advise(memory, BRIG_JUNO) == before


def test_record_enemy_cli(saved, capsys):
    assert main([*saved, "record", "Winston", "--enemy", "Ana"]) == 0
    out = capsys.readouterr().out
    assert "1 of your 3 rounds on Winston" in out
    assert "Repulsion Greaves: 100% won, 100% overall. 1 win" in out
    assert main([*saved, "record", "Winston", "--enemy", "Reaper", "Ana"]) == 0
    assert "0 of your 3 rounds" in capsys.readouterr().out
    assert main([*saved, "record", "--enemy", "Nobody"]) == 1
    assert "No single Stadium hero" in capsys.readouterr().err


def test_record_cli(tmp_path, capsys):
    db = ["--db", str(tmp_path / "h.db")]
    assert main([*db, "record"]) == 0
    out = capsys.readouterr().out
    assert "No Stadium rounds saved yet" in out and "--log win" in out
    assert main([*db, "stadium", "Winston", "--enemy", "Brig", "--log", "loss"]) == 0
    assert main([*db, "record", "monke"]) == 0
    assert "Brigitte: 0 wins, 1 loss, 1 round (too few to judge)" in capsys.readouterr().out
    assert main([*db, "record", "torbjorn"]) == 0
    assert "No Stadium rounds saved on Torbjörn yet" in capsys.readouterr().out
    assert main([*db, "record", "jq"]) == 0
    assert 'tgc stadium "Junker Queen" --enemy' in capsys.readouterr().out
    assert main([*db, "record", "Nobody"]) == 1
    assert "No single Stadium hero" in capsys.readouterr().err


def test_rounds_are_listed_newest_first(memory):
    assert "No Stadium rounds saved yet" in rounds(memory)
    lost = Situation("Winston", ["Reaper", "Ana"], problems=["dying_fast", "stunned"])
    record(memory, lost, won=False, note="slept\ntwice")
    log(memory, "Sigma", ["Juno"], 1, 0)
    log(memory, "Winston", ["Brigitte"], 1, 0)
    first = "1. Winston, loss into Reaper, Ana. Problems: dying fast, stunned. Note: slept twice"
    assert rounds(memory).splitlines() == [
        "3. Winston, win into Brigitte",
        "2. Sigma, win into Juno",
        first,
    ]
    assert rounds(memory, "monke").splitlines() == ["3. Winston, win into Brigitte", first]
    assert "No Stadium rounds saved on Ana yet" in rounds(memory, "Ana")
    with pytest.raises(StadiumError, match="No single Stadium hero"):
        rounds(memory, "Nobody")


def test_rounds_say_when_some_are_left_out(memory):
    log(memory, "Winston", ["Reaper"], 21, 0)
    log(memory, "Sigma", ["Reaper"], 1, 0)
    assert "Showing the newest 20 of 22." in rounds(memory)
    assert "Showing the newest 2 of 21." in rounds(memory, "Winston", 2)
    assert "Showing" not in rounds(memory, limit=22)


@pytest.fixture
def saved(tmp_path):
    """Options for a temporary database with three rounds in it."""
    path = tmp_path / "h.db"
    memory = Memory(path)
    log(memory, "Winston", ["Reaper"], 2, 0)
    team = Situation(
        "Winston",
        ["Ana"],
        ["Juno"],
        items=["Repulsion Greaves"],
        powers=[load()["heroes"]["Winston"]["powers"][0]["name"]],
        problems=["stunned"],
    )
    record(memory, team, won=True, note="slept")
    memory.close()
    return ["--db", str(path)]


def stored(db):
    memory = Memory(db[1])
    try:
        return memory.recent_stadium_rounds()
    finally:
        memory.close()


def test_flip_changes_only_the_result(saved, capsys):
    before = stored(saved)
    assert main([*saved, "rounds", "--flip", "3"]) == 0
    assert "3. Winston, loss into Ana. Problems: stunned. Note: slept" in capsys.readouterr().out
    assert stored(saved) == {**before, 3: replace(before[3], won=False)}
    assert main([*saved, "record", "Winston"]) == 0
    assert "Ana: 0 wins, 1 loss" in capsys.readouterr().out
    assert main([*saved, "rounds", "--flip", "3"]) == 0
    assert stored(saved) == before


def test_delete_asks_first_and_numbers_stay(saved, monkeypatch, capsys):
    before = stored(saved)

    def reply(answer):
        def ask(prompt):
            assert "2. Winston, win into Reaper" in capsys.readouterr().out  # shown before asking
            return answer

        monkeypatch.setattr("builtins.input", ask)
        return main([*saved, "rounds", "--delete", "2"])

    for answer in ("", "n", "what"):
        assert reply(answer) == 0
        assert "Nothing was deleted" in capsys.readouterr().out
        assert stored(saved) == before
    assert reply(" Y ") == 0
    assert "Deleted round 2." in capsys.readouterr().out
    assert stored(saved) == {3: before[3], 1: before[1]}

    memory = Memory(saved[1])
    memory.delete_stadium_round(3)
    log(memory, "Winston", ["Reaper"], 1, 0)
    memory.close()
    assert list(stored(saved)) == [4, 1]  # the newest number isn't used again either


def test_delete_without_an_answer_keeps_the_round(saved, monkeypatch, capsys):
    def closed(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", closed)
    assert main([*saved, "rounds", "--delete", "2"]) == 1
    assert "nothing was deleted" in capsys.readouterr().err
    assert len(stored(saved)) == 3


@pytest.mark.parametrize("action", ["--delete", "--flip"])
def test_fixing_a_round_needs_a_real_number(saved, action, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda prompt: pytest.fail("asked about no round"))
    before = stored(saved)
    assert main([*saved, "rounds", action, "99"]) == 1
    assert "There is no saved round 99." in capsys.readouterr().err
    assert main([*saved, "rounds", "Winston", action, "2"]) == 1
    assert "without a hero" in capsys.readouterr().err
    for number in ("0", str(2**63)):
        with pytest.raises(SystemExit):
            main([*saved, "rounds", action, number])
    assert stored(saved) == before


def test_rounds_cli(saved, capsys):
    assert main([*saved, "rounds", "winst", "--limit", "1"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("3. Winston") and "Showing the newest 1 of 3." in out
