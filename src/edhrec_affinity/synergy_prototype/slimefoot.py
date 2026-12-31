"""Build Saproling supply, practical sacrifice outlets, and several ways to drain the table."""

from dataclasses import replace
import math
import re

from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .saheeli import _interaction_roles, _ramp_roles
from .yshtola import _mana_value, spell_modes


COMMANDER = "Slimefoot, the Stowaway"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "slimefoot-the-stowaway"
COHORT = "slimefoot"
PROFILES = ((34, 10, .078), (35, 9, .071), (36, 9, .062), (37, 8, .052), (38, 8, .045))
SUMMARY = "Make Saprolings efficiently, hold a free way to sacrifice them, and stack damage and life loss as the tokens die."
MODEL_DESCRIPTION = (
    "The ranker learns from Oracle features and collected decklists. The optimizer separates actual Saproling copies, repeatable outbreaks, "
    "the mana paid to sacrifice a creature, and death triggers that work with tokens."
)

_SAPROLINGS = re.compile(r"\bcreate\b[^.\n]{0,125}\bsaproling(?: artifact)? creature tokens?\b")
_RECIPIENT = re.compile(r"\b(?:each player|that player|target opponent|opponent|controller) creates?\b")
_SPORES = re.compile(r"\b(?:put a spore counter on|put spore counters on|remove (?:two|three) spore counters)\b")
_OUTLET_COST = re.compile(
    r"\bsacrifice (?:an? |another |one or more |any number of |two )?(?:other )?"
    r"(?:saprolings?|creatures?|artifact or creature|creature or artifact|creature or enchantment)\b"
)
_DEATH = re.compile(
    r"\bwhenever (?:this creature or )?(?:an? |another |one or more )?(?:other )?"
    r"(?:creature tokens?|saprolings?|creatures?|creature or artifact|artifact or creature)"
    r"(?: you control)? (?:dies?|die|is put into a graveyard from the battlefield)\b"
)
_DEATH_NONTOKEN = re.compile(r"\b(?:nontoken|non-token)\b")
_DEATH_REWARD = re.compile(r"\b(?:loses? [^.\n]{0,24}life|deals? [^.\n]{0,24}damage|"
                           r"draws? [^.\n]{0,24}cards?|create [^.\n]{0,70}tokens?|gains? [^.\n]{0,24}life)\b")
_TOKEN_REWARD = re.compile(
    r"\b(?:whenever you (?:create or sacrifice|create|sacrifice) (?:a |one or more )?(?:creature )?tokens?|"
    r"whenever (?:a|one or more) (?:creature )?tokens? you control leaves? the battlefield|"
    r"for each (?:creature )?token you control|(?:creature )?tokens you control (?:get|have)|"
    r"saprolings you control (?:get|have)|for each saproling you control)\b"
)
_OTHER_DRAINS = re.compile(
    r"\b(?:each (?:other )?opponent loses? (?:one|[1-9x]|that much) life|"
    r"deals? [^.\n]{0,29}damage to each (?:other )?opponent)\b"
)
_SACRIFICE_OR_LEAVE = re.compile(
    r"\b(?:sacrifice|leaves? the battlefield|is put into a graveyard from the battlefield)\b"
)
_MULTIPLIER = re.compile(
    r"\bcreate twice that many [^.\n]{0,30}tokens?\b|"
    r"\bfor each (?:creature )?token you control, create a token that's a copy of\b"
)
_FINISH = re.compile(
    r"\b(?:creatures|saprolings|attacking creatures) you control [^.\n]{0,70}"
    r"get \+[3-9x]/\+"
)
_PROTECT = re.compile(
    r"\b(?:creatures|permanents) you control (?:gain (?:hexproof|indestructible)|phase out)\b|"
    r"\btarget creature [^.\n]{0,50}(?:gains? (?:hexproof|indestructible)|phases? out)\b"
)
_SWEEP = re.compile(r"\b(?:destroy each nonland permanent|\b(?:all|each) creatures? gets? -[\dx]+/-[\dx]+)\b")
_EARLY_CONDITIONS = re.compile(
    r"\b(?:if a creature died|if an opponent|for each|landfall|upkeep|end step|sacrifice another|"
    r"when you do|spore counters?|exile a creature card from your graveyard|"
    r"when(?:ever)? (?:(?!\benters\b)[^.\n]){0,45}(?:dies|die))\b"
)

_NOTES = {
    "Saproling sources": "Creates actual Saproling tokens under your control or is a Saproling through changeling.",
    "Early Saprolings": "Supplies actual Saproling fodder at a modest cost without a long counter setup.",
    "Saproling engines": "Can create Saprolings repeatedly once the stated conditions or mana costs are met.",
    "Spore production": "Can take several upkeeps or need other Fungi to place enough spore counters.",
    "Free outlets": "Can sacrifice actual Saprolings without paying mana.",
    "Paid outlets": "Can sacrifice actual Saprolings with a payment or limited window.",
    "Death payoff": "Rewards token deaths, including Saprolings that go to the graveyard.",
    "Table drain": "Adds damage or life loss to each opponent from a qualifying token event.",
    "Token payoff": "Uses the token board or token events even when Slimefoot is unavailable.",
    "Token multiplier": "Can add copies of existing or new Saprolings.",
    "Combat finish": "Lets a developed Saproling board threaten combat as another finish.",
    "Protection": "Helps preserve Slimefoot or the token board when the conditions are met.",
}
_BONUS = {
    "Saproling sources": 1.16, "Early Saprolings": .71, "Saproling engines": .79, "Spore production": .29,
    "Free outlets": 1.13, "Paid outlets": .43, "Death payoff": .81, "Table drain": .98, "Token payoff": .60,
    "Token multiplier": .80, "Combat finish": .74, "Protection": .65,
    "Early ramp": .82, "Card advantage": .46, "Interaction": .65, "Sweepers": .44,
}
_PRIORITIES = ((), ("Early Saprolings", "Saproling engines", "Free outlets"), ("Early ramp", "Table drain", "Token payoff"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, mana, value, front = next(spell_modes(card))
    subtypes = card_faces(card)[0]["type_line"].partition(" — ")[2].split()
    keywords = set(card.get("keywords", ()))
    roles = set(baseline.roles & {"Card advantage"})
    if "Creature" in types and ("Saproling" in subtypes or "Changeling" in keywords):
        roles.add("Saproling sources")
        if 0 < value <= 3 and "{X}" not in mana:
            roles.add("Early Saprolings")
    for mode_types, cost, mode_value, text in spell_modes(card):
        if not cost or "Land" in mode_types:
            continue
        roles.update(_ramp_roles(baseline, mode_types, text, mode_value))
        immediate_answers = "\n".join(line for line in text.splitlines()
                                      if not re.search(r"creatures that blocked or were blocked|"
                                                       r"if you control (?:five|six|seven|[5-9]) or more lands", line))
        roles.update(_interaction_roles(immediate_answers, mode_value))
        if _SWEEP.search(immediate_answers):
            roles.add("Sweepers")
        for line in text.splitlines():
            activation, separator, _ = line.partition(":")
            outlet = _OUTLET_COST.search(activation) if separator else None
            if outlet and not re.search(r"\b(?:nontoken |another nontoken |tapped |untapped )creature\b", activation):
                mana_payment = _OUTLET_COST.sub("", activation)
                free = not re.search(r"\{[^}]+\}|remove [^.\n]+ counters", mana_payment) and "activate only once" not in line
                if mode_types & {"Artifact", "Creature", "Enchantment", "Planeswalker"} and not activation.startswith("choose"):
                    roles.add("Free outlets" if free else "Paid outlets")
            source = _SAPROLINGS.search(line) and not _RECIPIENT.search(line)
            if source:
                roles.add("Saproling sources")
                if separator or re.search(r"\b(?:whenever|at the beginning)\b", line) or "buyback" in text:
                    roles.add("Saproling engines")
                if mode_value <= 3 and "{X}" not in cost and not _EARLY_CONDITIONS.search(line):
                    extra = _mana_value(activation.upper()) if separator and activation.startswith("{") else 0
                    if mode_value + extra <= 3:
                        roles.add("Early Saprolings")
            death = (_DEATH.search(line) and not _DEATH_NONTOKEN.search(line)
                     and not line.startswith("as long as you control a cleric"))
            token_reward = _TOKEN_REWARD.search(line)
            if death and _DEATH_REWARD.search(line):
                roles.add("Death payoff")
            if token_reward:
                roles.add("Token payoff")
            if _OTHER_DRAINS.search(line) and (death or token_reward or _SACRIFICE_OR_LEAVE.search(line)):
                roles.add("Table drain")
        if _SPORES.search(text):
            roles.add("Spore production")
        if _MULTIPLIER.search(text):
            roles.add("Token multiplier")
        if _FINISH.search(text):
            roles.add("Combat finish")
        if _PROTECT.search(text):
            roles.add("Protection")
        if "equipped creature dies" in text and "draw two cards" in text:
            roles.update({"Death payoff", "Card advantage"})
    efficiency = -.14 * math.log1p(price_cents / 300)
    if "Spore production" in roles and "Early Saprolings" not in roles and not roles & {
        "Free outlets", "Paid outlets", "Table drain", "Death payoff"
    }:
        efficiency -= .27
    if "Free outlets" in roles and value <= 2:
        efficiency += .19
    return replace(baseline, roles=frozenset(roles or {"Support"}),
                   signals=tuple(role for role in _NOTES if role in roles), efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(weight / (1 + .13 * coverage[role]) for role, weight in _BONUS.items() if role in spell.roles)
    return .61 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    supply = roles["Saproling sources"] + roles["Saproling engines"] + .7 * roles["Early Saprolings"]
    sacrifice = 1.7 * roles["Free outlets"] + .65 * roles["Paid outlets"]
    reward = roles["Table drain"] + .6 * roles["Death payoff"]
    return 1.9 * math.log1p(supply * sacrifice / 125) + 1.4 * math.log1p(reward * supply / 88)


def _policy(ramp):
    goals = {"Saproling sources": 18, "Early Saprolings": 7, "Saproling engines": 7, "Free outlets": 5,
             "Paid outlets": 2, "Death payoff": 6, "Table drain": 4, "Token payoff": 3, "Token multiplier": 2,
             "Combat finish": 2, "Protection": 2, "Early ramp": ramp, "Interaction": 7, "Sweepers": 2,
             "Card advantage": 6}
    return ConstructionPolicy(goals, {"Mana acceleration": ramp + 4}, classify_spell, _fit, _NOTES,
                              "Scores Saproling production, repeatable sacrifices, and table-wide damage from real token deaths.")


def land_utility(card):
    return {"High Market": .68, "Phyrexian Tower": .62, "Bojuka Bog": .30}.get(card["name"], 0)


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles,
                                 policy_for_ramp=_policy, priorities=_PRIORITIES, strategy_bonus=_strategy_bonus,
                                 extra_roles=_NOTES, land_utility=land_utility, utility_slots=1, bracket_plan=bracket_plan)


def game_plan(deck):
    return [
        {"title": "Build an actual Saproling board",
         "description": "Produce the first Saprolings from cheap spells and use repeatable sources to multiply the board. Slimefoot can spend four mana to add another token once other options are covered."},
        {"title": "Keep an outlet available",
         "description": "Hold a way to sacrifice the tokens without extra mana when you need an immediate answer to a sweeper. Each Saproling that dies triggers Slimefoot once."},
        {"title": "Stack the damage and close the game",
         "description": "Add a second death or token payoff before cashing in multiple tokens, or attack with a pumped team and sacrifice the Saprolings that will die in combat."},
    ]
