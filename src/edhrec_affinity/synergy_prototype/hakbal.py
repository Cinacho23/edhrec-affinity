"""Build a Merfolk board that explores every combat and turns counters into damage."""

from dataclasses import replace
import math
import re

from ..build_styles.deckbuilding import _oracle
from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .yshtola import spell_modes


COMMANDER = "Hakbal of the Surging Soul"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "hakbal-of-the-surging-soul"
COHORT = "hakbal"
PROFILES = ((34, 10, .08), (35, 9, .07), (36, 9, .06), (37, 8, .06), (38, 8, .05))
SUMMARY = "Build a cheap Merfolk board, use Hakbal to explore and keep hitting land drops, then push through with a team that has grown out of range."
MODEL_DESCRIPTION = (
    "The neural ranker scores Oracle text, card types, mana costs, color identity, power, toughness, and collected decklists. "
    "The optimizer pairs cheap Merfolk and Merfolk tokens with explore payoffs, protection, and ways to get the larger team through combat."
)

_MERFOLK_TOKEN = re.compile(r"\bcreate\b[^.\n]{0,130}\bmerfolk(?:[ -][a-z]+){0,3} creature tokens?\b")
_TRIBAL_ANTHEM = re.compile(r"\b(?:other )?merfolk(?: creatures)?(?: you control)? get \+[1-9]\d*/\+[1-9]\d*")
_TRIBAL_REDUCTION = re.compile(r"\b(?:merfolk spells(?: and \w+ spells)?|creature spells you cast of the chosen type) (?:you cast )?cost \{[12]\} less")
_LAND_RAMP = re.compile(r"\bsearch your library[^.\n]{0,80}\b(?:land|forest) cards?\b[^.\n]{0,80}\bonto the battlefield\b")
_EXPLORE = re.compile(r"\b(?:explores?|explore again)\b")
_EXPLORE_PAYOFF = re.compile(r"\b(?:whenever a creature you control explores|if a creature you control would explore)\b")
_COUNTER_TEAM = re.compile(r"\bput (?:a|one|two|x|that many) \+1/\+1 counters? on "
                           r"(?:each (?:of up to \w+ target |other )?)(?:creature|merfolk)s? you control\b")
_COUNTER_PAYOFF = re.compile(r"(?:\b(?:creatures?|permanents?) you control (?:that )?(?:have|with) (?:a |one or more )?\+1/\+1 counter|"
                             r"\bfor each creature you control with a \+1/\+1 counter|\bwithout a \+1/\+1 counter)")
_COUNTER_AMPLIFIER = re.compile(r"\bif one or more \+1/\+1 counters would be put on (?:a creature|a permanent|creatures) you control")
_FLOOD = re.compile(r"\b(?:each land|enchanted land|that land|it|target land) (?:becomes|is) an island\b")
_TEAM_ACCESS = re.compile(r"\b(?<!land )(?:creatures you control|(?:other )?merfolk(?: creatures)? you control|other merfolk(?: creatures)?) "
                          r"(?:with (?:a |one or more )?\+1/\+1 counters? on them )?(?:get \+\d+/[+-]?\d+ and )?"
                          r"(?:can't be blocked|(?:have|gain) (?:flying|trample|islandwalk))\b")
_TEAM_FINISH = re.compile(r"\b(?:creatures? you control|other creatures? you control|merfolk you control)[^.\n]{0,75}"
                          r"(?:get \+(?:x|[3-9])|gain (?:double strike|trample))\b|\bwithout a \+1/\+1 counter on it\b")
_TEAM_PROTECTION = re.compile(r"(?:^|[.,:—]\s*|\ball |\bother )"
                              r"(?:creatures|permanents|merfolk) you control (?:with counters on them )?"
                              r"(?:(?:gain|have) (?:hexproof|indestructible)|phase out)\b|"
                              r"\bthose (?:creatures gain indestructible|permanents phase out)\b", re.M)
_COMMANDER_PROTECTION = re.compile(r"\btarget (?:creature|merfolk)(?: you control)? gains? (?:hexproof|indestructible)\b|"
                                   r"\bput a shield counter on (?:another )?target creature you control\b")
_INTERACTION = re.compile(r"\b(?:counter|destroy|exile|return|tap) (?:up to (?:one|two) )?target (?:non\w+ |an? )?"
                          r"(?:spell|activated or triggered ability|artifact|enchantment|creature|permanent)\b(?! (?:card|you control))|"
                          r"\bloses all abilities\b|\breturn each creature without a \+1/\+1 counter\b")
_TRIBAL_DRAW = re.compile(r"\b(?:merfolk|creature spells of the chosen type)\b[^.\n]{0,95}\b(?:draw|from the top of your library)\b|"
                          r"\btap three untapped merfolk you control: draw\b")

_NOTES = {
    "Early Merfolk": "Puts a Merfolk on the board before Hakbal's first combat.",
    "Merfolk tokens": "Adds more creatures that can explore with Hakbal.",
    "Explore payoff": "Benefits when your creatures explore or makes an explore happen twice.",
    "Extra explore": "Explores independently of Hakbal's combat trigger.",
    "Counters payoff": "Gets more value from +1/+1 counters already on creatures.",
    "Counter multiplier": "Places additional +1/+1 counters when the effect applies.",
    "Team access": "Can help the Merfolk get damage through after growing. Islandwalk needs a defending player to control an Island.",
    "Merfolk cards": "Uses the Merfolk already in your list to keep spells available or draw cards.",
    "Team protection": "Can preserve creatures or permanents through applicable removal.",
    "Team finish": "Turns a developed team into a stronger attack or removes blockers.",
}
_BONUSES = {
    "Merfolk creatures": .83, "Early Merfolk": .56, "Merfolk tokens": 1.24, "Repeatable Merfolk tokens": .61,
    "Explore payoff": 1.30, "Extra explore": .59, "Counters payoff": .83, "Counter support": .52,
    "Merfolk cards": 1.02, "Card advantage": .48, "Tribal anthem": .49, "Team access": .93,
    "Team finish": .87, "Island makers": .35, "Early ramp": .66, "Tribal ramp": .48,
    "Interaction": .65, "Team protection": .96, "Commander protection": .47, "Trigger doubling": 1.65,
    "Counter multiplier": .89, "Merfolk ward": .41,
}
_PRIORITIES = ((), ("Early Merfolk", "Merfolk tokens", "Explore payoff"), ("Early ramp", "Interaction", "Team access"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, mana, value, text = next(spell_modes(card))
    subtypes = card_faces(card)[0]["type_line"].partition(" — ")[2].split()
    creature = "Creature" in types
    merfolk = creature and ("Merfolk" in subtypes or "Changeling" in card.get("keywords", ()))
    roles = set(baseline.roles & {"Early ramp", "Mana acceleration", "Card advantage"})
    if re.search(r"\bdraw a card, then discard a card\b", text):
        roles.discard("Card advantage")
    if merfolk:
        roles.add("Merfolk creatures")
        if mana and value <= 3 and "{X}" not in mana:
            roles.add("Early Merfolk")
    if _TRIBAL_REDUCTION.search(text):
        roles.update(("Tribal ramp", "Mana acceleration"))
        if value <= 3:
            roles.add("Early ramp")
    if _LAND_RAMP.search(text) and (not creature or "enters" in text):
        roles.add("Mana acceleration")
        if value <= 3:
            roles.add("Early ramp")
    faces = card_faces(card)
    if (card.get("layout") == "transform" and len(faces) == 2
            and "if that creature has three or more +1/+1 counters on it, transform" in text
            and "gains flying and gets +X/+X" in faces[1].get("oracle_text", "")):
        roles.add("Counters payoff")
    for _, cost, mode_value, mode_text in spell_modes(card):
        if not cost:
            continue
        token_lines = [line for line in mode_text.splitlines() if _MERFOLK_TOKEN.search(line)
                       and not re.search(r"\b(?:opponent|controller|each player) (?:may )?creates?\b", line)]
        if token_lines:
            roles.add("Merfolk tokens")
            if any(re.search(r"\bwhenever\b|\bat the beginning\b|^\{[^:\n]+:", line) for line in token_lines):
                roles.add("Repeatable Merfolk tokens")
        if _EXPLORE_PAYOFF.search(mode_text):
            roles.add("Explore payoff")
        if any(_EXPLORE.search(line) and not _EXPLORE_PAYOFF.search(line) for line in mode_text.splitlines()):
            roles.add("Extra explore")
        if _COUNTER_AMPLIFIER.search(mode_text):
            roles.add("Counter multiplier")
        if _COUNTER_PAYOFF.search(mode_text):
            roles.add("Counters payoff")
        if _COUNTER_TEAM.search(mode_text) or re.search(r"\bproliferate\b", mode_text):
            roles.add("Counter support")
        if _TRIBAL_ANTHEM.search(mode_text):
            roles.add("Tribal anthem")
        if _TEAM_ACCESS.search(mode_text):
            roles.add("Team access")
            if "islandwalk" in mode_text:
                roles.add("Islandwalk anthem")
        if _FLOOD.search(mode_text):
            roles.add("Island makers")
        if _TEAM_FINISH.search(mode_text):
            roles.add("Team finish")
        if _TEAM_PROTECTION.search(mode_text):
            roles.add("Team protection")
        if _COMMANDER_PROTECTION.search(mode_text):
            roles.add("Commander protection")
        if re.search(r"\bother merfolk(?: creatures)? you control have ward\b", mode_text):
            roles.add("Merfolk ward")
        if mode_value <= 4 and _INTERACTION.search(mode_text):
            roles.add("Interaction")
        if _TRIBAL_DRAW.search(mode_text):
            roles.update(("Merfolk cards", "Card advantage"))
        if re.search(r"\bdraw a card for each creature you control\b|\bwhen [^.:\n]* enters, draw a card\.", mode_text):
            roles.add("Card advantage")
        if "triggered ability of another creature you control of the chosen type" in mode_text:
            roles.add("Trigger doubling")
    efficiency = -.17 * math.log1p(price_cents / 300) + .27 * merfolk + .24 * (merfolk and value <= 2)
    efficiency -= .22 * ("Counters payoff" in roles and not roles & {"Merfolk creatures", "Team access", "Team finish", "Team protection"})
    efficiency -= .60 * bool(re.search(r"a jace planeswalker|gains mountainwalk|you've sacrificed an artifact this turn", text))
    efficiency -= .47 * ("Defender" in card.get("keywords", ()))
    signals = tuple(role for role in _NOTES if role in roles)
    return replace(baseline, roles=frozenset(roles or {"Support"}), signals=signals, efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(value / (1 + .12 * coverage[role]) for role, value in _BONUSES.items() if role in spell.roles)
    return .58 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    board = roles["Merfolk creatures"] + 1.8 * roles["Merfolk tokens"]
    explore = roles["Extra explore"] + roles["Explore payoff"] + roles["Trigger doubling"]
    access = roles["Team access"] + .7 * roles["Team finish"] + .6 * roles["Merfolk cards"]
    return (1.25 * math.log1p(board * explore / 100) + 1.55 * math.log1p(board * access / 120)
            + .7 * math.log1p(roles["Island makers"] * roles["Islandwalk anthem"])
            + .9 * math.log1p(roles["Counters payoff"] * (1 + roles["Counter support"]) / 6))


def _policy(ramp):
    goals = {"Early ramp": ramp, "Early Merfolk": 20, "Merfolk creatures": 31, "Merfolk tokens": 3,
             "Explore payoff": 2, "Counters payoff": 3, "Counter multiplier": 1, "Team access": 2, "Merfolk cards": 3,
             "Card advantage": 6, "Interaction": 6, "Team protection": 2, "Team finish": 2}
    limits = {"Mana acceleration": ramp + 5, "Tribal ramp": 3, "Tribal anthem": 6}
    return ConstructionPolicy(goals, limits, classify_spell, _fit, _NOTES,
                              "The search pairs Merfolk density and exploration with ways to protect and finish with a marked board.")


def land_utility(card):
    text = _oracle(card).casefold()
    return (.80 * ("reveal a merfolk card from your hand" in text)
            + .80 * ("create" in text and "merfolk creature token" in text)
            + .62 * ("put a +1/+1 counter" in text or "proliferate" in text)
            + .55 * ("channel —" in text))


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(
        catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles, policy_for_ramp=_policy,
        priorities=_PRIORITIES, strategy_bonus=_strategy_bonus, tribe="Merfolk", land_utility=land_utility,
        utility_slots=1, bracket_plan=bracket_plan,
        extra_roles=("Repeatable Merfolk tokens", "Extra explore", "Island makers", "Islandwalk anthem", "Counter support"))


def game_plan(deck):
    return [
        {"title": "Build the board before Hakbal", "description": "Lead with cheap Merfolk or a Merfolk token engine and leave a route to both green and blue. Casting Hakbal before combat lets the whole Merfolk board explore that turn, including creatures that just entered."},
        {"title": "Order your explores", "description": "Resolve each creature's explore in the order you want. A land goes to hand. With a nonland, decide whether to keep it on top for the next Merfolk to explore or put it in the graveyard to see a new card. When Hakbal attacks, put a land from hand onto the battlefield or draw a card."},
        {"title": "Turn counters into damage", "description": "Spread counters across the team, protect it through removal, then use evasion or a team finish. Islandwalk only applies against a player who controls an Island. Keep some creatures in hand if opponents can clear the board."},
    ]
