import json
from pathlib import Path

import pytest

from edhrec_affinity.build_styles.external_validation import cardlist_hash
from edhrec_affinity.synergy_prototype import brass, hakbal, raffine, saheeli, shilgengar, slimefoot, yuna


def card(text, *, typ="Creature — Merfolk Scout", cost="{1}{U}", keywords=()):
    return {"name": "Example", "type_line": typ, "mana_cost": cost, "oracle_text": text,
            "cmc": 2, "keywords": list(keywords), "card_faces": []}


def test_hakbal_counts_bodies_and_matching_tokens_separately():
    kin = hakbal.classify_spell(card("", typ="Kindred Sorcery — Merfolk"))
    changeling = hakbal.classify_spell(card("Changeling", typ="Creature — Shapeshifter", keywords=["Changeling"]))
    merfolk = hakbal.classify_spell(card("Whenever you cast a Merfolk spell, create a 1/1 blue Merfolk creature token.",
                                         typ="Enchantment"))
    fish = hakbal.classify_spell(card("Create a 1/1 blue Fish creature token.", typ="Sorcery"))
    assert "Merfolk creatures" not in kin.roles
    assert {"Merfolk creatures", "Early Merfolk"} <= changeling.roles
    assert {"Merfolk tokens", "Repeatable Merfolk tokens"} <= merfolk.roles
    assert "Merfolk tokens" not in fish.roles


def test_hakbal_distinguishes_explore_payoffs_from_counterless_anthems():
    payoff = hakbal.classify_spell(card("Whenever a creature you control explores, draw a card."))
    amplify = hakbal.classify_spell(card("If one or more +1/+1 counters would be put on a creature you control, "
                                        "twice that many +1/+1 counters are put on that creature instead.", typ="Enchantment"))
    anthem = hakbal.classify_spell(card("Other Merfolk you control get +1/+1 and have islandwalk."))
    assert "Explore payoff" in payoff.roles and "Extra explore" not in payoff.roles
    assert "Counter multiplier" in amplify.roles
    assert {"Team access", "Islandwalk anthem", "Tribal anthem"} <= anthem.roles
    assert "Counter support" not in anthem.roles


def test_hakbal_protection_and_explore_roles_respect_their_recipients():
    illusion = hakbal.classify_spell(card("Illusion creatures you control get +1/+1 and have hexproof."))
    diver = hakbal.classify_spell(card("Whenever a creature you control explores, this creature gets +1/+0 "
                                      "until end of turn and can't be blocked this turn."))
    shield = hakbal.classify_spell(card("When this creature enters, put a shield counter on another target creature you control."))
    recursion = hakbal.classify_spell(card("Return up to one target permanent card from your graveyard to your hand."))
    herald = hakbal.classify_spell(card("Creatures you control with +1/+1 counters on them can't be blocked."))
    one_attacker = hakbal.classify_spell(card("{U}, {T}: Target Merfolk can't be blocked this turn."))
    lore = hakbal.classify_spell(card("Search your library for a Forest card, put that card onto the battlefield, then shuffle.", typ="Sorcery"))
    assert not illusion.roles & {"Team protection", "Commander protection"}
    assert "Explore payoff" in diver.roles and "Team access" not in diver.roles
    assert "Commander protection" in shield.roles and "Team protection" not in shield.roles
    assert "Interaction" not in recursion.roles
    assert {"Counters payoff", "Team access"} <= herald.roles and "Team access" not in one_attacker.roles
    assert "Early ramp" in lore.roles


def test_yuna_needs_counters_when_the_permanent_reaches_the_graveyard():
    saga = yuna.classify_spell(card("I — Draw a card.", typ="Enchantment Creature — Saga Wolf"))
    exiling_saga = yuna.classify_spell(card("I — Exile this Saga, then return it to the battlefield transformed.",
                                           typ="Enchantment — Saga"))
    vanishing = yuna.classify_spell(card("Vanishing 2 (This creature enters with two time counters on it. "
                                        "When the last is removed, sacrifice it.)", keywords=["Vanishing"]))
    outlet = yuna.classify_spell(card("{G}, Sacrifice a creature: Draw a card.", typ="Enchantment"))
    assert {"Sacrificing Saga", "Saga creature", "Counter donor"} <= saga.roles
    assert "Sacrificing Saga" not in exiling_saga.roles
    assert "Self-sacrificing donor" not in vanishing.roles
    assert "Sacrifice outlet" in outlet.roles and "Counter donor" not in outlet.roles


def test_yuna_untap_respects_target_and_repeatable_blue_loop():
    ordinary = yuna.classify_spell(card("{T}: Untap another target permanent."))
    other = yuna.classify_spell(card("{T}: Untap target Merfolk."))
    marked_only = yuna.classify_spell(card("{1}{U}: Untap target creature with a +1/+1 counter on it."))
    loop = yuna.classify_spell(card("Enchant creature\n{U}: Untap enchanted creature.", typ="Enchantment — Aura"))
    assert {"Yuna untap", "Repeatable Yuna untap"} <= ordinary.roles
    assert "Yuna untap" not in other.roles
    assert "Yuna untap" not in marked_only.roles
    assert "Unbounded untap" in loop.roles and "Yuna untap" not in loop.roles


def test_yuna_does_not_credit_other_tribes_as_counter_enablers():
    spirit = yuna.classify_spell(card("Other Spirit creatures you control get +1/+1 and have hexproof."))
    wolf = yuna.classify_spell(card("Put a +1/+1 counter on target Wolf you control."))
    finality = yuna.classify_spell(card("If you cast a spell this way, that creature enters with a finality counter on it."))
    assert not spirit.roles & {"Commander protection", "Team protection"}
    assert "Counter placement" not in wolf.roles
    assert "Counter donor" not in finality.roles


def test_saheeli_separates_casts_from_tokens_and_legendary_copy_targets():
    draft = saheeli.classify_spell(card("When this creature enters, create a 1/1 colorless Servo artifact creature token.",
                                      typ="Creature — Human Artificer"))
    conjure = saheeli.classify_spell(card("Create a 1/1 colorless Servo artifact creature token.", typ="Sorcery"))
    legend = saheeli.classify_spell(card("When this creature enters, draw two cards.",
                                       typ="Legendary Artifact Creature — Robot"))
    land = saheeli.classify_spell(card("{T}: Add {U}.", typ="Artifact Land", cost=""))
    assert {"Energy casts", "Copy target", "Artifact tokens"} <= draft.roles
    assert "Artifact tokens" in conjure.roles and "Energy casts" not in conjure.roles
    assert "Energy casts" in legend.roles and "Copy target" not in legend.roles
    assert "Energy casts" not in land.roles


def test_saheeli_copy_credit_respects_cast_only_effects_and_energy_costs():
    raptor = saheeli.classify_spell(card("When this creature enters, you get {E}{E}. "
                                       "Then if you cast it from your hand, draw two cards."))
    cast = saheeli.classify_spell(card("When you cast this spell, draw two cards.", typ="Artifact Creature — Golem"))
    walker = saheeli.classify_spell(card("This creature enters with X +1/+1 counters on it.\nWhen this creature dies, "
                                        "create a 1/1 artifact creature token for each +1/+1 counter on this creature.",
                                        typ="Artifact Creature — Construct", cost="{X}{X}"))
    rampager = saheeli.classify_spell(card("When this creature enters, pay {E}{E}. If you can't, "
                                          "return this creature to its owner's hand and you get {E}."))
    payoff = saheeli.classify_spell(card("Whenever you get one or more {E}, this enchantment deals that much damage "
                                        "to any target.", typ="Enchantment"))
    assert {"Early energy", "Copy refund"} <= raptor.roles
    assert "Copy target" not in cast.roles
    assert "Copy target" not in walker.roles
    assert not {"Copy refund", "Energy generation"} & rampager.roles
    assert "Energy payoff" in payoff.roles and "Energy generation" not in payoff.roles


def test_saheeli_distinguishes_immediate_ramp_and_unrestricted_trigger_copying():
    bank = saheeli.classify_spell(card("{2}, {T}: Draw a card. Then if there are no counters on this artifact, "
                                      "create a Treasure token.", typ="Artifact"))
    statue = saheeli.classify_spell(card("When this artifact enters or is put into a graveyard from the battlefield, "
                                        "create a Treasure token.", typ="Artifact"))
    resonator = saheeli.classify_spell(card("{2}, {T}: Copy target triggered ability you control.", typ="Artifact"))
    apprentice = saheeli.classify_spell(card("{R}, {T}: Copy target activated or triggered ability you control from "
                                            "an artifact source.", typ="Creature — Human Artificer"))
    assert "Early ramp" not in bank.roles
    assert {"Early ramp", "Copy target"} <= statue.roles
    assert "Copy support" in resonator.roles and "Copy support" not in apprentice.roles


def test_saheeli_counts_answers_at_their_actual_activation_cost():
    wirefly = saheeli.classify_spell(card("{3}, {T}: Flip a coin. If you lose the flip, destroy all permanents named Wirefly.",
                                         typ="Artifact"))
    sharepot = saheeli.classify_spell(card("{5}, {T}, Sacrifice this artifact: Destroy target nonland permanent. "
                                          "Activate only as a sorcery.", typ="Artifact"))
    aetherize = saheeli.classify_spell(card("Return all attacking creatures to their owners' hands.",
                                           typ="Instant", cost="{3}{U}"))
    own = saheeli.classify_spell(card("Return all creatures you control to their owner's hand.", typ="Instant"))
    overload = saheeli.classify_spell(card("Destroy target artifact you don't control.\nOverload {4}{R}", typ="Sorcery"))
    assert not {"Interaction", "Sweepers"} & wirefly.roles
    assert "Interaction" not in sharepot.roles
    assert {"Interaction", "Sweepers"} <= aetherize.roles
    assert not {"Interaction", "Sweepers"} & own.roles
    assert {"Interaction", "Sweepers"} <= overload.roles


@pytest.mark.parametrize("policy", [hakbal, yuna, saheeli, raffine, shilgengar, brass, slimefoot])
def test_curated_release_is_priced_and_verified_against_the_audited_list(policy):
    generated = Path(__file__).resolve().parents[1] / "frontend/src/generated"
    report = json.loads((generated / f"synergy-deck-{policy.COHORT}.json").read_text(encoding="utf-8"))
    deck = report["deck"]
    rating = report["external_rating"]
    audit = report["false_positive_review"]
    assert [row["name"] for row in deck["commanders"]] == [policy.COMMANDER]
    assert all(deck["validation"]["checks"].values())
    assert sum(row["quantity"] for row in deck["cards"]) == audit["reviewed_cards"] == 100
    assert cardlist_hash(deck["cards"]) == deck["deck_sha256"] == rating["deck_sha256"] == audit["deck_sha256"]
    assert report["commander_bracket"]["deck_sha256"] == deck["deck_sha256"]
    assert {row["name"] for row in deck["cards"]} == audit["slot_notes"].keys()
    assert rating["status"] == "verified" and 72.5 <= rating["playability_pct"] <= 77.5
    assert not report["pricing"]["unpriced"]


def test_raffine_counts_attackers_at_their_actual_casting_cost():
    flier = raffine.classify_spell(card("Flying", keywords=["Flying"]))
    flyer_spell = raffine.classify_spell(card("Spree\n+ {3} — Create a 2/2 white Spirit creature token with flying.\n"
                                             "+ {1} — Counter target spell unless its controller pays {2}.",
                                             typ="Instant", cost="{U}"))
    defender = raffine.classify_spell(card("Flying, defender", keywords=["Flying", "Defender"]))
    assert {"Early attackers", "Evasive bodies"} <= flier.roles
    assert {"Attack bodies", "Interaction"} <= flyer_spell.roles
    assert "Early attackers" not in flyer_spell.roles
    assert not {"Early attackers", "Evasive bodies"} & defender.roles


def test_raffine_and_shilgengar_count_creature_overload_sweepers():
    damn = shilgengar.classify_spell(card("Destroy target creature. A creature destroyed this way can't be regenerated.\n"
                                          "Overload {2}{W}{W}", typ="Sorcery", cost="{B}{B}"))
    winds = raffine.classify_spell(card("Exile target creature you don't control.\nOverload {4}{W}{W}",
                                        typ="Sorcery", cost="{1}{W}"))
    assert {"Interaction", "Sweepers"} <= damn.roles
    assert {"Interaction", "Sweepers"} <= winds.roles


def test_brass_requires_a_graveyard_pirate_for_the_combat_return():
    pirate = brass.classify_spell(card("When this creature enters, create a Treasure token.",
                                      typ="Creature — Human Pirate", cost="{4}{U}"))
    changeling = brass.classify_spell(card("Changeling\nThis creature can't be blocked.",
                                           typ="Creature — Shapeshifter", cost="{B}", keywords=["Changeling"]))
    impersonator = brass.classify_spell(card("This creature is a Pirate as long as it's attacking.\n"
                                             "Whenever this creature attacks, draw a card.", cost="{4}{U}"))
    cast_only = brass.classify_spell(card("When this creature enters, if you cast it, draw two cards.",
                                         typ="Creature — Human Pirate", cost="{4}{U}"))
    flicker = brass.classify_spell(card("Exile two target artifacts, creatures, and/or lands you control, then "
                                       "return those cards to the battlefield under your control.",
                                       typ="Instant", cost="{2}{U}"))
    cycle_only = brass.classify_spell(card("Whenever you cycle a card, you may pay {1}. When you do, exile target "
                                          "artifact or creature you control, then return it to the battlefield.",
                                          typ="Enchantment", cost="{1}{U}"))
    assert {"Pirates", "Combat return target"} <= pirate.roles
    assert {"Pirates", "Early crew", "Combat return target"} <= changeling.roles
    assert "Pirates" not in impersonator.roles
    assert "Combat return target" not in cast_only.roles
    assert "Finality reset" in flicker.roles and "Finality reset" not in cycle_only.roles


def test_slimefoot_distinguishes_actual_saprolings_and_repeatable_sacrifices():
    tokens = slimefoot.classify_spell(card("Create two 1/1 green Saproling creature tokens.",
                                           typ="Sorcery", cost="{1}{G}"))
    plants = slimefoot.classify_spell(card("Create two 1/1 green Plant creature tokens.", typ="Sorcery"))
    enemy_tokens = slimefoot.classify_spell(card("Target opponent creates a 1/1 green Saproling creature token.",
                                                 typ="Sorcery"))
    mana_sink = slimefoot.classify_spell(card("{2}{G}: Create a 1/1 green Saproling creature token.", cost="{1}{G}"))
    free = slimefoot.classify_spell(card("Sacrifice another creature: Scry 1."))
    paid = slimefoot.classify_spell(card("{1}{B}, Sacrifice two Saprolings: Draw a card."))
    squirrels = slimefoot.classify_spell(card("{B}, Sacrifice X Squirrels: Target creature gets +X/-X."))
    drain = slimefoot.classify_spell(card("Whenever this creature or another creature you control dies, "
                                          "each opponent loses 1 life and you gain 1 life."))
    no_tokens = slimefoot.classify_spell(card("Whenever a nontoken creature you control dies, "
                                              "each opponent loses 1 life and you gain 1 life."))
    after_death = slimefoot.classify_spell(card("When this creature dies, create a 1/1 green Saproling creature token."))
    cleric_vial = slimefoot.classify_spell(card("As long as you control a Cleric, this artifact has \"Whenever a creature "
                                                "you control dies, each opponent loses 1 life.\"", typ="Artifact"))
    culling = slimefoot.classify_spell(card("Destroy each nonland permanent with mana value 2 or less.", typ="Sorcery"))
    charm = slimefoot.classify_spell(card("All creatures get -1/-1 until end of turn.", typ="Instant"))
    assert {"Saproling sources", "Early Saprolings"} <= tokens.roles
    assert "Saproling sources" not in plants.roles | enemy_tokens.roles
    assert "Saproling engines" in mana_sink.roles and "Early Saprolings" not in mana_sink.roles
    assert "Free outlets" in free.roles
    assert "Paid outlets" in paid.roles and "Free outlets" not in paid.roles
    assert not {"Free outlets", "Paid outlets"} & squirrels.roles
    assert {"Table drain", "Death payoff"} <= drain.roles
    assert not {"Table drain", "Death payoff"} & no_tokens.roles
    assert "Saproling sources" in after_death.roles and "Early Saprolings" not in after_death.roles
    assert not {"Table drain", "Death payoff"} & cleric_vial.roles
    assert "Sweepers" in culling.roles & charm.roles


def test_raffine_separates_own_discard_payoffs_from_opponent_disruption():
    own = raffine.classify_spell(card("Whenever you discard a card, create a 1/1 blue Bird creature token with flying."))
    opposite = raffine.classify_spell(card("Whenever an opponent discards a card, draw a card."))
    reanimate = raffine.classify_spell(card("Put target creature card from a graveyard onto the battlefield under your control.",
                                          typ="Sorcery", cost="{B}"))
    assert {"Discard payoff", "Attack bodies"} <= own.roles
    assert "Discard payoff" not in opposite.roles
    assert "Graveyard return" in reanimate.roles


def test_shilgengar_separates_large_angels_and_actual_early_casts():
    angel = shilgengar.classify_spell({**card("Flying", typ="Creature — Angel", cost="{4}{W}{W}"), "toughness": "6"})
    late = shilgengar.classify_spell(card("You can't cast this spell during your first, second, or third turns of the game.",
                                         typ="Creature — Angel", cost="{W}{W}"))
    signet = shilgengar.classify_spell(card("{1}, {T}: Add {W}{B}.", typ="Artifact"))
    fixer = shilgengar.classify_spell(card("{1}, {T}: Add one mana of any color.", typ="Artifact"))
    assert {"Angels", "Large Angels"} <= angel.roles
    assert "Angels" in late.roles and "Early Angel" not in late.roles
    assert "Early ramp" in signet.roles and "Early ramp" not in fixer.roles


def test_shilgengar_distinguishes_blood_sacrifice_and_finality():
    blood = shilgengar.classify_spell(card("Whenever you create or sacrifice a token, each opponent loses 1 life."))
    death = shilgengar.classify_spell(card("Whenever another creature you control dies, each opponent loses 1 life."))
    cast = shilgengar.classify_spell(card("When you cast this spell, return target Angel creature card "
                                         "from your graveyard to the battlefield.", typ="Creature — Angel", cost="{5}{W}{W}"))
    flicker = shilgengar.classify_spell(card("Exile target creature you control, then return it to the battlefield "
                                            "under its owner's control.", typ="Instant", cost="{W}"))
    rescue = shilgengar.classify_spell(card("Target creature gains \"When this creature dies, return it to the battlefield "
                                            "tapped under its owner's control.\"", typ="Instant", cost="{B}"))
    assert "Blood payoff" in blood.roles and "Death payoff" not in blood.roles
    assert "Death payoff" in death.roles and "Blood payoff" not in death.roles
    assert "Graveyard return" in cast.roles and "Entry payoff" not in cast.roles
    assert "Finality reset" in flicker.roles and "Finality reset" not in rescue.roles
