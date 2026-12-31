"""Construct an Angel sacrifice deck that can pay for Shilgengar's mass return."""

from dataclasses import replace
import math
import re

from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .saheeli import _interaction_roles, _ramp_roles
from .yshtola import spell_modes


COMMANDER = "Shilgengar, Sire of Famine"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "shilgengar-sire-of-famine"
COHORT = "shilgengar"
PROFILES = ((34, 11, .09), (35, 10, .08), (36, 9, .075), (37, 9, .065), (38, 8, .055))
SUMMARY = "Sacrifice Angels for Blood, keep three white or black mana open, then bring the graveyard back for a wave of entry triggers and flying threats."
MODEL_DESCRIPTION = (
    "The neural ranker uses Oracle text, types, mana, power, toughness, and collected decklists. "
    "The construction search distinguishes Angel toughness, extra creatures, Blood supply, and effects that still work after finality counters enter."
)

_ANGEL_TOKEN = re.compile(r"\bcreate\b[^.\n]{0,100}\bangel(?: artifact)? creature tokens?\b")
_CREATURE_TOKEN = re.compile(r"\bcreate\b[^.\n]{0,110}\bcreature tokens?\b")
_BLOOD_TOKEN = re.compile(r"\bcreate (?:a|one|two|three|x|that many) blood tokens?\b")
_ANGEL_SUPPORT = re.compile(r"\b(?:angel spells you cast cost|(?:other )?angels you control (?:get|have)|"
                            r"(?:whenever|if) (?:an? |another |one or more )?(?:angels?|angel or cleric) "
                            r"(?:you control )?(?:enters?|dies?|would enter)|for each angel you control)\b")
_BLOOD_PAYOFF = re.compile(r"\b(?:whenever you (?:create or sacrifice|create|sacrifice) (?:a |one or more )?(?:blood )?tokens?|"
                           r"whenever a token you control leaves the battlefield|"
                           r"whenever (?:an|another) (?:artifact|creature or artifact|artifact or creature) (?:you control )?"
                           r"is put into a graveyard from the battlefield)\b")
_DEATH_PAYOFF = re.compile(r"\bwhenever (?:an? |another |one or more )?(?:nontoken |other )?creatures? "
                            r"(?:you control )?dies?\b")
_ENTRY_PAYOFF = re.compile(r"\b(?:whenever (?:an? |another |one or more |one or more other )?creatures? "
                            r"(?:you control )?enters?|when (?:this creature|[^,.\n]+) enters)\b")
_ENTRY_EFFECT = re.compile(r"\b(?:destroy|exile|create [^.\n]+tokens?|draw [^.\n]*cards?|"
                           r"deals? [^.\n]+damage|sacrifices? [^.\n]+|loses? [^.\n]+life|"
                           r"return [^.\n]+from [^.\n]+graveyard|gain[s]? [^.\n]+life|"
                           r"search your library)\b")
_RETURN = re.compile(r"\b(?:return|put) [^.\n]{0,130}(?:creature|permanent) cards?[^.\n]{0,100}"
                     r"\b(?:onto|to) the battlefield\b")
_RESET = re.compile(r"\bremove (?:a|one|x|any number of|up to x|all) counters? "
                    r"from (?:target (?:nonland )?permanent|another target creature|a permanent you control)\b"
                    r"|\bexile (?:up to one |another )?target (?:creature|nonland permanent|artifact or creature)"
                    r"(?: you control)?[,.:][^.\n]{0,110}\breturn (?:it|that card|that permanent)\b")
_SELF_FEED = re.compile(r"\b(?:surveil [1-9x]|mill (?:two|three|four|five|[2-9x]) cards?|"
                        r"put (?:that|those|them|it|the rest) [^.\n]{0,44}(?:into|in) your graveyard)\b")
_BLACK_SWEEP = re.compile(r"\b(?:all |each )?(?:other )?creatures? get -[x0-9]+/-[x0-9]+\b")
_PROTECT = re.compile(r"\b(?:target creature you control|creatures you control|permanents you control) "
                      r"(?:(?:gains?|have) (?:hexproof|indestructible)|phases? out)\b")
_SPEND_BLOOD = re.compile(r"\bsacrifice (?:(?:a|two|three|any number of) )?blood tokens?:")

_NOTES = {
    "Angels": "Shilgengar uses the Angel's toughness as the Blood yield if it is an Angel when sacrificed.",
    "Large Angels": "Can fund most or all of the six-Blood cost from a single sacrifice at its usual toughness.",
    "Angel tokens": "Can establish Angel sacrifice material even when there are few Angel cards on the battlefield.",
    "Angel support": "Rewards having Angels or helps the deck put its Angels onto the battlefield.",
    "Fodder": "Can supply another body to sacrifice and help charge the return ability.",
    "Blood sources": "Produces Blood through its own effect to supplement the commander's sacrifice outlet.",
    "Blood payoff": "Values token creation, Blood sacrifices, or artifacts going to the graveyard.",
    "Death payoff": "Rewards creatures dying before finality replacement effects exile them.",
    "Graveyard setup": "Can move creature cards into the graveyard in advance of a return.",
    "Graveyard return": "Provides another route to bring a permanent back while the commander is unavailable.",
    "Entry payoff": "Can provide value on the mass return even if finality will prevent a later dies trigger.",
    "Finality reset": "Can remove a finality counter or return the permanent as a new object.",
    "Protection": "Can keep the commander or the next wave available against some removal.",
}
_BONUS = {
    "Angels": .83, "Large Angels": .79, "Early Angel": .61, "Angel tokens": .87, "Angel support": .55,
    "Fodder": .65, "Blood sources": 1.09, "Blood payoff": 1.07, "Death payoff": .43,
    "Graveyard setup": .62, "Graveyard return": .60, "Entry payoff": .87, "Finality reset": .63,
    "Early ramp": .75, "Interaction": .65, "Sweepers": .49, "Card advantage": .44, "Protection": .71,
}
_PRIORITIES = ((), ("Early Angel", "Blood sources", "Entry payoff"), ("Early ramp", "Blood payoff", "Finality reset"))


def classify_spell(card, price_cents=0):
    base = _spell(card)
    types, mana, value, front = next(spell_modes(card))
    face = card_faces(card)[0]
    subtypes = face["type_line"].partition(" — ")[2].split()
    keywords = set(card.get("keywords", ()))
    is_creature = "Creature" in types
    angel = is_creature and ("Angel" in subtypes or "Changeling" in keywords)
    toughness = str(face.get("toughness", ""))
    roles = set(base.roles & {"Card advantage"})
    if angel:
        roles.add("Angels")
        if mana and 0 < value <= 3 and not re.search(r"\b(?:during your first, second, or third|"
                                                     r"as an additional cost to cast this spell, tap)\b", front):
            roles.add("Early Angel")
        if toughness.isdecimal() and int(toughness) >= 5:
            roles.add("Large Angels")
    if is_creature and value <= 3 and (
        keywords & {"Afterlife", "Persist", "Undying", "Unearth"} or re.search(
            r"\b(?:return this (?:card|creature) from your graveyard|"
            r"you may cast this (?:card|creature) from your graveyard)\b", front
        )
    ):
        roles.add("Fodder")
    for mode_types, cost, mode_value, text in spell_modes(card):
        if not cost or "Land" in mode_types:
            continue
        roles.update(_ramp_roles(base, mode_types, text, mode_value))
        roles.update(_interaction_roles(text, mode_value))
        if _BLACK_SWEEP.search(text):
            roles.add("Sweepers")
        own_token_lines = [line for line in text.splitlines() if _CREATURE_TOKEN.search(line)
                           and not re.search(r"\b(?:opponent|controller|each player) creates?\b", line)]
        if own_token_lines and mode_value <= 4:
            roles.add("Fodder")
        if any(_ANGEL_TOKEN.search(line) for line in own_token_lines):
            roles.add("Angel tokens")
        if _ANGEL_SUPPORT.search(text):
            roles.add("Angel support")
        if _BLOOD_TOKEN.search(text):
            roles.add("Blood sources")
        if _BLOOD_PAYOFF.search(text):
            roles.add("Blood payoff")
        if _DEATH_PAYOFF.search(text):
            roles.add("Death payoff")
        if is_creature and any(_ENTRY_PAYOFF.search(line) and _ENTRY_EFFECT.search(line)
                               for line in text.splitlines()
                               if "if you cast" not in line and "if it was cast" not in line):
            roles.add("Entry payoff")
        if _RETURN.search(text) and "graveyard" in text and "return all human creature cards" not in text:
            roles.add("Graveyard return")
        if "exiles all creature cards from their graveyard" in text and "onto the battlefield" in text:
            roles.add("Graveyard return")
        if _RESET.search(text):
            roles.add("Finality reset")
        if _PROTECT.search(text):
            roles.add("Protection")
        if _SELF_FEED.search(text) or "plainscycling" in text or "swampcycling" in text:
            roles.add("Graveyard setup")
    efficiency = -.14 * math.log1p(price_cents / 300)
    efficiency += .20 * ("Early Angel" in roles and toughness.isdecimal() and int(toughness) >= 3)
    if _SPEND_BLOOD.search(front):
        efficiency -= .27
    if "Death payoff" in roles and not roles & {"Blood payoff", "Entry payoff", "Blood sources"}:
        efficiency -= .13
    return replace(base, roles=frozenset(roles or {"Support"}),
                   signals=tuple(role for role in _NOTES if role in roles), efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(weight / (1 + .13 * coverage[role]) for role, weight in _BONUS.items() if role in spell.roles)
    return .61 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    blood = 2.2 * roles["Large Angels"] + 1.4 * roles["Angel tokens"] + roles["Fodder"] + roles["Blood sources"]
    return_payoff = roles["Entry payoff"] + 2 * roles["Blood payoff"] + .8 * roles["Finality reset"]
    return (1.8 * math.log1p(blood * return_payoff / 155)
            + .9 * math.log1p(roles["Graveyard setup"] * (1 + roles["Graveyard return"]) / 12))


def _policy(ramp):
    goals = {"Early ramp": ramp, "Early Angel": 5, "Angels": 13, "Large Angels": 4, "Fodder": 8, "Blood sources": 3,
             "Blood payoff": 3, "Graveyard setup": 3, "Graveyard return": 3, "Entry payoff": 8, "Finality reset": 2,
             "Interaction": 7, "Sweepers": 2, "Protection": 2, "Card advantage": 5}
    return ConstructionPolicy(goals, {"Mana acceleration": ramp + 4}, classify_spell, _fit, _NOTES,
                              "Scores efficient Angel sacrifices, Blood tokens, and battlefield entries that work through finality.")


def land_utility(card):
    return {"High Market": .48, "Phyrexian Tower": .63, "Vault of the Archangel": .40}.get(card["name"], 0)


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles,
                                 policy_for_ramp=_policy, priorities=_PRIORITIES, strategy_bonus=_strategy_bonus,
                                 extra_roles=_NOTES, land_utility=land_utility, utility_slots=1, bracket_plan=bracket_plan)


def game_plan(deck):
    return [
        {"title": "Get six Blood ready",
         "description": "Ramp toward Shilgengar and keep bodies to sacrifice. An Angel makes Blood equal to its toughness. Save six Blood and three white or black mana for the return ability."},
        {"title": "Choose when to bring the graveyard back",
         "description": "The return can happen whenever you have priority. Use it after a sweeper resolves or on the previous player's end step so the returned flyers can attack when you untap."},
        {"title": "Cash in the entries and sacrifices",
         "description": "Token payoffs use the Blood you create and spend. Reanimated creatures bring their entry effects, and finality counters exile them if they would go to the graveyard again."},
    ]
