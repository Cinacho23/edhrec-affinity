"""Build a board that can put counters to work before and after a sacrifice."""

from dataclasses import replace
import math
import re

from ..build_styles.deckbuilding import _oracle
from ..build_styles.sources import card_key
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .yshtola import spell_modes


COMMANDER = "Yuna, Grand Summoner"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "yuna-grand-summoner"
COHORT = "yuna"
PROFILES = ((34, 10, .09), (35, 10, .08), (36, 9, .07), (37, 9, .06), (38, 8, .06))
SUMMARY = "Use Grand Summon to grow cast creatures. Let counter-bearing Sagas and creatures do their work, then move that investment onto surviving threats."
MODEL_DESCRIPTION = (
    "The neural ranker scores Oracle text, card types, mana costs, color identity, power, toughness, and collected decklists. "
    "The optimizer matches counters on actual permanents to graveyard transitions, extra Grand Summon activations, and recipients that can convert counters into cards, mana, or damage."
)

_SAGA_EXILE = re.compile(r"\bexile (?:this saga|this enchantment|this permanent|it), then return\b|\bexile (?:this saga|this enchantment)\b")
_COUNTER_MARK = re.compile(r"(?:^|\n)this (?:creature|permanent|artifact|enchantment) enters with\b[^.\n]{0,60}\bcounters? on it\b|"
                           r"\bput\b[^.\n]{0,42}\bcounters? on this (?:creature|permanent|artifact|enchantment)\b")
_PLUS_MARK = re.compile(r"\bput (?:a|one|two|three|x|that many) \+1/\+1 counters? on "
                        r"(?:it\b|(?:each (?:of up to \w+ )?)?(?:another )?(?:target )?(?:creatures?|permanents?)\b)|"
                        r"\b(?:other )?creature[s]? you control enters? with (?:an additional|a) \+1/\+1 counter\b")
_AMPLIFIER = re.compile(r"\bif one or more \+1/\+1 counters would be put on "
                        r"(?:(?:another |a )?(?:creatures?|permanents?)|an artifact or creature) you control\b")
_OUTLET = re.compile(r"(?:^|\n)(?:[^:\n]{0,45}, )?sacrifice (?:an? (?:artifact|enchantment|creature|permanent)|"
                     r"another (?:artifact|creature|permanent)|any number of (?:creatures|permanents)):")
_SELF_SAC = re.compile(r"\bsacrifice this (?:creature|permanent|artifact|enchantment)\b")
_UNTAP = re.compile(r"\buntap (?:up to one )?(?:another )?(?:target (?:legendary )?(?:creature|permanent)\b|enchanted creature\b|equipped creature\b)|"
                    r"\buntap (?:all|each) (?:other )?(?:creatures|permanents) you control\b")
_REPEAT_BUSINESS = re.compile(r"(?:^|\n)(?:\+1|[^:\n]{0,50}\{t\}[^:\n]{0,20}|return [^:\n]+):[^.\n]{0,65}\buntap\b")
_FREE_LOOP = re.compile(r"\{u\}: untap (?:enchanted creature|this creature)\b")
_ABILITY_HASTE = re.compile(r"\bactivate abilities of creatures you control as though those creatures had haste\b")
_COUNTER_VALUE = re.compile(r"\bwhen(?:ever)? (?:one or more |a )?\+1/\+1 counters? (?:is|are) put on (?:this creature|a creature you control)\b|"
                            r"\bfor each creature you control with a \+1/\+1 counter\b|"
                            r"\bif this creature has a \+1/\+1 counter on it\b")
_COUNTER_ACCESS = re.compile(r"\b(?:creatures? you control with (?:one or more|a) \+1/\+1 counters? on (?:them|it))[^.\n]{0,55}"
                             r"(?:have|has|gain) (?:flying|trample|lifelink|hexproof|indestructible|unblockable)\b|"
                             r"\bcreatures with power less than this creature's power can't block creatures you control\b")
_DEPARTURE = re.compile(r"\bwhenever (?:a|another) (?:creature|permanent) you control leaves the battlefield, if it had counters on it\b")
_SAVE_COUNTERS = re.compile(r"\b(?:put those counters on|move any number of counters from)\b")
_SAGA_CONTROL = re.compile(r"\bsagas you control have read ahead|\bput a lore counter on each saga you control|"
                           r"\breturn target saga card from your graveyard to your hand\b|"
                           r"\bremove a counter from a permanent you control:")
_INTERACTION = re.compile(r"\b(?:counter|destroy|exile|return) (?:up to (?:one|two) )?target (?:non\w+ |tapped )?"
                          r"(?:spell|artifact|enchantment|creature|permanent)\b(?! (?:card|you control))|"
                          r"\btarget creature an opponent controls\b|\bloses all abilities\b")
_PROTECTION = re.compile(r"(?:^|[.,:—]\s*|\ball )(?:creatures|permanents) you control (?:with counters on them )?"
                         r"(?:(?:gain|have) (?:hexproof|indestructible)|phase out)\b|"
                         r"\bthose (?:creatures gain indestructible|permanents phase out)\b", re.M)
_COMMANDER_PROTECTION = re.compile(r"\btarget (?:creature|permanent)(?: you control)? gains?\b[^.\n]{0,45}\b(?:hexproof|indestructible)\b|"
                                   r"\bput a shield counter on (?:another )?target creature you control\b")
_ATTRITION_DRAW = re.compile(r"\b(?:draw cards equal to|draw a card for each|draw two cards)\b(?!, then discard)|"
                             r"\bdraw a card\b[^.\n]{0,75}\b\+1/\+1 counters?\b")
_EVADE = {"Flying", "Trample", "Menace", "Shadow", "Lifelink", "Double strike"}

_NOTES = {
    "Sacrificing Saga": "Accumulates lore counters and can go to the graveyard after its final chapter.",
    "Counter donor": "Can carry counters before going to the graveyard. Yuna needs to see it leave.",
    "Sacrifice outlet": "Can send one of your eligible permanents to the graveyard while Yuna and a recipient are available.",
    "Yuna untap": "Can ready Yuna for another Grand Summon before the next creature spell.",
    "Ability haste": "Can give Yuna access to Grand Summon on the turn she enters.",
    "Counter multiplier": "Increases the number of +1/+1 counters placed on eligible permanents.",
    "Counter preservation": "Can preserve counters from eligible departing permanents. Check what types of permanents it can see.",
    "Departure payoff": "Benefits from a permanent with counters leaving the battlefield.",
    "Counter payoff": "Can turn placed counters into cards, mana, protection, or another payoff.",
    "Team access": "Helps marked creatures attack through a board or survive removal.",
    "Counter recipient": "Can carry counters into combat using its built-in keywords.",
    "Saga timing": "Can choose when a Saga reaches a chapter or recover a Saga to cast again.",
}
_BONUSES = {
    "Early ramp": .75, "Early creature": .32, "Sacrificing Saga": 1.25, "Saga creature": .50,
    "Counter donor": .59, "Self-sacrificing donor": .88, "Sacrifice outlet": .79,
    "Yuna untap": .89, "Repeatable Yuna untap": .56, "Ability haste": .97, "Saga timing": 1.10,
    "Counter placement": .58, "Counter multiplier": .92, "Counter preservation": 1.09, "Departure payoff": .61,
    "Counter payoff": 1.10, "Counter recipient": .61, "Team access": .98,
    "Card advantage": .57, "Interaction": .82, "Team protection": .97, "Commander protection": .76,
}
_PRIORITIES = ((), ("Sacrificing Saga", "Yuna untap", "Counter payoff"), ("Early ramp", "Interaction", "Counter preservation"))


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    types, mana, value, text = next(spell_modes(card))
    keywords = set(card.get("keywords", ()))
    creature = "Creature" in types
    roles = set(baseline.roles & {"Early ramp", "Mana acceleration", "Card advantage"})
    if "Early ramp" in roles and not re.search(r"\{t\}[^:\n]*: add |search your library[^.\n]*onto the battlefield", text):
        roles.discard("Early ramp")
    if re.search(r"\bdraw a card, then discard a card\b", text):
        roles.discard("Card advantage")
    if creature and mana and value <= 3 and "{X}" not in mana:
        roles.add("Early creature")
    if creature and (keywords & _EVADE or "this creature can't be blocked" in text) and value <= 5:
        roles.add("Counter recipient")
    if "Saga" in card["type_line"].split(" // ", 1)[0].split() and not _SAGA_EXILE.search(text):
        roles.update(("Sacrificing Saga", "Counter donor"))
        if creature:
            roles.add("Saga creature")
    name = card["name"].casefold().replace("’", "'").split(" // ", 1)[0]
    named_entry = re.search(r"(?:^|\n)" + re.escape(name) + r" enters with\b[^.\n]{0,60}\bcounters? on it\b", text)
    if ((_COUNTER_MARK.search(text) or named_entry) and not re.search(r"from your hand|enters with no|removes? all counters", text)
            or keywords & {"Adapt", "Evolve", "Modular", "Outlast", "Graft"} or re.search(r"\bfabricate \d+\b", text)):
        roles.add("Counter donor")
    if "Counter donor" in roles and _SELF_SAC.search(text):
        roles.add("Self-sacrificing donor")
    for _, cost, mode_value, mode_text in spell_modes(card):
        if not cost:
            continue
        if _OUTLET.search(mode_text):
            roles.add("Sacrifice outlet")
        if _FREE_LOOP.search(mode_text):
            roles.add("Unbounded untap")
        elif any(_UNTAP.search(line) and not re.search(r"target [^.:\n]{0,45} an opponent controls|you don't control|"
                 r"target noncreature permanent|target nonlegendary creature|crew|mount|untap step|"
                 r"target creature with (?:a|one or more) \+1/\+1 counters?", line)
                 for line in mode_text.splitlines()):
            roles.add("Yuna untap")
            if _REPEAT_BUSINESS.search(mode_text):
                roles.add("Repeatable Yuna untap")
        if _ABILITY_HASTE.search(mode_text):
            roles.add("Ability haste")
        if _PLUS_MARK.search(mode_text) or re.search(r"\bproliferate\b", mode_text):
            roles.add("Counter placement")
        if _AMPLIFIER.search(mode_text):
            roles.add("Counter multiplier")
        if _COUNTER_VALUE.search(mode_text) or "remove a +1/+1 counter from this creature: it deals" in mode_text:
            roles.add("Counter payoff")
        if _COUNTER_ACCESS.search(mode_text):
            roles.update(("Team access", "Counter payoff"))
        if _DEPARTURE.search(mode_text):
            roles.add("Departure payoff")
        if _SAVE_COUNTERS.search(mode_text):
            roles.add("Counter preservation")
        if _SAGA_CONTROL.search(mode_text):
            roles.add("Saga timing")
        if mode_value <= 4 and _INTERACTION.search(mode_text):
            roles.add("Interaction")
        if _PROTECTION.search(mode_text):
            roles.add("Team protection")
        if _COMMANDER_PROTECTION.search(mode_text):
            roles.add("Commander protection")
        if _ATTRITION_DRAW.search(mode_text):
            roles.add("Card advantage")
    efficiency = -.18 * math.log1p(price_cents / 300) + .21 * creature
    efficiency += .27 * ("Counter recipient" in roles and value <= 3)
    efficiency += .26 * ("Early ramp" in roles and creature)
    efficiency -= .95 * ("Unbounded untap" in roles) + .23 * (value >= 6)
    signals = tuple(role for role in _NOTES if role in roles)
    return replace(baseline, roles=frozenset(roles or {"Support"}), signals=signals, efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(value / (1 + .12 * coverage[role]) for role, value in _BONUSES.items() if role in spell.roles)
    return .60 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    donors = roles["Counter donor"] + roles["Sacrificing Saga"] + .5 * roles["Counter placement"]
    transitions = roles["Sacrifice outlet"] + .65 * roles["Sacrificing Saga"] + roles["Self-sacrificing donor"]
    receivers = roles["Counter recipient"] + roles["Counter payoff"] + roles["Team access"]
    return (1.65 * math.log1p(donors * transitions / 95) + 1.55 * math.log1p(transitions * receivers / 90)
            + 1.30 * math.log1p((roles["Early creature"] + roles["Saga creature"] + receivers) * roles["Yuna untap"] / 95))


def _policy(ramp):
    goals = {"Early ramp": ramp, "Early creature": 15, "Sacrificing Saga": 7, "Counter donor": 15,
             "Sacrifice outlet": 3, "Yuna untap": 3, "Counter recipient": 5, "Counter payoff": 5, "Counter preservation": 1,
             "Card advantage": 7, "Interaction": 6, "Commander protection": 2, "Team protection": 2}
    limits = {"Mana acceleration": ramp + 5, "Counter multiplier": 5, "Yuna untap": 7}
    return ConstructionPolicy(goals, limits, classify_spell, _fit, _NOTES,
                              "The search rewards native counter reserves, ways to sacrifice them, and productive places to put the recovered counters.")


def land_utility(card):
    text = _oracle(card).casefold()
    return (2.55 * bool(re.search(r"\{t\}, sacrifice a creature:", text))
            + .75 * bool(re.search(r"\bproliferate\b|\bput a \+1/\+1 counter on target creature\b", text))
            + .55 * ("channel —" in text))


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(
        catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles, policy_for_ramp=_policy,
        priorities=_PRIORITIES, strategy_bonus=_strategy_bonus, land_utility=land_utility, utility_slots=2, bracket_plan=bracket_plan,
        extra_roles=("Saga creature", "Self-sacrificing donor", "Counter placement", "Counter preservation",
                     "Repeatable Yuna untap", "Ability haste", "Team access", "Saga timing"))


def game_plan(deck):
    return [
        {"title": "Set up Grand Summon", "description": "Open with fixing and a creature that will be useful with extra counters. Tap Yuna for mana before casting the creature you want to grow. If you can untap Yuna, activate again before the cast to stack the extra counters."},
        {"title": "Keep a recipient ready", "description": "Develop Sagas and creatures that carry counters, and leave another creature on the battlefield to receive them. Yuna counts lore and other counters when a permanent goes to your graveyard. Plan the order of sacrifices or Saga chapters so the creature you want to grow is still available."},
        {"title": "Win with the counters you saved", "description": "Move counters to a creature that converts them into cards, mana, or combat damage. Preserve a mana source and a threat through removal where possible. A whole-board wipe may leave Yuna with no surviving creature to receive the counters."},
    ]
