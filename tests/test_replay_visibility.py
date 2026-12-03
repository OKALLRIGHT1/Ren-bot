"""Regressions for public information available at the start of a replay turn."""
import json

from tests.helpers.optional_plugins import require_optional_plugins

require_optional_plugins("pokemon_battle")

import numpy as np
from plugins.pokemon_battle.pokemon_ai_engine.ml.replay_parser import parse_single_replay


class ReplayDex:
    def get_species(self, name):
        return {"bs": {"spe": 100}}

    def get_move(self, name):
        return {"cat": "Physical", "prio": int(name == "Future Strike")}

    def hazard_damage_pct(self, *args, **kwargs):
        return 0.0

    def estimate_damage_pct(self, attacker, defender, move, **kwargs):
        if move == "Future Strike" or kwargs.get("attacker_ability") == "Future Power":
            return 100.0, 140.0, 1.0, False
        return 8.0, 10.0, 1.0, False


def test_future_reveals_cannot_change_earlier_samples(tmp_path):
    prefix = """|player|p1|Alice
|player|p2|Bob
|poke|p1|Pikachu, L100
|poke|p1|Eevee, L100
|poke|p2|Gengar, L100
|poke|p2|Ditto, L100
|switch|p1a: A|Pikachu, L100|100/100
|switch|p2a: B|Gengar, L100|100/100
|turn|1
|move|p1a: A|Tackle|p2a: B
|move|p2a: B|Lick|p1a: A
|turn|2
|move|p1a: A|Tackle|p2a: B
|move|p2a: B|Lick|p1a: A
|turn|3
"""
    later = """|-ability|p2a: B|Future Power
|move|p2a: B|Future Strike|p1a: A
|move|p1a: A|Tackle|p2a: B
|turn|4
|move|p2a: B|Future Strike|p1a: A
|move|p1a: A|Tackle|p2a: B
|turn|5
|switch|p2a: C|Snorlax, L100|100/100
"""
    def parse(suffix):
        replay = tmp_path / "battle.json"
        replay.write_text(json.dumps({"id": "battle", "rating": 1600,
                                      "log": prefix + suffix + "|win|Alice"}), encoding="utf-8")
        return parse_single_replay(replay, ReplayDex())

    early = parse("")
    extended = parse(later)
    assert [s["my_species"] for s in early] == ["pikachu", "gengar"]
    assert len(extended) == 5
    for expected, actual in zip(early, extended):
        for key in ("battle_id", "my_species", "opp_species", "entities", "target_idx", "win_label"):
            assert actual[key] == expected[key]
        np.testing.assert_array_equal(actual["state"], expected["state"])
        np.testing.assert_array_equal(actual["actions"], expected["actions"])
    # Turn 3 has the same public threat as turn 2. The new move and ability
    # affect decisions starting on turn 4, including the move's first valid label.
    np.testing.assert_array_equal(extended[2]["actions"], early[0]["actions"])
    assert not np.array_equal(extended[3]["actions"], early[0]["actions"])
    assert extended[4]["entities"][extended[4]["target_idx"]] == ("move", "futurestrike")
