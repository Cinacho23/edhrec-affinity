"""Build attack density, connive payoffs, and a second use for discarded cards."""

from dataclasses import replace
import math
import re

from ..build_styles.sources import card_key
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .saheeli import _interaction_roles, _ramp_roles
from .yshtola import _mana_value, spell_modes


COMMANDER = "Raffine, Scheming Seer"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "raffine-scheming-seer"
COHORT = "raffine"
PROFILES = ((34, 8, .09), (35, 8, .08), (36, 7, .075), (37, 7, .065), (38, 6, .055))
SUMMARY = "Get attackers down before Raffine, build one evasive threat through connive, and recover useful spells from the graveyard."
MODEL_DESCRIPTION = (
    "The neural ranker uses Oracle text, types, mana, power, toughness, and collected decklists. "
    "The construction search checks which cards supply early attackers, reward drawing or discarding, and turn the resulting board into damage."
)

_EVASION = {"Flying", "Menace", "Shadow", "Horsemanship", "Skulk", "Fear", "Intimidate"}
_CREATURE_TOKEN = re.compile(r"\bcreate\b[^.\n]{0,120}\bcreature tokens?\b")
_PAYOFF = re.compile(r"\b(?:whenever|for each) (?:you (?:cycle or )?discard|you cycle or discard|"
                     r"you draw (?:a card|your second card)|[^.\n]{0,20} cards? you discard)\b")
_DISCARD_OWN = re.compile(r"\b(?:you may discard|draw [^.\n]{0,35} then discard|"
                          r"(?:^|[.:\n—] )discard (?:a|one|two|x|your hand|any number of) |connives?(?: [x\d]+)?\b)", re.M)
_RETURN = re.compile(r"\b(?:return|put) [^.\n]{0,95}(?:creature|permanent) cards?[^.\n]{0,80}"
                     r"\b(?:onto|to) the battlefield\b")
_SELF_RETURN = re.compile(r"\b(?:return this \w+|return [^,.\n]+ from your graveyard to your hand|"
                          r"cast this (?:card|spell|creature) from your graveyard)\b")
_GRAVE_REUSE = {"Flashback", "Escape", "Unearth", "Disturb", "Embalm", "Eternalize", "Aftermath", "Encore"}
_COUNTER_PAYOFF = re.compile(r"\b(?:creatures? you control (?:with|that have) (?:a|one or more) \+1/\+1 counters?|"
                             r"whenever [^.\n]{0,70} with (?:a|one or more) \+1/\+1 counters? [^.\n]{0,45}deals?)\b")
_COMBAT_FINISH = re.compile(r"\b(?:gain(?:s)? double strike|can't be blocked this turn|"
                            r"(?:creatures|attacking creatures) you control [^.\n]{0,38}(?:get \+[3-9x]|gain trample)|"
                            r"deals? combat damage to a player[^.\n]{0,45}(?:loses|connives))\b")
_PROTECT = re.compile(r"\b(?:creatures|permanents) you control (?:gain (?:hexproof|indestructible)|phase out)\b|"
                      r"\btarget creature[^.\n]{0,55}(?:gains? (?:hexproof|indestructible|protection)|phases? out)\b|"
                      r"\btarget spell or ability that targets you or a creature you control\b")
_BIG_ENTRY = re.compile(r"\b(?:when|whenever) [^,.\n]+ (?:enters|attacks|dies)[^.\n]{0,130}\b"
                        r"(?:exiles?|destroys?|sacrifices?|draws? (?:two|three|[2-9])|create (?:two|three|four|[2-9]))\b")
_SWEEPER = re.compile(r"\b(?:creatures|nonland permanents) (?:get -[x0-9]/-[x0-9]|with power [^.\n]+ are destroyed)\b")
_THREAT_DRAWS = re.compile(r"\b(?:whenever you draw a card[^.\n]{0,80}(?:damage|loses? [1-9] life|gets? \+1/\+0)|"
                           r"whenever a creature you control deals combat damage to a player[^.\n]+draw)\b")

_NOTES = {
    "Early attackers": "Provides a creature that can join early attacks and get Raffine's connive started.",
    "Evasive bodies": "Supplies an attacker able to carry connive counters through some blockers.",
    "Attack bodies": "Adds creature tokens that can increase the size of later connive triggers.",
    "Discard payoff": "Rewards a draw or discard event that can come from a Raffine attack.",
    "Recoverable discard": "Can be used again from the graveyard or recovered after a discard.",
    "Graveyard return": "Can turn a discarded creature or permanent card into battlefield presence.",
    "Reanimation target": "Offers a substantial board effect if returned after being discarded.",
    "Counter payoff": "Rewards a creature marked with the counters Raffine can put on it.",
    "Combat finish": "Can turn a widened board, a marked attacker, or repeated draw triggers into pressure.",
    "Protection": "Can preserve an attacker, Raffine, or the attacking board when its conditions apply.",
}
_BONUS = {
    "Early attackers": .91, "Evasive bodies": .84, "Attack bodies": .65, "Repeatable bodies": .46,
    "Discard payoff": .98, "Recoverable discard": .61, "Graveyard return": .65, "Reanimation target": .63,
    "Counter payoff": .85, "Combat finish": .83, "Protection": .68, "Interaction": .68, "Sweepers": .40,
    "Early ramp": .60, "Card advantage": .42, "Discard outlet": .32,
}
_PRIORITIES = ((), ("Early attackers", "Discard payoff", "Graveyard return"), ("Early ramp", "Protection", "Evasive bodies"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, mana, value, front = next(spell_modes(card))
    keywords = set(card.get("keywords", ()))
    is_creature = "Creature" in types
    can_attack = is_creature and "Defender" not in keywords and "this creature can't attack" not in front
    evasive = can_attack and (keywords & _EVASION or "this creature can't be blocked" in front)
    roles = set(baseline.roles & {"Card advantage"})
    if can_attack and 0 < value <= 2 and "{X}" not in mana:
        roles.add("Early attackers")
    if evasive and value <= 4:
        roles.add("Evasive bodies")
    if (_GRAVE_REUSE & keywords or "in your graveyard" in front or "from your graveyard" in front) and (
        _GRAVE_REUSE & keywords or _SELF_RETURN.search(front) or "exile this card from your graveyard" in front
    ):
        roles.add("Recoverable discard")
    if is_creature and value >= 5 and (_BIG_ENTRY.search(front) or _THREAT_DRAWS.search(front)):
        roles.add("Reanimation target")
    for mode_types, cost, mode_value, text in spell_modes(card):
        if not cost or "Land" in mode_types:
            continue
        roles.update(_ramp_roles(baseline, mode_types, text, mode_value))
        roles.update(_interaction_roles(text, mode_value))
        if _SWEEPER.search(text):
            roles.add("Sweepers")
        own_tokens = [line for line in text.splitlines() if _CREATURE_TOKEN.search(line)
                      and not re.search(r"\b(?:each player|each opponent|that player|controller|opponent) creates?\b", line)]
        if own_tokens and mode_value <= 5:
            roles.add("Attack bodies")
            if any(re.search(r"\bwhenever\b|\bat the beginning\b|^\{[^:\n]+:", line) for line in own_tokens):
                roles.add("Repeatable bodies")
            for line in own_tokens:
                if re.search(r"\bwhenever\b|at the beginning|^\{[^:\n]+:", line):
                    continue
                additional = _mana_value(line.partition("—")[0].upper()) if line.startswith("+ ") else 0
                if mode_value + additional <= 2 and "{X}" not in cost:
                    roles.add("Early attackers")
        if _PAYOFF.search(text):
            roles.add("Discard payoff")
        if "connive" in text or _DISCARD_OWN.search(text):
            roles.add("Discard outlet")
        if _RETURN.search(text) and re.search(r"\b(?:from (?:your|a|their|that player's) graveyard|"
                                              r"enchant creature card in a graveyard)\b", text):
            roles.add("Graveyard return")
        if _COUNTER_PAYOFF.search(text):
            roles.add("Counter payoff")
        if _COMBAT_FINISH.search(text) or _THREAT_DRAWS.search(text):
            roles.add("Combat finish")
        if _PROTECT.search(text):
            roles.add("Protection")
    if re.search(r"\bdraw (?:a card|two cards), then discard\b", front) and "whenever" not in front:
        roles.discard("Card advantage")
    efficiency = -.14 * math.log1p(price_cents / 300) + .22 * ("Early attackers" in roles and value == 1)
    if "{X}" in mana and is_creature:
        efficiency -= .25
    if "{s}" in front:
        efficiency -= .85
    return replace(baseline, roles=frozenset(roles or {"Support"}),
                   signals=tuple(role for role in _NOTES if role in roles), efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    synergy = sum(weight / (1 + .13 * coverage[role]) for role, weight in _BONUS.items() if role in spell.roles)
    return .62 * score + spell.efficiency + emphasis * synergy


def _strategy_bonus(roles):
    attackers = roles["Early attackers"] + 1.5 * roles["Attack bodies"]
    payoff = roles["Evasive bodies"] + roles["Combat finish"] + roles["Discard payoff"]
    recursion = roles["Graveyard return"] * roles["Reanimation target"]
    return 1.7 * math.log1p(attackers * payoff / 135) + 1.2 * math.log1p(recursion / 8)


def _policy(ramp):
    goals = {"Early attackers": 16, "Evasive bodies": 10, "Early ramp": ramp, "Discard payoff": 5,
             "Attack bodies": 5, "Graveyard return": 4, "Recoverable discard": 4, "Reanimation target": 3,
             "Combat finish": 4, "Interaction": 8, "Protection": 3, "Sweepers": 2, "Card advantage": 6}
    return ConstructionPolicy(goals, {"Mana acceleration": ramp + 4}, classify_spell, _fit, _NOTES,
                              "Scores early attacks alongside payoff events, graveyard support, and ways to finish in combat.")


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles,
                                 policy_for_ramp=_policy, priorities=_PRIORITIES, strategy_bonus=_strategy_bonus,
                                 extra_roles=_NOTES, bracket_plan=bracket_plan)


def game_plan(deck):
    return [
        {"title": "Attack as soon as Raffine arrives",
         "description": "Play cheap bodies before Raffine. Declare several attackers to connive more cards and concentrate the counters on an attacker that can connect."},
        {"title": "Turn discards into another resource",
         "description": "Keep enough lands, put an expensive creature into the graveyard when you can return it, and use recurring cards or discard payoffs to sustain later attacks."},
        {"title": "Protect the threat you grew",
         "description": "Use protection or evasion to get damage through. After a board wipe, use recursion to establish a second wave."},
    ]
