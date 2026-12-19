from edhrec_affinity.synergy_prototype import hakbal, yuna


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
    assert "Counters payoff" in amplify.roles
    assert {"Team access", "Islandwalk anthem", "Tribal anthem"} <= anthem.roles
    assert "Counter support" not in anthem.roles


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
    loop = yuna.classify_spell(card("Enchant creature\n{U}: Untap enchanted creature.", typ="Enchantment — Aura"))
    assert {"Yuna untap", "Repeatable Yuna untap"} <= ordinary.roles
    assert "Yuna untap" not in other.roles
    assert "Unbounded untap" in loop.roles and "Yuna untap" not in loop.roles
