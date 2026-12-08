import json
from pathlib import Path

from edhrec_affinity.build_styles.external_validation import cardlist_hash
from edhrec_affinity.synergy_prototype.miles import COMMANDER, classify_spell


def spell(cost, text, *, type_line="Creature — Elf", cmc=2):
    return {"name": "Example", "type_line": type_line, "mana_cost": cost, "cmc": cmc,
            "oracle_text": text, "keywords": [], "card_faces": []}


def test_early_ramp_is_credited_for_leaving_a_body():
    mana_creature = spell("{G}", "{T}: Add {G}.", cmc=1)
    explore = spell("{1}{G}", "You may play an additional land this turn.\nDraw a card.", type_line="Sorcery")
    assert {"Early ramp", "Board ramp", "Early bodies"} <= classify_spell(mana_creature).roles
    assert "Early ramp" not in classify_spell(explore).roles


def test_token_engine_counts_creatures_that_you_can_make_repeatedly():
    repeatable = spell("{2}{G}", "Landfall — Whenever a land you control enters, create two 1/1 green Elf creature tokens.")
    opponent = spell("{2}{G}", "Destroy target permanent. Its controller creates a 3/3 green Beast creature token.",
                     type_line="Instant")
    conditional = spell("{3}", "{T}: Add one mana of any color.\n{4}, {T}: Create X 1/1 white Soldier creature tokens, "
                        "where X is the number of Bobbleheads you control.", type_line="Artifact")
    assert {"Multiple bodies", "Repeatable bodies", "Wide board"} <= classify_spell(repeatable).roles
    assert "Wide board" not in classify_spell(opponent).roles
    assert {"Wide board", "Board ramp"}.isdisjoint(classify_spell(conditional).roles)


def test_counter_payoffs_and_team_draw_match_the_board_they_need():
    doubled = spell("{4}{G}", "If an effect would put one or more counters on a permanent you control, "
                    "it puts twice that many of those counters on that permanent instead.", type_line="Enchantment")
    draw = spell("{2}{G}", "Draw a card for each creature you control with a +1/+1 counter on it. "
                 "Those creatures gain indestructible until end of turn.", type_line="Instant")
    adventure = spell("{G}", "Whenever you cast a creature spell that has an Adventure, draw a card.")
    assert "Counter multiplier" in classify_spell(doubled).roles
    assert {"Board draw", "Counter payoff", "Team protection"} <= classify_spell(draw).roles
    assert "Board draw" not in classify_spell(adventure).roles


def test_published_list_is_legal_and_has_an_exact_playability_receipt():
    path = Path(__file__).resolve().parents[1] / "frontend/src/generated/synergy-deck-miles.json"
    report = json.loads(path.read_text())
    deck, rating, price = (report[key] for key in ("deck", "external_rating", "pricing"))
    assert [row["name"] for row in deck["commanders"]] == [COMMANDER]
    assert deck["validation"]["valid"] and all(deck["validation"]["checks"].values())
    assert sum(row["quantity"] for row in deck["cards"]) == 100
    assert rating["status"] == "verified" and 72.5 <= rating["playability_pct"] <= 77.5
    assert cardlist_hash(deck["cards"]) == deck["deck_sha256"] == rating["deck_sha256"]
    assert price["total_cents"] == price["lands_cents"] + price["nonlands_cents"]
    assert not price["unpriced"]
