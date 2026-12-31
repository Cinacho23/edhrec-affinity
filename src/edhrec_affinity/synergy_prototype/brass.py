"""Build an early Pirate crew and put profitable combat returns in Brass's graveyard."""

from dataclasses import replace
import math
import re

from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .saheeli import _interaction_roles, _ramp_roles
from .shilgengar import _RESET, _RETURN, _SELF_FEED
from .yshtola import spell_modes


COMMANDER = "Admiral Brass, Unsinkable"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "admiral-brass-unsinkable"
COHORT = "brass"
PROFILES = ((35, 11, .083), (36, 10, .074), (37, 9, .064), (38, 8, .054), (39, 8, .045))
SUMMARY = "Set up the graveyard with Pirates, return a hasty 4/4 at the start of combat, and turn the extra attacker into Treasure, cards, or more pressure."
MODEL_DESCRIPTION = (
    "The ranker learns from printed Oracle features and collected decklists. Construction checks Pirate identity in the graveyard, "
    "effects that work on an uncast return, early colored mana, and the attack rewards a returned Pirate can use immediately."
)

_EVASION = {"Flying", "Menace", "Shadow", "Skulk", "Fear", "Intimidate", "Horsemanship", "Islandwalk"}
_PIRATE_TOKENS = re.compile(r"\bcreate\b[^.\n]{0,120}\bpirate(?: artifact)? creature tokens?\b")
_CREW_PAYOFF = re.compile(
    r"\b(?:other pirates? you control (?:get|have)|pirate (?:spells?|creatures?) you cast cost|"
    r"for each (?:other )?pirate you control|pirates you control [^.\n]{0,30} (?:attack|deal|enters)|"
    r"(?:whenever|when) [^.\n]{0,55}pirates? you control (?:deals?|attacks?|enters?|dies?)|"
    r"for each other attacking creature that shares a creature type|"
    r"search your library for a pirate card)\b"
)
_ENTRY_OR_ATTACK = re.compile(
    r"\b(?:when|whenever) [^,.\n]{1,100} (?:enters?(?: the battlefield)?|attacks?|deals? combat damage to a player)\b"
)
_RETURN_EFFECT = re.compile(
    r"\b(?:draws? [^.\n]{0,24}cards?|create [^.\n]+tokens?|(?:exile|destroy|tap) [^.\n]{0,40}target|"
    r"gain control of target|search your library|exile the top|loses? [^.\n]{0,20}life|"
    r"additional combat phase|return [^.\n]+from [^.\n]+graveyard)\b"
)
_FINISH = re.compile(
    r"\b(?:additional combat phase|deals? double that damage|"
    r"(?:pirates|attacking creatures|creatures) you control [^.\n]{0,45}get \+[3-9x]|"
    r"for each other attacking creature that shares a creature type|"
    r"each (?:other )?player loses [^.\n]{0,40}(?:half|third)|"
    r"deals? [^.\n]{0,24}damage to each (?:other )?opponent)\b"
)
_DISCARD = re.compile(
    r"\b(?:draw [^.\n]{0,40}then discard|discard (?:a|two|x|any number of) cards? (?:at random )?or|"
    r"you may discard (?:a|two|x|any number of) cards?|"
    r"as an additional cost to cast this spell, discard (?:a|two) cards?|"
    r"each player discards? (?:their hand|a card))\b|"
    r"(?m:^\{[^\n:]+, discard (?:a|two) cards?:)"
)
_TUTOR_TO_GRAVE = re.compile(r"\bsearch your library for [^.\n]+put (?:it|them|that card|those cards) into your graveyard\b")
_TREASURE = re.compile(r"\bcreate (?:a|one|two|three|x|that many) treasure tokens?\b")
_PROTECTION = re.compile(
    r"\b(?:target spell or ability that targets you or a creature you control|"
    r"(?:equipped creature|target creature you control|creatures you control) [^.\n]{0,34}"
    r"(?:hexproof|shroud|indestructible|phases? out))\b"
)

_NOTES = {
    "Pirates": "Is a Pirate creature card in the graveyard on its own, including a card with changeling.",
    "Early crew": "A cheap Pirate advances the board before Admiral Brass can return a creature.",
    "Evasive Pirates": "Has built-in evasion that can help a returned Pirate deal combat damage.",
    "Pirate tokens": "Puts additional Pirate bodies on the battlefield without using a graveyard card.",
    "Crew payoff": "Rewards actual Pirates entering, attacking, dealing damage, or staying in play.",
    "Early graveyard setup": "Can place cards in your graveyard ahead of the first Admiral Brass combat.",
    "Graveyard setup": "Can put your Pirate cards into the graveyard to prepare a return target.",
    "Combat return target": "Can profit from entering, attacking, or connecting when Brass returns it.",
    "Combat finish": "Can convert Pirate entries or attacks into significant pressure.",
    "Backup return": "Can return a creature card from a graveyard independently of Admiral Brass.",
    "Finality reset": "Can clear a finality counter or make the creature a new object when targeting conditions are met.",
    "Protection": "Can protect the commander or a chosen creature when its conditions are met.",
    "Treasure": "Adds Treasure to spend on a later cast or re-equip.",
}
_BONUS = {
    "Pirates": .74, "Early crew": .64, "Evasive Pirates": .56, "Pirate tokens": .69, "Crew payoff": .88,
    "Early graveyard setup": .76, "Graveyard setup": .62, "Combat return target": 1.04, "Combat finish": .92,
    "Backup return": .50, "Finality reset": .46, "Protection": .65, "Treasure": .54,
    "Early ramp": .78, "Card advantage": .43, "Interaction": .68, "Sweepers": .47,
}
_PRIORITIES = ((), ("Early graveyard setup", "Combat return target", "Treasure"),
               ("Early ramp", "Early crew", "Crew payoff"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, mana, value, front = next(spell_modes(card))
    creature = "Creature" in types
    subtypes = card_faces(card)[0]["type_line"].partition(" — ")[2].split()
    keywords = set(card.get("keywords", ()))
    pirate = creature and ("Pirate" in subtypes or "Changeling" in keywords)
    can_attack = "Defender" not in keywords and "can't attack" not in front
    roles = set(baseline.roles & {"Card advantage"})
    if pirate:
        roles.add("Pirates")
        if mana and "{X}" not in mana and value <= 3:
            roles.add("Early crew")
        if can_attack and (keywords & _EVASION or "can't be blocked" in front):
            roles.add("Evasive Pirates")
            if value >= 3 or "can't be blocked" in front or _RETURN_EFFECT.search(front):
                roles.add("Combat return target")
        if _FINISH.search(front) or any(
            _ENTRY_OR_ATTACK.search(line) and _RETURN_EFFECT.search(line)
            for line in front.splitlines()
            if not re.search(r"if (?:you cast|it was cast|it entered from your hand)|when you cast", line)
        ):
            roles.add("Combat return target")
    for mode_types, cost, mode_value, text in spell_modes(card):
        if not cost or "Land" in mode_types:
            continue
        roles.update(_ramp_roles(baseline, mode_types, text, mode_value))
        roles.update(_interaction_roles(text, mode_value))
        if _PIRATE_TOKENS.search(text) and not re.search(r"\b(?:opponent|controller|each player) creates?\b", text):
            roles.add("Pirate tokens")
        if _CREW_PAYOFF.search(text):
            roles.add("Crew payoff")
        needs_vehicle = "if a pirate and a vehicle attacked" in text
        if not needs_vehicle and (_SELF_FEED.search(text) or _DISCARD.search(text) or _TUTOR_TO_GRAVE.search(text)):
            roles.add("Graveyard setup")
            if mode_value <= 3 and not re.search(
                r"combat damage|whenever you attack|opponent discards|activate only (?:if|while)[^.\n]{0,40}attack", text
            ):
                roles.add("Early graveyard setup")
        if _RETURN.search(text) and "graveyard" in text:
            roles.add("Backup return")
        if "whenever you cycle a card" not in text and (_RESET.search(text) or re.search(
            r"\bexile [^.\n]{0,55}creatures?(?:, and/or lands)? you control[^.\n]{0,85}"
            r"\breturn (?:it|them|that card|those cards)\b", text
        )):
            roles.add("Finality reset")
        if _FINISH.search(text):
            roles.add("Combat finish")
        if _PROTECTION.search(text):
            roles.add("Protection")
        if _TREASURE.search(text) and "controller creates" not in text:
            roles.add("Treasure")
    efficiency = -.14 * math.log1p(price_cents / 300)
    if "Combat return target" in roles and value >= 5 and "{X}" not in mana:
        efficiency += .13
    if creature and not pirate and value >= 5:
        efficiency -= .42
    return replace(baseline, roles=frozenset(roles or {"Support"}),
                   signals=tuple(role for role in _NOTES if role in roles), efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(weight / (1 + .14 * coverage[role]) for role, weight in _BONUS.items() if role in spell.roles)
    return .62 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    returns = 1.7 * roles["Combat return target"] + .65 * roles["Evasive Pirates"]
    crew = roles["Early crew"] + roles["Pirate tokens"]
    setup = roles["Early graveyard setup"] + .5 * roles["Graveyard setup"]
    return 1.7 * math.log1p(returns * setup / 95) + 1.0 * math.log1p(crew * roles["Crew payoff"] / 65)


def _policy(ramp):
    goals = {"Pirates": 24, "Early crew": 11, "Evasive Pirates": 5, "Pirate tokens": 3, "Crew payoff": 6,
             "Combat return target": 10, "Combat finish": 4, "Early graveyard setup": 6, "Graveyard setup": 9,
             "Backup return": 2, "Finality reset": 1, "Protection": 2, "Early ramp": ramp, "Treasure": 5,
             "Interaction": 7, "Sweepers": 2, "Card advantage": 6}
    return ConstructionPolicy(goals, {"Mana acceleration": ramp + 4}, classify_spell, _fit, _NOTES,
                              "Scores a crew and graveyard setup before Brass, then Pirate returns for combat value.")


def land_utility(card):
    return {"Port of Karfell": .55, "Desolate Lighthouse": .37, "Takenuma, Abandoned Mire": .28}.get(card["name"], 0)


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles,
                                 policy_for_ramp=_policy, priorities=_PRIORITIES, strategy_bonus=_strategy_bonus,
                                 extra_roles=_NOTES, tribe="Pirate", land_utility=land_utility, utility_slots=1,
                                 bracket_plan=bracket_plan)


def game_plan(deck):
    return [
        {"title": "Prepare a crew and a Pirate in the graveyard",
         "description": "Have Treasure or colored mana ready for Admiral Brass. Discard or mill a real Pirate creature card so the first beginning-of-combat trigger has a target."},
        {"title": "Return the Pirate that changes combat",
         "description": "Choose an entry effect for immediate value, an evasive Pirate for a clean hit, or a damage payoff for an established crew. Its base stats are 4/4 and it has haste that turn."},
        {"title": "Preserve the crew through finality",
         "description": "Returned Pirates will be exiled if they would go to the graveyard. Use the entry and attack value first, and plan another target for the next combat."},
    ]
