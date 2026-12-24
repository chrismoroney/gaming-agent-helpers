"""Build reference/league_champions.json from Riot's game client data, via CommunityDragon.

Run after a patch, then read the diff before committing it:
    python -m team_game_coach.adapters.league_champions
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..core.champions import DATA_FILE
from . import AdapterError
from .patch_notes import Get, download

ROOT = "https://raw.communitydragon.org/latest"
CHAMPIONS = f"{ROOT}/plugins/rcp-be-lol-game-data/global/default/v1"
PLAY_RATES = (
    f"{ROOT}/plugins/rcp-fe-lol-champion-statistics/global/default"
    "/rcp-fe-lol-champion-statistics.js"
)

# Riot rates crowd control overall, not per ability, so read it from the ability text.
CONTROL = re.compile(
    r"\b(stun(s|ned|ning)?|root(s|ed|ing)?|snar(e|es|ed|ing)|charm(s|ed|ing)?"
    r"|fear(s|ed|ing)|(will|to) fear|flee(s|ing)?|taunt(s|ed|ing)?"
    r"|knock(s|ed|ing)?( \w+){0,3} (up|back|aside|down|into the air)|airborne"
    r"|pull(s|ed|ing)?|asleep|drowsy|suppress(es|ed|ing)?|immobiliz(e|es|ed)|polymorph(s|ed)?)\b"
)
DASH = re.compile(
    r"\b(dash(es|ing)?|leap(s|ing)?|blink(s|ing)?|teleport(s|ing)?|charges (forward|to)"
    r"|lunge(s|ing)?|jump(s|ing)?|vault(s|ing)?)\b"
)
ON_SELF = re.compile(r"\b(roots|pulls|suppresses) (himself|herself|itself|themselves)\b")

# Where the text misleads the patterns above: (champion, trait) -> the right basic abilities.
CORRECTIONS = {
    ("Briar", "early_control"): "QE",  # W taunts Briar herself
    ("Ivern", "early_dash"): "",  # only his allies dash
    ("Jarvan IV", "early_dash"): "Q",  # pulls him to his standard
    ("Kayn", "early_control"): "",  # W knocks up only after he transforms
    ("Naafiri", "early_dash"): "E",  # with Q it is her packmates that leap
    ("Rek'Sai", "early_dash"): "E",  # tunnels
    ("Sejuani", "early_control"): "QE",  # W knocks back only minions and monsters
    ("Taliyah", "early_dash"): "",  # E is about enemies dashing
}


def build(get: Get = download) -> dict[str, Any]:
    version = json.loads(get(f"{ROOT}/content-metadata.json"))["version"]
    match = re.search(r"JUNGLE:?\"?:?\s*\{([^{}]*)\}", get(PLAY_RATES))
    rates = dict(re.findall(r'"?(\d+)"?:([\d.e-]+)', match[1])) if match else {}
    if not rates:
        raise AdapterError("No jungle play rates found. The file's layout may have changed.")

    summary = json.loads(get(f"{CHAMPIONS}/champion-summary.json"))
    ids = [c["id"] for c in summary if 0 < c["id"] < 3000]  # higher ids are other game modes
    with ThreadPoolExecutor(6) as pool:
        raw = pool.map(lambda i: json.loads(get(f"{CHAMPIONS}/champions/{i}.json")), ids)
        champions = [_champion(c, float(rates.get(str(c["id"]), 0))) for c in raw]
    return {
        "patch": ".".join(version.split(".")[:2]),
        "source": CHAMPIONS,
        "champions": sorted(champions, key=lambda c: c["name"]),
    }


def _champion(raw: dict[str, Any], jungle: float) -> dict[str, Any]:
    name, style = raw["name"], raw["playstyleInfo"]
    text = {
        s["spellKey"]: ON_SELF.sub(
            "", re.sub(r"<[^>]+>", " ", f"{s['description']} {s['dynamicDescription']}").lower()
        )
        for s in raw["spells"]
    }

    def basics(trait: str, pattern: re.Pattern[str]) -> str:
        found = "".join(k.upper() for k in "qwe" if pattern.search(text.get(k, "")))
        return CORRECTIONS.get((name, trait), found)

    facts = {
        "name": name,
        "jungle": round(jungle, 4),
        "damage_type": raw["tacticalInfo"]["damageType"].removeprefix("k").lower(),
        "difficulty": raw["tacticalInfo"]["difficulty"],
        "damage": style["damage"],
        "durability": style["durability"],
        "control": style["crowdControl"],
        "mobility": style["mobility"],
    }
    if jungle:  # the text patterns have only been checked for junglers
        facts |= {
            "early_control": basics("early_control", CONTROL),
            "early_dash": basics("early_dash", DASH),
            "early_slow": basics("early_slow", re.compile(r"\bslow")),
            "ultimate_control": bool(CONTROL.search(text.get("r", ""))),
        }
    return facts


def main() -> None:
    data = build()
    rows = ",\n".join("  " + json.dumps(c, ensure_ascii=False) for c in data["champions"])
    head = json.dumps({k: v for k, v in data.items() if k != "champions"}, indent=1)[:-2]
    DATA_FILE.parent.mkdir(exist_ok=True)
    DATA_FILE.write_text(f'{head},\n "champions": [\n{rows}\n]}}\n', encoding="utf-8")
    print(f"Wrote {len(data['champions'])} champions for patch {data['patch']}.")


if __name__ == "__main__":
    main()
