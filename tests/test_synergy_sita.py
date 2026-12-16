import json
from pathlib import Path

from edhrec_affinity.build_styles.external_validation import cardlist_hash
from edhrec_affinity.synergy_prototype.opening_benchmark import _pays
from edhrec_affinity.synergy_prototype.sita import COMMANDER, classify_spell


def spell(text, *, type_line="Creature — Human", mana_cost="{1}{G}", cmc=2, keywords=()):
    return {"name": "Example", "type_line": type_line, "oracle_text": text, "mana_cost": mana_cost,
            "cmc": cmc, "keywords": keywords, "card_faces": []}


def test_exhaust_support_ignores_copies_that_exclude_commanders():
    extra = classify_spell(spell("You may activate exhaust abilities as though they haven't been activated."))
    copy = classify_spell(spell("{2}: Copy target activated or triggered ability you control.", type_line="Artifact"))
    other = classify_spell(spell("{2}: Copy target activated ability from another source that's not a commander."))
    enchantment = classify_spell(spell("{G}, {T}: Copy target activated ability you control from an enchantment source."))
    self_exhaust = classify_spell(spell("Exhaust — {2}: Put a +1/+1 counter on this creature."))
    assert {"Extra exhaust activation", "Exhaust support"} <= extra.roles
    assert {"Copy exhaust", "Exhaust support"} <= copy.roles
    assert "Copy exhaust" not in other.roles
    assert "Copy exhaust" not in enchantment.roles
    assert "Exhaust support" not in self_exhaust.roles


def test_pump_and_blink_recognize_effects_that_can_actually_target_sita():
    pump = classify_spell(spell("Put a +1/+1 counter on target creature. It gains trample and hexproof.",
                                type_line="Instant"))
    blink = classify_spell(spell("Exile target artifact or creature, then return it to the battlefield.",
                                 type_line="Instant"))
    self_grow = classify_spell(spell("This creature gets +2/+2 until end of turn."))
    assert {"Sita power", "Commander protection"} <= pump.roles
    assert "Re-entry" in blink.roles
    assert "Sita power" not in self_grow.roles


def test_creature_only_colored_mana_cannot_pay_exhaust_pips():
    mana = [(frozenset({"G"}), True, True), (frozenset({"U"}), False, True)]
    pips = (frozenset({"G"}), frozenset({"U"}))
    assert _pays(mana, 2, pips, commander_cast=True)
    assert not _pays(mana, 2, pips)


def test_one_shot_tokens_and_discard_loops_earn_only_their_available_payoff():
    tokens = classify_spell(spell("Power-up — {5}{U}: Create two 1/1 blue Merfolk creature tokens."))
    loot = classify_spell(spell("Whenever this creature deals combat damage to a player, you may draw a card. "
                               "If you do, discard a card."))
    assert "Wide board" in tokens.roles and "Repeatable bodies" not in tokens.roles
    assert "Combat draw" not in loot.roles


def test_published_sita_list_matches_exact_receipt_and_bracket_assessment():
    report = json.loads((Path(__file__).resolve().parents[1] / "frontend/src/generated/synergy-deck-sita.json").read_text())
    deck, rating, price = (report[key] for key in ("deck", "external_rating", "pricing"))
    assert [row["name"] for row in deck["commanders"]] == [COMMANDER]
    assert deck["validation"]["valid"] and all(deck["validation"]["checks"].values())
    assert sum(row["quantity"] for row in deck["cards"]) == 100
    assert rating["status"] == "verified" and 72.5 <= rating["playability_pct"] <= 77.5
    digest = cardlist_hash(deck["cards"])
    assert digest == deck["deck_sha256"] == rating["deck_sha256"] == report["commander_bracket"]["deck_sha256"]
    assert price["total_cents"] == price["lands_cents"] + price["nonlands_cents"]
    assert not price["unpriced"]
