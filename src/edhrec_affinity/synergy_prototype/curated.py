"""Shared spell search and stocked mana variants for curated Synergy Decks."""

from dataclasses import replace

from ..build_styles.deckbuilding import _BASIC_COLORS, _commander_colors, _is_land
from .construction import ConstructionSearchError, _deck_result, _pick_spells, _usable_catalog
from .mana_plan import build_mana_base
from .refinement import _evaluate, _refine, land_allocation


# This only shapes the search when a price is missing. The final shopping
# receipt still needs a real quote for every card and every copy.
UNQUOTED_SPELL_ESTIMATE_CENTS = 100
LAND_VARIANTS = ((.85, .27), (1.0, .20), (1.05, .14))


def search_spell_core(spells, rank, policy, *, spell_slots, priorities, strategy_bonus, extra_roles):
    starts, failures = [], []
    for start in range(len(priorities)):
        try:
            selected = _pick_spells(spells, rank, start, policy, spell_slots=spell_slots, priority_roles=priorities)
        except ConstructionSearchError as error:
            failures.append({"start": start + 1, "reason": str(error)})
        else:
            starts.append(_evaluate(selected, spells, rank, policy, strategy_bonus=strategy_bonus))
    if not starts:
        raise ConstructionSearchError(" | ".join(row["reason"] for row in failures))
    best = max(starts, key=lambda row: row[0])
    improvements = 0
    for _ in range(3):
        revised = _refine(best, spells, rank, policy, strategy_bonus=strategy_bonus, extra_roles=extra_roles)
        if revised is best:
            break
        best = revised
        improvements += 1
    return best, [round(row[0], 4) for row in starts], failures, improvements


def priced_mana_variants(metadata, prices, commanders, colors, selected, *, land_count, tribe=None,
                         land_utility=None, utility_slots=0):
    basics = [key for key, color in _BASIC_COLORS.items() if color in colors]
    if not all(key in prices and key in metadata for key in basics):
        raise ConstructionSearchError("The price snapshot is missing legal basics")
    lands = {key: card for key, card in metadata.items() if key in prices and _is_land(card)}
    core = sum(prices.get(key, UNQUOTED_SPELL_ESTIMATE_CENTS) for key in (*commanders, *selected))
    basic_floor = land_count * max(prices[key] for key in basics)
    for ratio, pressure in LAND_VARIANTS:
        budget = land_allocation(core, ratio, basic_floor=basic_floor)
        result = build_mana_base(lands, prices, colors, tribe, budget=budget, count=land_count,
                                 price_pressure=pressure, land_utility=land_utility,
                                 colorless_utility_slots=utility_slots)
        yield (*result, {"share_of_nonland_price": ratio, "estimated_cents": budget, "nonland_estimated_cents": core})


def build_solo_candidates(catalog, rank, prices, *, commander, profiles, policy_for_ramp, priorities,
                          strategy_bonus, extra_roles, tribe=None, land_utility=None, utility_slots=0):
    colors, _ = _commander_colors(commander, catalog)
    metadata = _usable_catalog(catalog, colors)
    classify = policy_for_ramp(profiles[0][1]).classify
    spells = {key: classify(card, prices.get(key, UNQUOTED_SPELL_ESTIMATE_CENTS))
              for key, card in metadata.items() if key not in commander and not _is_land(card)}
    for land_count, ramp, curve_penalty in profiles:
        policy = policy_for_ramp(ramp)
        candidates = {key: replace(spell, efficiency=spell.efficiency - curve_penalty * max(0, metadata[key]["cmc"] - 3))
                      for key, spell in spells.items()}
        try:
            best, start_scores, failures, improvements = search_spell_core(
                candidates, rank, policy, spell_slots=99 - land_count, priorities=priorities,
                strategy_bonus=strategy_bonus, extra_roles=extra_roles)
        except ConstructionSearchError as error:
            print(f"{land_count} lands / {ramp} early ramp: {error}", flush=True)
            continue
        fit, selected, scores, coverage = best
        for lands, early, tribal, allocation in priced_mana_variants(
                metadata, prices, commander, colors, selected, land_count=land_count, tribe=tribe,
                land_utility=land_utility, utility_slots=utility_slots):
            deck = _deck_result(metadata, commander, lands, early, candidates, selected, scores, fit, coverage,
                                policy, len(priorities), start_scores, failures, improvements, colors)
            if tribe:
                deck["mana_diagnostics"][f"{tribe.casefold()}_cast_sources_adjusted"] = tribal
            deck["construction"]["spell_role_counts"].update({role: coverage[role] for role in extra_roles})
            deck["construction"]["land_allocation"] = allocation
            yield deck
