"""Build an Elf board that can connect with Lathril and fund her drain ability."""

from dataclasses import replace
import math
import re

from ..build_styles.deckbuilding import _commander_colors, _is_land, _oracle
from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, ConstructionSearchError, _deck_result, _pick_spells, _spell, _usable_catalog
from .mana_plan import build_mana_base
from .refinement import _evaluate, _refine, land_allocation
from .yshtola import spell_modes


COMMANDER = "Lathril, Blade of the Elves"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "lathril-blade-of-the-elves"
COHORT = "lathril"
PROFILES = ((31, 11, .08), (32, 11, .07), (33, 10, .06), (34, 10, .05), (35, 9, .04), (36, 9, .04), (37, 8, .04))
SUMMARY = "Ramp with Elves, turn Lathril’s combat damage into more Elves, then use the board for mana, attacks, or her table-wide drain."
MODEL_DESCRIPTION = (
    "The neural ranker scores Oracle text, card types, mana costs, color identity, power, toughness, and collected decklists. "
    "The optimizer connects early Elf mana, ways to get Lathril through combat, Elf token production, and ways to untap or reuse the board."
)

_ELF_TOKEN = re.compile(r"\bcreat(?:e|es)\b[^.\n]{0,125}\belf(?:[ -][a-z]+){0,3} creature tokens?\b")
_MANY_TOKENS = re.compile(r"\b(?:create (?:two|three|four|five|[2-9]|x|that many)|for each (?:elf|creature))\b")
_MANA = re.compile(r"^\{t\}: (?:add |for each [^.\n]+, add )([^.\n]+)", re.M)
_ELF_MANA = re.compile(r"\btap (?:an|one|two|three) untapped (?:elf|elves) you control:\s*add\b"
                        r"|(?:for each (?:elf|creature) (?:you control|on the battlefield)|equal to [^.\n]{0,36}power)")
_LAND_RAMP = re.compile(r"\bsearch your library for [^\n]{0,125}\b(?:land|forest) cards?[^\n]{0,105}\bonto the battlefield\b")
_MANA_GATE = re.compile(r"\b(?:among legendary|activate only if|metalcraft|imprint|discard a card|"
                        r"for each|equal to|spend this mana only to cast (?!creature spells?\b|elf spells?\b))")
_NARROW_SUPPORT = re.compile(r"\byou get an emblem\b|\b(?:where x is|for each) [^.\n]{0,30}"
                             r"\b(?:bobbleheads|shrines|gates) you control\b")
_COMBAT_TARGET = r"\b(?:target (?:legendary )?creature|equipped creature|enchanted creature|(?:other )?elves you control|(?:other )?creatures you control)"
_CONNECT = re.compile(rf"{_COMBAT_TARGET}[^.\n]{{0,65}}\b(?:can't be blocked|(?:gain|have|has|gains) (?:trample|haste))\b")
_PUMP = re.compile(rf"{_COMBAT_TARGET}[^.\n]{{0,56}}\b(?:get|gets) \+(?:[1-9]\d*|x)/[+-]")
_LURE = re.compile(r"\ball creatures able to block (?:this|enchanted|equipped) creature do so\b")
_GATED_COMBAT = re.compile(r"\b(?:creatures?|elves) you control with \+1/\+1 counters?\b"
                           r"|\b(?:creatures?|elves) you control with (?:base )?power (?:[3-9]|\d{2,}) or greater\b")
_ELF_PUMP = re.compile(r"\b(?:other )?(?:elf creatures|elves)(?: you control)? (?:get|gets) \+[1-9]\d*/[+-]")
_TEAM = r"(?:elves|elf creatures|creatures|permanents) you control"
_PROTECT = re.compile(rf"\b{_TEAM}[^.\n]{{0,80}}\b(?:hexproof|indestructible|phase out)\b"
                      r"|\bregenerate each creature you control\b")
_SAVE_TARGET = re.compile(rf"{_COMBAT_TARGET}[^.\n]{{0,80}}\b(?:hexproof|indestructible|phase[ds]? out|"
                          r"can't be the target of spells or abilities your opponents control)\b")
_UNTAP = re.compile(r"\buntap (?:up to one )?(?:(?:another )?target (?:elf|creature|permanent|legendary creature)\b"
                    r"|(?:all|each) (?:untapped |tapped |other )?(?:elves|creatures|permanents) you control\b"
                    r"|equipped creature\b)"
                    r"|\btarget (?:elf|creature|legendary creature)\b[^.\n]*\.\s+untap it\b")
_UNTAP_TEAM = re.compile(r"\buntap (?:all|each) (?:other )?(?:elves|creatures|permanents) you control\b")
_ELVES_UNTAP_THEMSELVES = re.compile(r'\belves you control have "whenever this creature becomes tapped[^.\n]*\buntap it\b')
_UNTAP_ENGINE = re.compile(r"^(?:\+1|\{[^:\n]+|return [^:\n]+):[^\n]{0,125}\buntap\b|\buntap step\b", re.M)
_QUICK_ABILITIES = re.compile(r"\bactivate abilities of creatures you control as though those creatures had haste\b")
_ELF_ADVANTAGE = re.compile(r"\b(?:elf|elves)\b[^\n]{0,95}\b(?:draw|into your hand|from the top of your library)\b"
                            r"|\bcast creature spells of the chosen type from the top of your library\b"
                            r"|\bsearch your library for an elf card\b"
                            r"|\bdraws? x cards\b[^.\n]{0,100}\bcreatures [^.]{0,60}of the chosen type\b")
_EXTRA_CARDS = re.compile(r"\bdraw (?:two|three|four|five|[2-9]|x|that many) cards\b|\bdraw cards? equal to\b"
                          r"|\b(?:whenever|at the beginning)[^.\n]{0,95}\bdraw (?:a|one) card\b")
_OFF_TRIBE_ENTRY = re.compile(r"\bwhenever (?:an? |another |one or more )(?:nontoken )?"
                             r"(?!(?:elf|elves|creatures?|tokens?|permanents?)\b)[a-z-]+"
                             r" (?:creatures? )?you control enters?\b")
_INTERACTION = re.compile(r"\b(?:destroy|exile) (?:up to (?:one|two) )?target\b[^.\n]{0,55}"
                          r"\b(?:artifact|enchantment|creature|permanent|planeswalker)\b(?! you control)"
                          r"|\btarget (?:player|opponent) sacrifices? (?:a|an|one) (?:non-elf )?creature\b"
                          r"|\bdestroy all (?:artifacts|enchantments|non-elf creatures)\b"
                          r"|\bexile all creatures with (?:mana value|power)\b")
_BOARD_DRAIN = re.compile(r"\b(?:target opponent|each opponent) loses (?:life equal to|x life, where x is)"
                          r"\b[^.\n]{0,130}\b(?:elf|elves|creatures|greatest number)\b")
_TEAM_FINISH = re.compile(r"\bcreatures you control (?:gain trample and )?get \+(?:[3-9]\d*|x)/[+-]"
                           r"|\bcreatures you control get \+\d{2,}/[+-]")
_ELF_RECOVERY = re.compile(r"\breturn\b[^.\n]{0,70}\b(?:elf|elves|creature cards)\b[^.\n]{0,75}"
                           r"\bfrom your graveyard\b[^.\n]{0,55}\b(?:to your hand|to the battlefield)\b")

_NOTES = {
    "Early Elf mana": "Accelerates Lathril while adding an Elf to the board for her drain.",
    "Elf mana": "Uses the Elf board to make mana for more threats or protection.",
    "Elf tokens": "Adds Elves for tribal payoffs and Lathril’s tap cost.",
    "Combat setup": "Helps Lathril connect or increases the number of tokens she makes when she does.",
    "Repeatable untap": "Can ready Lathril or the Elf team again on later turns.",
    "Untap support": "Can untap Lathril or a key mana creature.",
    "Ability haste": "Lets eligible Elves use tap abilities as soon as they enter.",
    "Elf finish": "Converts a developed Elf board into a closing attack or direct life loss.",
    "Elf cards": "Refills your hand or keeps Elf spells available after building a board.",
    "Team protection": "Keeps the team through applicable removal and board wipes.",
    "Elf recovery": "Lets you rebuild with Elves already in the graveyard.",
    "Elf anthem": "Increases Lathril’s damage and makes the wider Elf attack more threatening.",
}
_BONUSES = {
    "Elf creatures": .70, "Early Elves": .30, "Early ramp": .54, "Early Elf mana": .60, "Elf mana": .80,
    "Elf tokens": .99, "Multiple Elf tokens": .64, "Repeatable Elf tokens": .57,
    "Combat setup": .74, "Early combat setup": .54, "Evasion": .61, "Elf anthem": .76,
    "Untap support": .89, "Repeatable untap": .86, "Team untap": .59,
    "Ability haste": .62, "Elf cards": .88, "Card advantage": .39, "Interaction": .66,
    "Team protection": .95, "Commander protection": .46, "Elf recovery": .66, "Elf finish": 1.15,
}
_PRIORITIES = ((), ("Combat setup", "Elf tokens", "Untap support"), ("Early ramp", "Elf cards", "Interaction"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, cost, value, text = next(spell_modes(card))
    subtypes = card_faces(card)[0]["type_line"].partition(" — ")[2].split()
    elf = "Creature" in types and ("Elf" in subtypes or "Changeling" in card.get("keywords", ()))
    roles = {"Elf creatures"} if elf else set()
    if elf and value <= 3:
        roles.add("Early Elves")
    mana = _MANA.search(text)
    land_ramp = _LAND_RAMP.search(text) and ("Creature" not in types or "enters" in text)
    elf_mana = elf and _ELF_MANA.search(text) and (mana or " you control: add " in text)
    if mana or land_ramp or elf_mana:
        roles.add("Mana acceleration")
    if elf_mana:
        roles.add("Elf mana")
    if re.search(r'\belves you control have "\{t\}: add \{[bg]\}', text):
        roles.update(("Elf mana", "Mana acceleration"))
    if (cost and 0 < value <= 3 and "{X}" not in cost
            and (land_ramp or mana and not (_MANA_GATE.search(mana[1]) or "level up" in text))):
        roles.add("Early ramp")
        if elf and mana and value <= 2:
            roles.add("Early Elf mana")
    for mode_types, mode_cost, mode_value, mode_text in spell_modes(card):
        mode_text = "\n".join(line for line in mode_text.splitlines() if not _NARROW_SUPPORT.search(line))
        token_lines = [line for line in mode_text.splitlines()
                       if _ELF_TOKEN.search(line)
                       and not re.search(r"\b(?:opponents?|controller|each player) (?:may )?creates?\b", line)]
        if token_lines:
            roles.add("Elf tokens")
            if any(_MANY_TOKENS.search(line) for line in token_lines):
                roles.add("Multiple Elf tokens")
            if any(re.search(r"\b(?:whenever|at the beginning)\b|^\{[^:\n]+:", line) for line in token_lines):
                roles.add("Repeatable Elf tokens")
        combat = "\n".join(line for line in mode_text.splitlines() if not _GATED_COMBAT.search(line))
        connects = _CONNECT.search(combat)
        lure = _LURE.search(combat)
        if connects or lure or _PUMP.search(combat):
            roles.add("Combat setup")
            if mode_cost and mode_value <= 3:
                roles.add("Early combat setup")
        if lure or connects and re.search(r"\b(?:trample|can't be blocked)\b", combat):
            roles.add("Evasion")
        if _ELF_PUMP.search(mode_text):
            roles.add("Elf anthem")
        team_untap = _ELVES_UNTAP_THEMSELVES.search(mode_text)
        if team_untap or _UNTAP.search(mode_text):
            roles.add("Untap support")
            if team_untap or _UNTAP_TEAM.search(mode_text):
                roles.add("Team untap")
            if team_untap or not {"Instant", "Sorcery"} & mode_types and _UNTAP_ENGINE.search(mode_text):
                roles.add("Repeatable untap")
        if _QUICK_ABILITIES.search(mode_text):
            roles.add("Ability haste")
        protection_lines = [line for line in mode_text.splitlines()
                            if not re.search(r"\b(?:un)?tapped (?:elves|creatures) you control\b", line)]
        if any(_PROTECT.search(line) for line in protection_lines):
            roles.add("Team protection")
        if _SAVE_TARGET.search(mode_text):
            roles.add("Commander protection")
        if _ELF_ADVANTAGE.search(mode_text):
            roles.add("Elf cards")
        draw_lines = [line for line in mode_text.splitlines() if not _OFF_TRIBE_ENTRY.search(line)]
        if any(_EXTRA_CARDS.search(line) or elf and re.search(r"\benters\b[^.\n]{0,75}\bdraw a card\b", line)
               for line in draw_lines):
            roles.add("Card advantage")
        if mode_value <= 4 and mode_cost and _INTERACTION.search(mode_text):
            roles.add("Interaction")
        if _ELF_RECOVERY.search(mode_text):
            roles.add("Elf recovery")
        if _BOARD_DRAIN.search(mode_text):
            roles.add("Elf finish")
        if _TEAM_FINISH.search(mode_text):
            roles.update(("Elf finish", "Team pump finish"))
    efficiency = -.18 * math.log1p(price_cents / 300)
    efficiency += .23 * elf + .22 * ("Early Elf mana" in roles and value == 1)
    efficiency += .17 * ("Combat setup" in roles and value <= 2)
    if "Elf creatures" not in roles and not roles & {"Elf tokens", "Team untap", "Team protection", "Elf finish"}:
        efficiency -= .18
    if "{X}" in cost and not roles & {"Multiple Elf tokens", "Elf finish"}:
        efficiency -= .35
    signals = tuple(role for role in _NOTES if role in roles)
    return replace(baseline, roles=frozenset(roles or {"Support"}), signals=signals,
                   efficiency=efficiency, expensive=value >= 6)


def _strategy_bonus(roles):
    board = roles["Elf creatures"] + 1.6 * roles["Elf tokens"]
    connect = roles["Combat setup"] + .5 * roles["Evasion"]
    activate = roles["Untap support"] + .7 * roles["Repeatable untap"] + .55 * roles["Ability haste"]
    payoff = roles["Elf mana"] + roles["Elf finish"] + .5 * roles["Elf cards"]
    return (1.3 * math.log1p(board * connect / 135) + 1.4 * math.log1p(board * activate / 115)
            + 1.25 * math.log1p(board * payoff / 150) + .7 * math.log1p(board * roles["Team protection"] / 100))


def _fit(spell, score, coverage, *, emphasis=1.0):
    roles = sum(weight / (1 + .12 * coverage[role]) for role, weight in _BONUSES.items() if role in spell.roles)
    return .61 * score + spell.efficiency + emphasis * roles


def land_utility(card):
    text = _oracle(card).casefold()
    return (3.75 * bool(re.search(r"\buntap target (?:elf|creature)\b", text))
            + 1.15 * ("target legendary creature gains fear" in text)
            + .65 * ("reveal an elf card from your hand" in text)
            + .70 * bool(_ELF_TOKEN.search(text)) + .35 * ("channel —" in text))


def build_candidates(catalog, rank, prices, *, profiles=None):
    colors, _ = _commander_colors(COMMANDER_KEYS, catalog)
    metadata = {key: card for key, card in _usable_catalog(catalog, colors).items() if key in prices}
    if not all(key in metadata for key in (*COMMANDER_KEYS, "forest", "swamp")):
        raise ConstructionSearchError("Lathril needs stocked legal printings of the commander and both basics")
    spells = {key: classify_spell(card, prices[key]) for key, card in metadata.items()
              if key not in COMMANDER_KEYS and not _is_land(card)}
    for land_count, ramp, curve_penalty in (PROFILES if profiles is None else profiles):
        goals = {"Early ramp": ramp, "Early Elf mana": 5, "Elf creatures": 33, "Elf tokens": 6,
                 "Early combat setup": 5, "Evasion": 2, "Untap support": 5, "Repeatable untap": 3, "Elf cards": 4, "Card advantage": 6,
                 "Interaction": 6, "Team protection": 2, "Elf finish": 2}
        limits = {"Mana acceleration": ramp + 5, "Team untap": 4, "Team pump finish": 4}
        policy = ConstructionPolicy(goals, limits, classify_spell, _fit, _NOTES,
                                    "The search pairs Elf density with combat access, token production, untaps, and payoffs.")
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
                              extra_roles=("Early Elves", "Repeatable Elf tokens", "Elf mana", "Team untap", "Elf recovery"))
            if revised is best:
                break
            best = revised
            improvements += 1
        fit, selected, scores, coverage = best
        core = sum(prices[key] for key in (*COMMANDER_KEYS, *selected))
        for ratio, pressure in ((.85, .27), (1.0, .20), (1.05, .14)):
            budget = land_allocation(core, ratio, basic_floor=land_count * max(prices["forest"], prices["swamp"]))
            lands, early, tribal = build_mana_base(metadata, prices, colors, "Elf", budget=budget, count=land_count,
                                                   price_pressure=pressure, land_utility=land_utility, colorless_utility_slots=2)
            deck = _deck_result(metadata, COMMANDER_KEYS, lands, early, candidates, selected, scores, fit, coverage,
                                policy, 3, [round(row[0], 4) for row in starts], failures, improvements, colors)
            deck["mana_diagnostics"]["elf_cast_sources_adjusted"] = tribal
            deck["construction"]["spell_role_counts"].update({
                role: coverage[role] for role in ("Early Elves", "Elf mana", "Combat setup", "Repeatable Elf tokens",
                                                  "Elf recovery", "Ability haste")
            })
            deck["construction"]["land_allocation"] = {
                "share_of_nonland_price": ratio, "estimated_cents": budget, "nonland_estimated_cents": core,
            }
            yield deck


def game_plan(deck):
    names = {card["name"] for card in deck["cards"]}
    steps = (
        ("Start with an Elf that makes mana",
         "Keep a hand with early green, a route to black, and a cheap mana Elf. Use the extra mana to land Lathril early or build the board first when opponents have removal open.",
         ("Llanowar Elves", "Elvish Mystic", "Elves of Deep Shadow", "Priest of Titania", "Elvish Archdruid")),
        ("Make the first hit count",
         "Menace forces at least two blockers. Find an opening, then increase Lathril’s power or give her trample so more damage reaches a player. Each point of combat damage she deals makes an Elf Warrior.",
         ("Timberwatch Elf", "Alpha Status", "Rancor", "Canopy Cover", "Shizo, Death's Storehouse", "Garruk's Uprising", "Ezuri, Renegade Leader")),
        ("Turn the Elf board into a finish",
         "Lathril and ten other untapped Elves pay for one activation. Fresh tokens can pay the other-Elf part of the cost. Save an untap if you want to drain after Lathril attacks. A whole-team untap can ready the other ten Elves again. Use an Elf payoff to finish through a stalled board.",
         ("Dionus, Elvish Archdruid", "Wirewood Lodge", "Vitalize", "Wirewood Symbiote", "Seedborn Muse", "Shaman of the Pack")),
    )
    return [{"title": title, "description": description + (
        " Look for " + ", ".join(examples) + "." if (examples := [card for card in cards if card in names][:3]) else ""
    )} for title, description, cards in steps]
