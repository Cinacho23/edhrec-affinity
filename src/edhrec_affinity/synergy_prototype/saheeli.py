"""Construct Saheeli decks around energy and useful temporary copies."""

from dataclasses import replace
import math
import re

from ..build_styles.sources import card_key
from .catalog import card_faces
from .construction import ConstructionPolicy, _spell
from .curated import build_solo_candidates
from .yshtola import _mana_value, spell_modes


COMMANDER = "Saheeli, Radiant Creator"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "saheeli-radiant-creator"
COHORT = "saheeli"
PROFILES = ((34, 10, .08), (35, 9, .07), (36, 9, .06), (37, 8, .06), (38, 8, .05))
SUMMARY = (
    "Bank energy while you fix your mana. Cast Saheeli, then spend three energy at combat to turn a permanent's "
    "entry, attack, or death abilities into cards, a wider board, or damage."
)
MODEL_DESCRIPTION = (
    "The neural ranker scores Oracle text, types, mana costs, color identity, power, and toughness. "
    "The construction search pairs energy sources and qualifying casts with permanents that reward a short-lived copy."
)

_PERMANENT = {"Artifact", "Creature", "Enchantment", "Planeswalker", "Battle"}
_ENERGY = re.compile(r"\bget (?:(?:an amount of|that many|x) )?((?:\{e\})+)")
_MULTIPLY_ENERGY = re.compile(r"\bif you would get one or more \{e\}[^.\n]*\binstead\b")
_PAID_ENERGY = re.compile(r"^([^:\n]+): [^.\n]*\bget (?:\{e\}|x \{e\})", re.MULTILINE)
_ENERGY_PAYOFF = re.compile(r"\bwhenever (?:you get (?:one or more )?\{e\}|you get or pay [^.\n]+\{e\})")
_LAND_RAMP = re.compile(r"\bsearch your library[^.\n]{0,90}\b(?:land|forest) cards?\b[^.\n]{0,80}\bonto the battlefield\b")
_TREASURE = re.compile(r"\bcreate (?:a|one|two|three|four|five|x|that many) treasure tokens?\b")
_ARTIFACT_TOKEN = re.compile(
    r"\bcreate\b[^.\n]{0,160}\b(?:artifact(?: creature)?|treasure|clue|food|map|powerstone) tokens?\b"
    r"|\b(?:investigate|incubate [1-9x])\b"
)
_ARTIFACT_PAYOFF = re.compile(
    r"\bwhenever (?:you cast an artifact spell|(?:an?|another|one or more) artifacts?(?: or artificers?)? "
    r"(?:you control )?(?:enters?|leaves?|is put into|are put into))\b"
    r"|\bfor each (?:other )?artifact(?: creature)? you control\b"
    r"|\b(?:affinity for artifacts|improvise|metalcraft)\b"
)
_BOARD_PRESSURE = re.compile(
    r"\b(?:deals? (?:[1-9]|x|that much) damage to each (?:other )?opponent|"
    r"(?:each opponent|opponents?) loses? (?:[1-9]|x|that much) life)\b"
    r"|\b(?:creatures|artifact creatures) you control[^.\n]{0,55}(?:(?:gain|have) trample|get \+[3-9x])\b"
    r"|\b(?:noncreature artifacts|artifacts|each (?:noncreature )?artifact) you control "
    r"(?:become|becomes)[^.\n]{0,65}\bcreatures?\b"
)
_CLOSER = re.compile(
    r"\b(?:creates?|create) (?:three|four|five|[3-5]) [^.\n]{0,70}\bartifact creature tokens?\b"
    r"|\bcreate a 3/3 [^.\n]{0,95}\b(?:token with [^.,\n]+ and a 3/3|, a 3/3)\b"
    r"|\b(?:noncreature artifacts|each noncreature artifact) you control becomes? [^.\n]*\b[3-6]/[3-6]\b"
    r"|\b(?:creatures|artifact creatures) you control get \+(?:[3-9]|x)/\+(?:[0-9]|x)[^.\n]*\btrample\b"
    r"|\bfor each artifact you control\b[^.\n]*\btoken\b"
)
_INTERACTION = re.compile(
    r"\b(?:counter|destroy|exile|return) (?:up to \w+ )?(?:another )?target (?:non\w+ |an? )?"
    r"(?:spell|ability|artifact|enchantment|creature|permanent|planeswalker)\b(?! (?:card|you control|spell you control))"
    r"|\b(?:damage to|gets? -\d+/-\d+) [^.\n]{0,12}target (?:creature|planeswalker)\b"
    r"|\b(?:destroy|exile|return) (?:all|each) (?:other |nonland |attacking )?"
    r"(?:creatures|artifacts|enchantments|permanents)\b(?! (?:named|you control)\b)"
)
_SWEEPER = re.compile(
    r"\b(?:destroy|exile|return) (?:all|each) (?:other |nonland |attacking )?"
    r"(?:creatures|artifacts|permanents)\b(?! (?:named|you control)\b)"
    r"|\bdeals? (?:[2-9]\d*|1\d+|x) damage to (?:each|all) (?:other )?creatures?\b(?! you control\b)"
)
_PROTECTION = re.compile(
    r"\b(?:target (?:creature|permanent)(?: you control)?|creatures you control|permanents you control) "
    r"(?:(?:gains?|have) (?:hexproof|indestructible)|phases? out)\b"
    r"|\bequipped creature has [^.\n]{0,28}(?:hexproof|shroud)\b"
)
_EVASION = re.compile(
    r"\b(?:target creature|target attacking creature|creatures you control) "
    r"(?:can't be blocked|(?:gains?|have) trample)\b"
)
_COPY_BONUS = re.compile(
    r"\bdraws? (?:[1-9]|a|one|two|three|four|that many) cards?\b"
    r"|\bcreate\b[^.\n]{0,150}\btokens?\b"
    r"|\b(?:destroy|exile|return) (?:up to \w+ )?target\b"
    r"|\b(?:deals? [^.\n]{0,50}damage to|search your library for|put [^.\n]{0,50}onto the battlefield)\b"
)
_COPY_ABILITY = re.compile(r"\bcopy target (?:activated or |[^.]*(?:,| or) )?triggered ability\b")

_NOTES = {
    "Energy casts": "Casting this artifact or Artificer spell gives one energy while Saheeli is on the battlefield.",
    "Early energy": "Can build energy before Saheeli costs four mana to cast.",
    "Energy engine": "Can generate energy on multiple turns as its trigger or activation allows.",
    "Energy multiplier": "Increases energy you would receive from an effect.",
    "Energy payoff": "Rewards gaining energy without requiring another payment of energy.",
    "Copy target": "A Saheeli copy can use a relevant arrival, attack, or departure effect while it exists.",
    "Copy refund": "Copying this permanent can earn energy back through its own entry trigger.",
    "Artifact tokens": "Produces artifact tokens that can fuel effects keyed to artifacts on the battlefield.",
    "Artifact payoff": "Rewards artifact spells, a wide artifact board, or certain artifact entries or departures.",
    "Entry multiplier": "Adds another instance of some abilities triggered by a permanent entering.",
    "Copy support": "Can copy Saheeli's targeted trigger after the three energy has been paid.",
    "Pressure": "Adds reach from artifact entries or helps a wide board deal combat damage.",
    "Combat access": "Can get an attacker through blockers when its costs and targeting conditions are met.",
    "Finisher": "Can convert a large artifact board or a single high-impact copy into substantial pressure.",
    "Commander protection": "Can keep Saheeli on the battlefield against some removal.",
}
_BONUSES = {
    "Energy casts": .72, "Early energy": 1.06, "Energy generation": .35, "Energy engine": .76,
    "Energy multiplier": 1.04, "Energy payoff": .87, "Copy target": .72, "Cheap copy target": .43, "Copy refund": .49,
    "Artifact tokens": .68, "Artifact payoff": .62, "Entry multiplier": .93, "Copy support": .83,
    "Pressure": .78, "Finisher": .95, "Early ramp": .72,
    "Combat access": .59, "Card advantage": .63, "Interaction": .62, "Commander protection": .81, "Sweepers": .47,
}
_PRIORITIES = ((), ("Early energy", "Energy engine", "Copy target"), ("Early ramp", "Interaction", "Artifact tokens"))


def _energy_roles(text, value):
    roles = set()
    for line in text.splitlines():
        match = _ENERGY.search(line)
        if not match or _MULTIPLY_ENERGY.search(line) or _ENERGY_PAYOFF.search(line):
            continue
        if re.search(r"\bopponent gets?\b|\bif you can't\b", line):
            continue
        if _PAID_ENERGY.search(line) and not line.startswith("{t}:"):
            continue
        roles.add("Energy generation")
        if re.search(r"\b(?:whenever|at the beginning)\b", line) or line.startswith("{t}:"):
            roles.add("Energy engine")
        if value <= 3 and (match[1].count("{e}") >= 2 or "whenever a land you control enters" in line
                           or "whenever a creature you control enters" in line):
            roles.add("Early energy")
    if _MULTIPLY_ENERGY.search(text):
        roles.add("Energy multiplier")
    return roles


def _copy_roles(types, name, value, text, mana):
    if not (types & _PERMANENT) or "Legendary" in types:
        return set()
    self_reference = rf"(?:this (?:artifact|creature|enchantment|vehicle|battle|permanent|equipment)|{re.escape(name)})"
    event = re.compile(rf"\b(?:when|whenever) {self_reference} (?:enters|attacks|dies|leaves|is put into a graveyard)\b")
    roles = set()
    for ability in text.splitlines():
        line = ability.split(" then if you cast", 1)[0]
        trigger = event.search(line)
        if not trigger or "if you cast" in line or "if it was cast" in line:
            continue
        if "{X}" in mana and (
            re.search(r"\b(?:x|the mana spent to cast)\b", line)
            or ("enters with x" in text and re.search(r"\bfor each [^.\n]+ counter on this\b", line))
        ):
            continue
        grant = _ENERGY.search(line)
        if grant and "if you can't" in line:
            grant = None
        if _COPY_BONUS.search(line) or grant:
            roles.add("Copy target")
            if value <= 3:
                roles.add("Cheap copy target")
        if grant and " enters" in trigger[0]:
            roles.add("Copy refund")
    return roles


def _ramp_roles(baseline, types, text, value):
    immediate = [line for line in text.splitlines() if not types & _PERMANENT or re.match(r"when [^,.:]+ enters", line)]
    if any(_LAND_RAMP.search(line) or (_TREASURE.search(line) and "opponent creates" not in line) for line in immediate):
        return {"Mana acceleration", "Early ramp"} if value <= 3 else {"Mana acceleration"}
    # Delayed Treasures and mana filters do not accelerate the first commander cast.
    repeatable = re.search(r"(?m)^\{t\}(?:, pay (?:1 life|\{e\}))?: add ", text)
    net_mana = re.search(r"(?m)^\{1\}, \{t\}: add \{[wubrgc]\}\{[wubrgc]\}", text)
    pay_energy = repeatable and "{e}" in repeatable[0] and "when this creature enters, you get {e}{e}" not in text
    if (net_mana or repeatable and not pay_energy) and types & _PERMANENT and "spend this mana only" not in text:
        return {"Mana acceleration", "Early ramp"} if value <= 3 else {"Mana acceleration"}
    return baseline.roles & {"Mana acceleration"} if not _TREASURE.search(text) else set()


def _interaction_roles(text, value):
    roles = set()
    for ability in text.splitlines():
        if "if you lose the flip" in ability:
            continue
        cost, separator, _ = ability.partition(":")
        activation_mana = _mana_value(cost.upper()) if separator and cost.startswith("{") else 0
        if _SWEEPER.search(ability) and activation_mana <= 3:
            roles.add("Sweepers")
        if value <= 4 and activation_mana <= 3 and (_INTERACTION.search(ability) or re.search(
            r"\bchoose target (?:creature or planeswalker\b[^\n]*\bdamage to that permanent|"
            r"spell\b[^\n]*\bcounter that spell)\b", ability
        )):
            roles.add("Interaction")
    if re.search(r"(?m)^overload \{", text) and re.search(
        r"\b(?:destroy target creature|(?:destroy target artifact|exile target creature|"
        r"return target nonland permanent) you don't control)\b", text
    ):
        roles.add("Sweepers")
    return roles


def classify_spell(card, price_cents=0):
    baseline = _spell(card)
    roles = set(baseline.roles & {"Card advantage"})
    modes = tuple(spell_modes(card))
    faces = card_faces(card)
    name = card["name"].split(" // ", 1)[0].casefold().replace("’", "'")
    for face, (types, cost, value, text) in zip(faces, modes):
        if not cost or "Land" in types:
            continue
        subtype = face["type_line"].partition(" — ")[2].split()
        if "Artifact" in types or "Artificer" in subtype or "changeling" in text.splitlines():
            roles.add("Energy casts")
        roles.update(_energy_roles(text, value))
        roles.update(_copy_roles(types, name, value, text, cost))
        roles.update(_ramp_roles(baseline, types, text, value))
        if _ARTIFACT_TOKEN.search(text) and not re.search(r"\b(?:opponent|controller|each player) creates?\b", text):
            roles.add("Artifact tokens")
        if any(_ARTIFACT_PAYOFF.search(line) and "untap this artifact" not in line for line in text.splitlines()):
            roles.add("Artifact payoff")
        if _ENERGY_PAYOFF.search(text):
            roles.add("Energy payoff")
        if re.search(r"\bif (?:an artifact or (?:a )?creature|a permanent) entering [^.\n]+triggers an additional time\b", text):
            roles.add("Entry multiplier")
        if _COPY_ABILITY.search(text) and "from an artifact source" not in text and "from a colorless source" not in text:
            roles.add("Copy support")
        if _BOARD_PRESSURE.search(text):
            roles.add("Pressure")
        if value >= 4 and "choose one at random" not in text and any(
            _CLOSER.search(line) and "opponent controls causes you to discard" not in line for line in text.splitlines()
        ):
            roles.add("Finisher")
        roles.update(_interaction_roles(text, value))
        if _PROTECTION.search(text):
            roles.add("Commander protection")
        if _EVASION.search(text):
            roles.add("Combat access")
        if re.search(r"\bdraw (?:a|one|two|three|four|that many) cards?\b", text):
            roles.add("Card advantage")
    _, _, value, front_text = modes[0]
    if "draw a card, then discard a card" in front_text:
        roles.discard("Card advantage")
    efficiency = -.15 * math.log1p(price_cents / 300) + .17 * ("Energy casts" in roles and value <= 2)
    if not roles & {"Energy generation", "Energy multiplier", "Energy payoff"} and re.search(r"\bpay [^.\n]{0,28}\{e\}", front_text):
        efficiency -= .38
    if "defender" in front_text.splitlines():
        efficiency -= .25
    if "attacking player gains control of this artifact" in front_text:
        efficiency -= .65
    return replace(baseline, roles=frozenset(roles or {"Support"}),
                   signals=tuple(role for role in _NOTES if role in roles), efficiency=efficiency)


def _fit(spell, score, coverage, *, emphasis=1.0):
    mechanics = sum(weight / (1 + .12 * coverage[role]) for role, weight in _BONUSES.items() if role in spell.roles)
    return .58 * score + spell.efficiency + emphasis * mechanics


def _strategy_bonus(roles):
    fuel = roles["Early energy"] + 1.5 * roles["Energy engine"] + 2 * roles["Energy multiplier"]
    targets = roles["Copy target"] + .8 * roles["Cheap copy target"] + 1.5 * (roles["Entry multiplier"] + roles["Copy support"])
    artifact_supply = roles["Energy casts"] + 1.4 * roles["Artifact tokens"]
    return (1.4 * math.log1p(fuel * targets / 120)
            + .65 * math.log1p(fuel * roles["Energy payoff"] / 30)
            + 1.1 * math.log1p(artifact_supply * (roles["Artifact payoff"] + roles["Pressure"] + 2 * roles["Finisher"]) / 170))


def _policy(ramp):
    goals = {"Early ramp": ramp, "Early energy": 10, "Energy engine": 4, "Energy casts": 25,
             "Cheap copy target": 5, "Copy target": 12, "Artifact tokens": 5, "Artifact payoff": 4,
             "Card advantage": 8, "Interaction": 7, "Commander protection": 2, "Sweepers": 2, "Pressure": 3,
             "Finisher": 3, "Copy support": 1}
    return ConstructionPolicy(goals, {"Mana acceleration": ramp + 5}, classify_spell, _fit, _NOTES,
                              "The fit score combines neural rank, energy generation, and outcomes from temporary copies.")


def land_utility(card):
    types, _, _ = card["type_line"].partition(" — ")
    if card["name"] == "Aether Hub":
        return 1.05
    return .45 if "Artifact" in types.split() else 0.0


def build_candidates(catalog, rank, prices, *, profiles=PROFILES, bracket_plan=None):
    return build_solo_candidates(
        catalog, rank, prices, commander=COMMANDER_KEYS, profiles=profiles, policy_for_ramp=_policy,
        priorities=_PRIORITIES, strategy_bonus=_strategy_bonus, extra_roles=_NOTES,
        land_utility=land_utility, utility_slots=1, bracket_plan=bracket_plan,
    )


def game_plan(deck):
    return [
        {"title": "Bank energy before combat",
         "description": "Set up all three colors and keep three energy available as you enter combat. Once Saheeli is in play, casting an artifact or Artificer gives one more energy. Saving that energy matters when a mana source or removal spell asks for the same counters."},
        {"title": "Copy a permanent that does its job immediately",
         "description": "Pay three energy at the beginning of combat, then target a permanent you control. Look for entry triggers that draw cards or make lasting tokens and attack abilities the hasty 5/5 can use. Its sacrifice at the next end step can earn a final death or leaves-the-battlefield trigger."},
        {"title": "Convert the artifacts into damage",
         "description": "Keep the extra bodies and use artifact-entry damage or a later wide attack to close. Preserve Saheeli and at least one worthwhile copy target when choosing which resources to commit."},
    ]
