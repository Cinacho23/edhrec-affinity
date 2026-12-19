import json
from pathlib import Path

from edhrec_affinity.build_styles.external_validation import cardlist_hash
from edhrec_affinity.synergy_prototype.lathril import COMMANDER, classify_spell


def spell(text, *, type_line="Creature — Elf Druid", mana_cost="{1}{G}", cmc=2):
    return {"name": "Example", "type_line": type_line, "oracle_text": text,
            "mana_cost": mana_cost, "cmc": cmc, "keywords": [], "card_faces": []}


def test_tribal_mana_distinguishes_early_dorks_from_board_dependent_production():
    early = classify_spell(spell("{T}: Add {B}.", mana_cost="{G}", cmc=1))
    scaling = classify_spell(spell("{T}: Add {G} for each Elf on the battlefield."))
    assert {"Elf creatures", "Early Elf mana", "Early ramp"} <= early.roles
    assert {"Elf creatures", "Elf mana"} <= scaling.roles
    assert "Early ramp" not in scaling.roles


def test_combat_and_activation_enablers_require_the_right_target():
    aura = classify_spell(spell("Enchanted creature gets +2/+0 and has trample.", type_line="Enchantment — Aura"))
    self_untap = classify_spell(spell("{2}: Untap this creature."))
    shared_untap = classify_spell(spell("Untap all creatures you control.", type_line="Instant"))
    elf_untaps = classify_spell(spell('Elves you control have "Whenever this creature becomes tapped during your '
                                      'turn, untap it and put a +1/+1 counter on it."'))
    haste = classify_spell(spell("You may activate abilities of creatures you control as though those creatures had haste.",
                                type_line="Legendary Planeswalker"))
    assert {"Combat setup", "Evasion"} <= aura.roles
    assert "Untap support" not in self_untap.roles
    assert {"Untap support", "Team untap"} <= shared_untap.roles
    assert "Repeatable untap" not in shared_untap.roles
    assert {"Untap support", "Team untap", "Repeatable untap"} <= elf_untaps.roles
    assert "Ability haste" in haste.roles and "Combat setup" not in haste.roles


def test_actual_elf_tokens_and_life_loss_are_distinct_board_payoffs():
    elf_tokens = classify_spell(spell("Whenever you cast an Elf spell, create two 1/1 green Elf Warrior creature tokens."))
    opponent_tokens = classify_spell(spell("Target opponent creates a 1/1 green Elf Warrior creature token.", type_line="Sorcery"))
    drain = classify_spell(spell("Each opponent loses X life, where X is the greatest number of creatures you control "
                                 "that have a creature type in common."))
    assert {"Elf tokens", "Multiple Elf tokens", "Repeatable Elf tokens"} <= elf_tokens.roles
    assert "Elf cards" not in elf_tokens.roles
    assert "Elf tokens" not in opponent_tokens.roles
    assert "Elf finish" in drain.roles


def test_other_tribes_do_not_supply_draw_for_lathrils_elf_board():
    beasts = classify_spell(spell("Whenever a Beast you control enters, draw a card."))
    any_beast = classify_spell(spell("Whenever a Beast enters, you may draw a card."))
    elf_draw = classify_spell(spell("Whenever an Elf you control enters, draw a card."))
    ordinary_draw = classify_spell(spell("When this creature enters, draw a card."))
    assert beasts.roles == {"Early Elves", "Elf creatures"}
    assert any_beast.roles == beasts.roles
    assert "Card advantage" in elf_draw.roles
    assert "Card advantage" in ordinary_draw.roles


def test_lathril_can_use_lure_and_checks_trample_requirements():
    counters = classify_spell(spell("Creatures you control with +1/+1 counters on them have trample."))
    power = classify_spell(spell("{T}: Target creature you control with power 4 or greater gains trample."))
    lure = classify_spell(spell("All creatures able to block this creature do so."))
    assert "Evasion" not in counters.roles and "Combat setup" not in power.roles
    assert {"Combat setup", "Evasion", "Elf creatures"} <= lure.roles


def test_published_lathril_list_matches_the_external_receipt_and_price_snapshot():
    report = json.loads((Path(__file__).resolve().parents[1] / "frontend/src/generated/synergy-deck-lathril.json").read_text())
    deck, rating, price = (report[key] for key in ("deck", "external_rating", "pricing"))
    assert [row["name"] for row in deck["commanders"]] == [COMMANDER]
    assert deck["validation"]["valid"] and all(deck["validation"]["checks"].values())
    assert sum(row["quantity"] for row in deck["cards"]) == 100
    assert rating["status"] == "verified" and 72.5 <= rating["playability_pct"] <= 77.5
    assert cardlist_hash(deck["cards"]) == deck["deck_sha256"] == rating["deck_sha256"]
    review = report["commander_bracket"]
    assert review["deck_sha256"] == deck["deck_sha256"]
    assert review["bracket"] == 3 and review["game_changers"] == ["Seedborn Muse"]
    audit = report["false_positive_review"]
    assert audit["deck_sha256"] == deck["deck_sha256"] and audit["reviewed_cards"] == 100
    names = {row["name"] for row in deck["cards"]}
    assert all(change["removed"] not in names and change["added"] in names for change in audit["changes"])
    assert price["total_cents"] == price["lands_cents"] + price["nonlands_cents"]
    assert not price["unpriced"]
