from dataclasses import replace

import pytest

from team_game_coach.agents.stadium_coach import advise, record
from team_game_coach.cli import main
from team_game_coach.core.memory import Memory
from team_game_coach.core.stadium import NEEDS, PROBLEMS, Situation, StadiumError, load, plan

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
        ({"hero": "Reinhardt"}, "no plan for playing"),
        ({"hero": "D.Mon"}, "D.Mon"),
        ({"enemies": []}, "at least one"),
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
    assert main([*db, "stadium", "Ana", "--enemy", "Rein"]) == 1
    assert "no plan for playing Ana" in capsys.readouterr().err
