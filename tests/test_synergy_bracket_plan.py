import json
from pathlib import Path

import pytest

from edhrec_affinity.build_styles.external_validation import CURRENT_RESTRICTION_CATEGORIES
from edhrec_affinity.synergy_prototype.bracket_plan import BracketPlan
from edhrec_affinity.synergy_prototype.opening_benchmark import Land, _fetch, _ramp


def test_bracket_search_keeps_sol_ring_and_checks_permanent_fast_mana():
    sol_ring = {"oracle_text": "{T}: Add {C}{C}.", "game_changer": False}
    muse = {"oracle_text": "Untap all permanents you control during each other player's untap step.", "game_changer": True}
    cradle = {"oracle_text": "{T}: Add {G} for each creature you control.", "game_changer": True}
    assert BracketPlan(2).allows_card("sol ring", sol_ring)
    assert not BracketPlan(2).allows_card("seedborn muse", muse)
    assert BracketPlan(3).allows_card("seedborn muse", muse)
    assert not BracketPlan(3).allows_card("gaea's cradle", cradle)
    assert not BracketPlan(2, frozenset({"vigean graftmage"})).allows_card("vigean graftmage", sol_ring)


def test_bracket_search_rejects_observed_two_card_combos_and_partial_checks():
    observations = {key: [] for key in CURRENT_RESTRICTION_CATEGORIES}
    assert BracketPlan(2).allows_observation(observations)
    assert not BracketPlan(2).allows_observation({})
    observations["two_card_combos"] = [["Vigean Graftmage", "Incubation Druid"]]
    assert not BracketPlan(3).allows_observation(observations)


def test_opening_counts_the_free_source_and_respects_basic_forest_restrictions():
    dork = {"type_line": "Creature — Merfolk", "card_faces": [], "mana_cost": "{1}{U}",
            "cmc": 2, "produced_mana": ["C", "U"]}
    ramp = _ramp(dork, "{t}: add {c}.\n{1}, {t}: add {u}.", {"Early ramp"}, {"G", "U"})
    assert ramp.taps == 1 and not ramp.colors
    island = Land(frozenset("U"), False, frozenset({"island"}), True, "untapped",
                  frozenset(), False, False, False, False, False)
    forest = Land(frozenset("G"), False, frozenset({"forest"}), True, "untapped",
                  frozenset(), False, False, False, False, False)
    assert _fetch([(island, None), (forest, None)], [], basic=True, types={"forest"}) == (1, forest)


@pytest.mark.parametrize("commander,bracket", [("lathril", 3), ("hakbal", 2), ("yuna", 2)])
def test_published_pressure_checks_belong_to_the_exact_bracket_list(commander, bracket):
    path = Path(__file__).resolve().parents[1] / f"frontend/src/generated/synergy-deck-{commander}.json"
    report = json.loads(path.read_text(encoding="utf-8"))
    deck = report["deck"]
    pace = report["synergy"]["pressure_benchmark"]
    assert report["bracket_plan"]["target"] == deck["construction"]["target_bracket"] == bracket
    assert pace["deck_sha256"] == deck["deck_sha256"]
    assert set(pace["scripted_line"]["required_cards"]) <= {row["name"] for row in deck["cards"]}
    assert BracketPlan(bracket).allows_observation(report["external_rating"]["bracket_restrictions"])
