"""Build a board of inexpensive attackers for Sita Varma's exhaust ability."""

from dataclasses import replace
import math
import re

from ..build_styles.deckbuilding import _commander_colors, _is_land, _oracle
from ..build_styles.sources import card_key
from .construction import ConstructionPolicy, ConstructionSearchError, _deck_result, _pick_spells, _usable_catalog
from .mana_plan import build_mana_base
from .miles import _PROTECT as _TEAM_PROTECTION
from .miles import classify_spell as classify_wide_board_spell
from .refinement import _evaluate, _refine, land_allocation
from .yshtola import spell_modes


COMMANDER = "Sita Varma, Masked Racer"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "sita-varma-masked-racer"
COHORT = "sita"
PROFILES = ((32, 9, .07), (33, 9, .055), (34, 8, .045), (35, 8, .035), (36, 8, .025))
SUMMARY = "Deploy cheap evasive creatures, build mana, and use Sita Varma’s exhaust ability to make the whole attacking team hit harder."
MODEL_DESCRIPTION = (
    "The neural ranker learns card fit from Oracle text, types, mana cost, color identity, power, toughness, and collected lists. "
    "The optimizer scores evasive bodies, mana for the exhaust ability, effects that increase Sita’s power before it resolves, "
    "and ways to reuse or copy the ability."
)

_TEAM_EVASION = re.compile(r"\bcreatures you control (?:have|gain) (?:trample|flying|menace)\b"
                           r"|\bcreatures you control can't be blocked\b"
                           r"|\bcreatures [^.\n]{0,105} can't block creatures you control\b")
_GROWTH_TARGET = r"\b(?:target (?:legendary )?creature|enchanted creature|equipped creature|creatures you control)"
_POWER = re.compile(rf"{_GROWTH_TARGET}[^.\n]{{0,52}}\b(?:get|gets) \+(?:[1-9]\d*|x)/[+-]"
                    rf"|\bput (?:a|an|one|two|three|x|that many|[2-9]) \+1/\+1 counters? on {_GROWTH_TARGET}")
_COMMANDER_PROTECTION = re.compile(rf"{_GROWTH_TARGET}[^.\n]{{0,85}}\b(?:hexproof|indestructible|phases? out)\b"
                                   rf"|{_GROWTH_TARGET}[^.\n]{{0,50}}\.\s+it (?:gains [^.\n]{{0,70}}"
                                   r"\b(?:hexproof|indestructible)|phases out)\b")
_COUNTER_AMPLIFIER = re.compile(r"\bwould (?:be put|put)\b[^.\n]{0,128}\b(?:twice|plus one)\b")
_EXHAUST_REUSE = re.compile(r"\bactivate (?:an |one )?exhaust abilit(?:y|ies)\b[^\n]{0,100}\bas though\b"
                            r"|as though [^\n]{0,65}\bexhaust abilit(?:y|ies)\b[^\n]{0,45}activat")
_COPY_ACTIVATION = re.compile(
    r"\bcopy (?:target|that) activated(?: or triggered)? ability\b"
    r"|\bwhenever [^\n]{0,130}\b(?:you activate an ability|ability of equipped creature is activated|activate an ability)\b"
    r"[^\n]{0,180}\bcopy (?:that |the )?(?:spell or )?ability\b"
)
_INCOMPATIBLE_COPY = re.compile(r"\b(?:noncommander|(?:other than|isn't|not) (?:your |a )?commander)\b"
                                r"|\bfrom (?:an? )?(?:artifact|colorless|enchantment|land|planeswalker) source\b"
                                r"|\b(?:ability|one) that targets\b")
_RESET_EXHAUST = re.compile(r"\bexile (?:up to (?:one|two) |two )?target\b[^.\n]{0,85}\b(?:creature|permanent)s?\b"
                            r"[^\n]{0,75}\breturn (?:it|them|those cards|the exiled card)\b[^\n]{0,65}\bto the battlefield\b")
_COMBAT_DRAW = re.compile(r"\bcreatures?\b[^.\n]{0,62}\bdeals? combat damage to [^.\n]{0,45}"
                          r"\b(?:you may )?draw (?:a|one) card\b")
_LOOT = re.compile(r"\bdraw (?:a|one) card[.,]?\s+(?:then|if you do,)\s+discard a card\b")
_ONE_SHOT_TOKENS = re.compile(r"^(?:exhaust|power-up) — [^\n]*\bcreates?\b", re.M)
_EARLY_RESPONSE = re.compile(r"\bcounter target (?:[a-z-]+ )?spell\b"
                             r"|\breturn (?:up to one )?target (?:nonland permanent|creature)(?! you control)"
                             r"[^.\n]{0,50} to (?:its|their) owner's hand\b")
_TRIBAL_OR_CONDITIONAL = re.compile(r"\b(?:land|illusion|artifact|enchantment|elf|modified) creatures you control\b"
                                    r"|\b(?:other )?(?:elves|illusions) you control\b"
                                    r"|\b(?:bobbleheads|shrines|gates?) you control\b"
                                    r"|\b(?:full party|loyalty abilit(?:y|ies)|planeswalkers you control)\b"
                                    r"|\bcreatures you control with base power 0\b"
                                    r"|\bwhenever you scry\b|\byou get an emblem\b")
_BOARD_MANA = re.compile(
    r'\b(?:creatures|tokens) you control have "\{t\}: add '
    r"|\badd\b[^.\n]{0,78}\bfor each (?:creature|token) you control\b"
    r"|\badd x mana\b[^.\n]{0,115}\bgreatest power among\b[^.\n]{0,32}\bcreatures you control\b"
    r"|\bwhenever you tap a creature for mana\b[^.\n]{0,48}\badd\b"
    r"|\bspend this mana only to [^.\n]{0,85}\bactivate abilities of creatures?\b"
)
_SETUP_MANA = re.compile(r"^\{t\}[^:\n]*sacrifice[^:\n]*: add\b"
                         r"|^\{t\}: add\b[^.\n]{0,90}\b(?:for each|equal to)\b"
                         r"|^\{[^:\n]+, discard a card: (?:add |search your library\b)", re.M)
_COST_REDUCTION = re.compile(r"\bcreature spells you cast cost \{\d+\} less\b")
_PRODUCES_MANA = re.compile(r"\b(?:add|adds) (?:\{|\w+ mana)|\bonto the battlefield\b")
_NARROW_EFFECT = re.compile(r"\byou get an emblem\b|\bspend this mana only to (?:cast|activate)\b"
                             r"|(?:you|those creatures) control (?:have|gain) defender\b")

_SHARED_ROLES = frozenset({
    "Mana acceleration", "Early ramp", "Efficient ramp", "Board ramp", "Wide board", "Multiple bodies",
    "Repeatable bodies", "Board draw", "Card advantage", "Early answers", "Re-entry", "Team finisher",
})
_NOTES = {
    "Extra exhaust activation": "Lets you use Sita’s exhaust ability again on another turn.",
    "Copy exhaust": "Copies the exhaust ability with the same X, adding counters again before setting the team’s base stats.",
    "Sita power": "Can increase Sita’s power before exhaust resolves so the team starts from a higher base.",
    "Counter amplifier": "Adds more counters to Sita as her exhaust ability resolves.",
    "Evasive body": "Gives Sita’s exhaust ability an attacker that can get damage through blockers.",
    "Team evasion": "Helps the team connect after Sita raises its base power and toughness.",
    "Wide board": "Leaves bodies to receive Sita’s team-wide boost.",
    "Combat draw": "Rewards combat damage from your evasive creatures with more cards.",
    "Board mana": "Uses your creature board to help pay for a larger exhaust.",
    "Board ramp": "Develops mana for a larger X and leaves a body for the attack.",
    "Commander protection": "Helps Sita stay on the battlefield for her exhaust ability.",
    "Team protection": "Protects the attackers through applicable removal.",
    "Re-entry": "Can give Sita a new exhaust use by returning her as a new permanent.",
}
_BONUSES = {
    "Early attackers": .46, "Evasive body": 1.15, "Early ramp": .54, "Efficient ramp": .68, "Board ramp": .46,
    "Wide board": .67, "Multiple bodies": .66, "Repeatable bodies": .74, "Team evasion": 1.02,
    "Sita power": .95, "Counter amplifier": .95, "Extra exhaust activation": 1.70, "Copy exhaust": .98,
    "Combat draw": 1.00, "Card advantage": .43, "Board draw": .53, "Early answers": .65,
    "Team protection": .94, "Commander protection": .56, "Re-entry": .35, "Team finisher": .42,
    "Board mana": 1.05, "Board engine": .65,
}
_PRIORITIES = ((), ("Evasive body", "Wide board", "Team evasion"), ("Exhaust support", "Sita power", "Combat draw"))


def classify_spell(card, price_cents=0):
    baseline = classify_wide_board_spell(card, unsupported_lines=_TRIBAL_OR_CONDITIONAL)
    types, cost, value, text = next(spell_modes(card))
    roles = set(baseline.roles & _SHARED_ROLES)
    if _COST_REDUCTION.search(text) and not _PRODUCES_MANA.search(text):
        roles.difference_update(("Mana acceleration", "Early ramp", "Efficient ramp", "Board ramp"))
    if _SETUP_MANA.search(text):
        roles.difference_update(("Early ramp", "Efficient ramp", "Board ramp"))
    if _BOARD_MANA.search(text):
        roles.update(("Board mana", "Mana acceleration"))
    slow_equipment = "Equipment" in card["type_line"] and "equipped creature has defender" in text
    if _ONE_SHOT_TOKENS.search(text) and not re.search(
            r"^(?!exhaust —|power-up —)[^.\n]*\bcreates?\b[^.\n]*\bcreature tokens?\b", text, re.M):
        roles.discard("Repeatable bodies")
    creature = "Creature" in types
    can_attack = creature and "Defender" not in card.get("keywords", ()) and not re.search(r"\bcan't attack(?: or block)?\b", text)
    if can_attack and cost and value <= 3 and "{X}" not in cost:
        roles.add("Early attackers")
    evasive = bool({"Flying", "Shadow", "Trample", "Menace", "Horsemanship"} & set(card.get("keywords", ())))
    name = card["name"].casefold().replace("’", "'")
    unblocked = {"this creature can't be blocked.", f"{name} can't be blocked."}
    body_evasion = any(line.strip() in unblocked for line in text.splitlines())
    if can_attack and (evasive or body_evasion):
        roles.add("Evasive body")
    for _, mode_cost, mode_value, mode_text in spell_modes(card):
        if not mode_cost:
            continue
        lines = [line for line in mode_text.splitlines() if not _TRIBAL_OR_CONDITIONAL.search(line)]
        live = "\n".join(lines)
        if not slow_equipment and _TEAM_EVASION.search(live):
            roles.add("Team evasion")
        if (not slow_equipment and mode_value <= 4 and _POWER.search(live)
                and not re.search(r"\b(?:nontoken artifact|nonlegendary creature|it phases out)\b", live)):
            roles.add("Sita power")
        if _COUNTER_AMPLIFIER.search(live) and not re.search(r"\b(?:on this creature|opponent controls|on an artifact)\b", live):
            roles.add("Counter amplifier")
        if _EXHAUST_REUSE.search(live):
            roles.update(("Exhaust support", "Extra exhaust activation"))
        if _COPY_ACTIVATION.search(live) and not _INCOMPATIBLE_COPY.search(live):
            roles.update(("Exhaust support", "Copy exhaust"))
        if _RESET_EXHAUST.search(live) and not re.search(r"\b(?:an opponent controls|you don't control)\b", live):
            roles.add("Re-entry")
        if any(_COMBAT_DRAW.search(line) and not _LOOT.search(line) for line in lines):
            roles.update(("Combat draw", "Card advantage"))
        if mode_value <= 3 and _EARLY_RESPONSE.search(live):
            roles.add("Early answers")
        if mode_value <= 3 and _COMMANDER_PROTECTION.search(live) and not _NARROW_EFFECT.search(live):
            roles.add("Commander protection")
        if _TEAM_PROTECTION.search(live):
            roles.add("Team protection")
        if mode_value <= 3 and creature and "enters" in live and re.search(r"\b(?:you may )?draw a card\b", live):
            roles.add("Card advantage")
    if "Team protection" in roles or "Commander protection" in roles:
        roles.add("Protection")
    if value >= 4 and roles & {"Multiple bodies", "Repeatable bodies", "Board mana"}:
        roles.add("Board engine")
    efficiency = -.19 * math.log1p(price_cents / 300)
    efficiency += .14 * can_attack + .24 * ("Evasive body" in roles and value <= 2)
    efficiency += .20 * ("Sita power" in roles and "Instant" in types)
    if "Efficient ramp" in roles:
        efficiency += .21
    if "Evasive body" in roles and value >= 4 and not roles & {"Wide board", "Combat draw", "Exhaust support"}:
        efficiency -= .38
    if slow_equipment:
        efficiency -= .45
    if not cost and not creature:
        efficiency -= .30
    signals = tuple(role for role in _NOTES if role in roles)
    return replace(baseline, roles=frozenset(roles or {"Support"}), signals=signals,
                   efficiency=efficiency, expensive=value >= 6)


def _strategy_bonus(roles):
    bodies = roles["Early attackers"] + 1.5 * roles["Wide board"] + .9 * roles["Repeatable bodies"]
    growth = roles["Sita power"] + 1.35 * roles["Counter amplifier"] + roles["Exhaust support"]
    access = roles["Evasive body"] + 1.5 * roles["Team evasion"]
    return (1.45 * math.log1p(bodies * growth / 100) + 1.30 * math.log1p(access * growth / 85)
            + 1.10 * math.log1p(access * roles["Combat draw"] / 55)
            + .75 * math.log1p((roles["Early ramp"] + 1.4 * roles["Board mana"]) * growth / 55))


def _fit(spell, score, coverage, *, emphasis=1.0):
    roles = sum(weight / (1 + .12 * coverage[role]) for role, weight in _BONUSES.items() if role in spell.roles)
    return .62 * score + spell.efficiency + emphasis * roles


def land_utility(card):
    text = _oracle(card).casefold()
    return (1.1 * bool(re.search(r"\btarget creature [^.\n]{0,40}can't be blocked\b", text))
            + .65 * bool(re.search(r"\b(?:create[^.\n]+creature token|put a \+1/\+1 counter on target creature)\b", text))
            + .40 * ("channel —" in text)
            + .60 * ("regenerate target creature" in text))


def build_candidates(catalog, rank, prices, *, profiles=None):
    colors, _ = _commander_colors(COMMANDER_KEYS, catalog)
    metadata = {key: card for key, card in _usable_catalog(catalog, colors).items() if key in prices}
    if not all(key in metadata for key in (*COMMANDER_KEYS, "forest", "island")):
        raise ConstructionSearchError("Sita needs stocked legal printings of the commander and both basics")
    spells = {key: classify_spell(card, prices[key]) for key, card in metadata.items()
              if key not in COMMANDER_KEYS and not _is_land(card)}
    for land_count, ramp, curve_penalty in (PROFILES if profiles is None else profiles):
        goals = {"Early ramp": ramp, "Efficient ramp": 6, "Board mana": 2, "Board engine": 2,
                 "Early attackers": 16, "Evasive body": 8, "Wide board": 7,
                 "Sita power": 4, "Counter amplifier": 1, "Exhaust support": 2, "Team evasion": 2, "Combat draw": 3,
                 "Card advantage": 7, "Early answers": 6, "Protection": 3}
        limits = {"Mana acceleration": ramp + 4, "Team finisher": 4, "Exhaust support": 4, "Re-entry": 3}
        policy = ConstructionPolicy(goals, limits, classify_spell, _fit, _NOTES,
                                    "The search links early evasive bodies with enough mana and power to make Sita’s exhaust count.")
        candidates = {key: replace(spell, efficiency=spell.efficiency - curve_penalty * max(0, metadata[key]["cmc"] - 3))
                      for key, spell in spells.items()}
        starts, failures = [], []
        for start in range(3):
            try:
                selected = _pick_spells(candidates, rank, start, policy, spell_slots=99 - land_count, priority_roles=_PRIORITIES)
            except ConstructionSearchError as error:
                failures.append({"start": start + 1, "reason": str(error)})
            else:
                starts.append(_evaluate(selected, candidates, rank, policy, strategy_bonus=_strategy_bonus))
        if not starts:
            print(f"{land_count} lands / {ramp} early ramp: {failures}", flush=True)
            continue
        best = max(starts, key=lambda row: row[0])
        improvements = 0
        for _ in range(3):
            revised = _refine(best, candidates, rank, policy, strategy_bonus=_strategy_bonus,
                              extra_roles=("Board ramp", "Repeatable bodies", "Extra exhaust activation", "Copy exhaust"))
            if revised is best:
                break
            best = revised
            improvements += 1
        fit, selected, scores, coverage = best
        core = sum(prices[key] for key in (*COMMANDER_KEYS, *selected))
        for ratio, pressure in ((.85, .27), (1.0, .20), (1.05, .14)):
            budget = land_allocation(core, ratio, basic_floor=land_count * max(prices["forest"], prices["island"]))
            lands, early, _ = build_mana_base(metadata, prices, colors, None, budget=budget, count=land_count,
                                               price_pressure=pressure, land_utility=land_utility, colorless_utility_slots=1)
            deck = _deck_result(metadata, COMMANDER_KEYS, lands, early, candidates, selected, scores, fit, coverage,
                                policy, 3, [round(row[0], 4) for row in starts], failures, improvements, colors)
            deck["construction"]["spell_role_counts"].update({
                role: coverage[role] for role in ("Board ramp", "Repeatable bodies", "Extra exhaust activation", "Copy exhaust")
            })
            deck["construction"]["land_allocation"] = {
                "share_of_nonland_price": ratio, "estimated_cents": budget, "nonland_estimated_cents": core,
            }
            yield deck


def game_plan(deck):
    names = {card["name"] for card in deck["cards"]}
    steps = (
        ("Put evasive creatures on the board",
         "Start with both colors and a cheap attacker or mana creature. Flyers, unblockable creatures, and tokens give the exhaust ability several attackers to boost.",
         ("Slither Blade", "Invisible Stalker", "Faerie Seer", "Spectral Sailor", "Scute Swarm")),
        ("Set up the exhaust attack",
         "Sita gains X counters first. The other creatures can take her resulting power as their base power and toughness for the turn. Apply any temporary pump to Sita before the ability finishes resolving. Save mana for the exhaust payment and protection.",
         ("Hardened Scales", "Branching Evolution", "Snakeskin Veil", "Champion of Lambholt", "Gaea's Gift")),
        ("Set up the next attack",
         "Elvish Refueler can reopen the exhaust ability on your turn. A copy resolves with the same X. If a blink returns Sita as a new permanent, that card gets a fresh use of exhaust and starts with its original stats.",
         ("Elvish Refueler", "Unbound Flourishing", "Rings of Brighthearth", "Illusionist's Bracers", "Ghostly Flicker")),
    )
    highlights = []
    for title, description, examples in steps:
        present = [name for name in examples if name in names][:3]
        if present:
            description += " Look for " + ", ".join(present) + "."
        highlights.append({"title": title, "description": description})
    return highlights
