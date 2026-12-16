"""Build a creature board for Spider-Man, Miles Morales to pump on entry and attack."""

from dataclasses import replace
import math
import re

from ..build_styles.deckbuilding import _commander_colors, _is_land, _oracle
from ..build_styles.sources import card_key
from .construction import ConstructionPolicy, ConstructionSearchError, _deck_result, _pick_spells, _spell, _usable_catalog
from .mana_plan import build_mana_base
from .refinement import _evaluate, _refine, land_allocation
from .yshtola import spell_modes


COMMANDER = "Spider-Man, Miles Morales"
COMMANDER_KEYS = (card_key(COMMANDER),)
COMMANDER_SLUG = "spider-man-miles-morales"
COHORT = "miles"
PROFILES = ((33, 10, .09), (34, 10, .08), (35, 10, .06), (36, 10, .06), (37, 10, .06), (38, 10, .06))
SUMMARY = "Build a board before the six-mana Miles Morales arrives, then grow the team with counters and trample on every attack."
MODEL_DESCRIPTION = (
    "The neural ranker learns card fit from Oracle text, card types, mana costs, and collected lists. "
    "The optimizer rewards early creatures, repeatable token makers, effects that multiply creature counters, "
    "and ways to keep the team attacking."
)

_CREATURE_TOKEN = re.compile(r"\bcreates?\b[^.\n]{0,130}\bcreature tokens?\b")
_MULTIPLE_BODIES = re.compile(r"\bcreates? (?:at least )?(?:two|three|four|five|[2-9]|x|that many)\b"
                              r"|\bcreates?[^.\n]{0,100}\bfor each\b")
_UNSUPPORTED_TOKENS = re.compile(r"\b(?:opponents? creates?|(?:its|that permanent's) controller creates?|"
                                 r"each player creates|where x is the number of (?:bobbleheads|shrines|gates))\b")
_LAND_RAMP = re.compile(r"\bsearch your library[^\n]{0,125}\b(?:land|forest) cards?[^\n]{0,105}\bonto the battlefield\b")
_MANA_TAP = re.compile(r"^\{t\}[^\n:]*: add (?![^\n]*spend this mana only)[^\n]+", re.M)
_LAND_AURA = re.compile(r"\bwhenever enchanted (?:forest|land) is tapped for mana\b[^.\n]+\badds?\b")
_CREATURE_DISCOUNT = re.compile(r"\bcreature spells you cast cost \{\d+\} less\b")
_RAMP_GATE = re.compile(r"only if you control|activate only if|enters tapped|\bmetalcraft\b|\bimprint\b|"
                        r"(?:spend|use) this mana only to cast (?!creature spells?\b)|discard a land card")
_TEAM_COUNTERS = re.compile(r"\bput\b[^.\n]{0,90}\+1/\+1 counters? on (?:each|all) (?:other )?"
                            r"(?:attacking |nontoken |green )?creatures? you control\b")
_COUNTER_MULTIPLY = re.compile(r"\bcounters? would be put on\b[^.\n]{0,60}\b(?:you|your team) controls?\b|"
                               r"\bwould put\b[^.\n]{0,30}\bcounters? on\b[^.\n]{0,62}\b(?:twice|plus one)\b|"
                               r"\bdouble the number of \+1/\+1 counters? on\b|"
                               r"\bproliferate\b")
_COUNTER_PAYOFF = re.compile(
    r"\bcreatures? you control (?:with|that ha(?:s|ve)) (?:an? |one or more )?\+1/\+1 counters?\b"
    r"|\bwhenever[^.\n]{0,48}\+1/\+1 counters? (?:are|is) put on[^.\n]{0,70}\byou control\b"
    r"|\bfor each creature you control with (?:an? )?\+1/\+1 counters?\b"
    r"|\bif this creature has (?:an? )?\+1/\+1 counter on it\b"
    r"|\beach creature you control with a counter on it has\b"
)
_WIDE_DRAW = re.compile(
    r"\bdraw (?:cards equal to the number of creatures|a card for each|a card if you control a creature)"
    r"|\bdraw cards equal to (?:the )?greatest power among[^.\n]{0,36}\bcreatures you control\b"
    r"|\bwhenever (?:a|one or more) creatures? you control deal(?:s)? combat damage[^.\n]{0,50}\bdraw a card\b"
    r"|\bwhenever (?:another |one or more |a )?(?:creatures?[^.\n]{0,28}enters?|creature token[^.\n]{0,25}enters?|"
    r"you cast a creature spell)[^.\n]{0,75}\b(?:you may )?draw a card\b"
)
_DRAW = re.compile(r"\bdraw (?:two|three|four|five|[2-9]|x|that many) cards\b|\bdraw cards? equal to\b|"
                   r"\bdraw a card for each\b")
_TRIBAL_DRAW = re.compile(r"\bcreature spell that has an adventure\b|\b(?:whenever|when) you cast a (?:human|elf|spider) spell\b")
_TEAM = r"(?:creatures|permanents) you control"
_PROTECT = re.compile(rf"\b(?:{_TEAM}|those creatures)\b[^.\n]{{0,95}}\b(?:gain(?:s)? |have )?"
                      r"(?:hexproof|indestructible|ward|phase out)\b|\bregenerate each creature you control\b")
_REENTRY = re.compile(r"\bexile\b[^.\n]{0,75}\b(?:target|each|any number of) (?:nontoken )?(?:creatures?|permanents?)"
                      r"[^.\n]{0,35}\byou control\b.*?(?:return|put)\b[^.\n]{0,70}\bto the battlefield", re.S)
_REMOVAL = re.compile(r"\b(?:destroy|exile) (?:up to (?:one|two) )?target\b[^.\n]{0,46}"
                      r"\b(?:artifact|enchantment|creature|permanent)\b(?!\s+you control)|"
                      r"\b(?:fights?|deals damage equal to (?:its|their) power to) (?:up to one )?target"
                      r" (?:creature(?: or planeswalker)?|planeswalker) (?:an opponent controls|you don.t control)\b|"
                      r"\bdestroys? all (?:artifacts|enchantments)\b")
_TEAM_FINISH = re.compile(
    r"\bcreatures you control (?:get|gain)\b[^.\n]{0,85}(?:\+(?:[3-9]|x)/\+|\bdouble strike|"
    r"can't be blocked by creatures with power)\b"
    r"|\b(?:double|triple) the power of each creature you control\b"
    r"|\bcreatures you control get \+(?:[2-9]\d*|x)/\+\w+[^.\n]{0,60}\bgain trample until end of turn\b"
)
_ACTIVATION = re.compile(r"^(?:[^.\n:]+ — )?(?:whenever|at the beginning|\{[^\n:]+:)", re.M)

_NOTES = {
    "Board ramp": "Gets Miles onto the battlefield earlier and gives his counters another creature to grow.",
    "Wide board": "Produces additional creatures that each gain a counter when Miles enters or attacks.",
    "Multiple bodies": "Puts several creatures onto the board for the next team-wide counter trigger.",
    "Counter multiplier": "Makes each team-wide counter trigger more valuable.",
    "Counter payoff": "Turns counters already on the team into cards, mana, or protection.",
    "Team protection": "Helps keep the creatures and counters on the battlefield through removal.",
    "Team finisher": "Converts the team’s accumulated power into a closing attack.",
    "Early ramp": "Helps reach six mana for Miles.",
    "Early bodies": "Puts a creature on the battlefield before Miles arrives.",
}
_BONUSES = {
    "Board ramp": 1.10, "Early ramp": .44, "Early bodies": .36, "Wide board": .82, "Repeatable bodies": .76,
    "Multiple bodies": 1.10, "Counter multiplier": 1.18, "Counter payoff": .77, "Team counters": .87,
    "Team protection": 1.0, "Board draw": 1.07, "Card advantage": .48, "Early answers": .66,
    "Team finisher": 1.14, "Re-entry": .35,
}
_PRIORITIES = ((), ("Wide board", "Counter multiplier", "Counter payoff"), ("Early ramp", "Early answers", "Team protection"))


def _role_lines(text):
    return [line for line in text.splitlines() if "you get an emblem" not in line]


def classify_spell(card, price_cents=0, *, unsupported_lines=None):
    """Evaluate cheap bodies, actual ramp, and support for the whole team."""
    baseline = _spell(card)
    front_types, front_cost, front_value, front_text = next(spell_modes(card))
    roles = set()
    for types, cost, value, text in spell_modes(card):
        live = _role_lines(text)
        if unsupported_lines is not None:
            live = [line for line in live if not unsupported_lines.search(line)]
        bodies = [line for line in live if _CREATURE_TOKEN.search(line) and not _UNSUPPORTED_TOKENS.search(line)]
        ramp = _LAND_RAMP.search(text) or _MANA_TAP.search(text) or _LAND_AURA.search(text) or _CREATURE_DISCOUNT.search(text)
        if ramp:
            roles.add("Mana acceleration")
        if ramp and cost and value <= 3 and not _RAMP_GATE.search(text):
            roles.add("Early ramp")
            if "Creature" in types or bodies:
                roles.add("Board ramp")
            if value <= 2:
                roles.add("Efficient ramp")
        if bodies:
            roles.add("Wide board")
            if any(_ACTIVATION.search(line) for line in bodies):
                roles.add("Repeatable bodies")
            if any(_MULTIPLE_BODIES.search(line) for line in bodies):
                roles.add("Multiple bodies")
        if "{X}" in cost:
            roles.add("Scaling cost")
        if cost and value <= 3 and "{X}" not in cost and ("Creature" in types or bodies):
            roles.add("Early bodies")
        if any(_TEAM_COUNTERS.search(line) for line in live):
            roles.add("Team counters")
        if any(_COUNTER_MULTIPLY.search(line) for line in live):
            roles.add("Counter multiplier")
        if any(_COUNTER_PAYOFF.search(line) for line in live):
            roles.add("Counter payoff")
        if any(_PROTECT.search(line) for line in live):
            roles.add("Team protection")
        if _REENTRY.search(text) and not re.search(r"mana value (?:[0-5]|less than 6)\b", text):
            roles.add("Re-entry")
        if any(_WIDE_DRAW.search(line) and not _TRIBAL_DRAW.search(line) for line in live):
            roles.update(("Board draw", "Card advantage"))
        if any(_DRAW.search(line) for line in live):
            roles.add("Card advantage")
        if value <= 4 and any(_REMOVAL.search(line) for line in live):
            roles.add("Early answers")
        if any(_TEAM_FINISH.search(line) for line in live):
            roles.add("Team finisher")

    efficiency = -.20 * math.log1p(price_cents / 300)
    efficiency += .36 * ("Efficient ramp" in roles) + .18 * ("Creature" in front_types)
    efficiency += .27 * ("Wide board" in roles and front_value <= 4)
    if re.search(r"put a -1/-1 counter on[^.\n]+: untap", front_text):
        efficiency -= .65
    if "Scaling cost" in roles and not roles & {"Multiple bodies", "Wide board", "Team counters", "Team finisher", "Team protection"}:
        efficiency -= .50
    if front_value >= 5 and not roles & {"Wide board", "Counter multiplier", "Counter payoff", "Team finisher", "Board draw"}:
        efficiency -= .62
    if not front_cost:
        efficiency -= .34
    signals = tuple(role for role in _NOTES if role in roles)
    return replace(baseline, roles=frozenset(roles or {"Support"}), signals=signals,
                   efficiency=efficiency, expensive=front_value >= 6)


def _strategy_bonus(roles):
    bodies = roles["Early bodies"] + 1.7 * roles["Wide board"] + roles["Repeatable bodies"]
    counters = roles["Counter multiplier"] + roles["Team counters"] + roles["Counter payoff"]
    payoff = roles["Team finisher"] + roles["Board draw"]
    return (1.50 * math.log1p(bodies * counters / 60) + .90 * math.log1p(bodies * payoff / 50)
            + .90 * math.log1p((roles["Team protection"] + .3 * roles["Re-entry"]) * bodies / 35))


def _fit(spell, score, roles, *, emphasis=1.0):
    fit = sum(weight / (1 + .12 * roles[role]) for role, weight in _BONUSES.items() if role in spell.roles)
    return .61 * score + spell.efficiency + emphasis * fit


def land_utility(card):
    text = _oracle(card).casefold()
    return (3.40 * ("proliferate" in text) + 1.55 * bool(_TEAM_COUNTERS.search(text))
            + 1.35 * bool(re.search(r"put (?:an? |one or more )?\+1/\+1 counters? on|\bgraft \d", text))
            + .87 * bool(_CREATURE_TOKEN.search(text))
            + .78 * bool(re.search(r"\bcast creature spells or activate abilities of creatures\b|hideaway", text))
            + .42 * bool(re.search(r"channel —", text)))


def build_candidates(catalog, rank, prices, *, profiles=None):
    colors, _ = _commander_colors(COMMANDER_KEYS, catalog)
    metadata = {key: card for key, card in _usable_catalog(catalog, colors).items() if key in prices}
    if COMMANDER_KEYS[0] not in metadata:
        raise ConstructionSearchError("Miles needs a legal stocked printing")
    spells = {key: classify_spell(card, prices[key]) for key, card in metadata.items()
              if key not in COMMANDER_KEYS and not _is_land(card)}
    if "forest" not in metadata:
        raise ConstructionSearchError("The price snapshot needs a stocked Forest")
    for land_count, ramp, curve_penalty in (PROFILES if profiles is None else profiles):
        goals = {"Early ramp": ramp, "Board ramp": 5, "Efficient ramp": 6, "Early bodies": 18, "Wide board": 12,
                 "Multiple bodies": 6, "Repeatable bodies": 4, "Counter multiplier": 4, "Counter payoff": 4,
                 "Team protection": 3, "Early answers": 6, "Board draw": 5, "Card advantage": 8, "Team finisher": 3}
        limits = {"Mana acceleration": ramp + 1, "Wide board": 20, "Early bodies": 30, "Scaling cost": 7}
        policy = ConstructionPolicy(goals, limits, classify_spell, _fit, _NOTES,
                                    "The search links creatures deployed before Miles to counter payoffs and team-wide attacks.")
        candidates = {key: replace(spell, efficiency=spell.efficiency - curve_penalty * max(0, metadata[key]["cmc"] - 4))
                      for key, spell in spells.items()}
        starts, failures = [], []
        for start in range(3):
            try:
                chosen = _pick_spells(candidates, rank, start, policy, spell_slots=99 - land_count, priority_roles=_PRIORITIES)
            except ConstructionSearchError as error:
                failures.append({"start": start + 1, "reason": str(error)})
            else:
                starts.append(_evaluate(chosen, candidates, rank, policy, strategy_bonus=_strategy_bonus))
        if not starts:
            print(f"{land_count} lands / {ramp} early ramp: {failures}", flush=True)
            continue
        best = max(starts, key=lambda row: row[0])
        improvements = 0
        for _ in range(3):
            revised = _refine(best, candidates, rank, policy, strategy_bonus=_strategy_bonus, extra_roles=("Team counters", "Board draw"))
            if revised is best:
                break
            best = revised
            improvements += 1
        fit, selected, scores, coverage = best
        core = sum(prices[key] for key in (*COMMANDER_KEYS, *selected))
        for ratio, pressure in ((.50, .34), (.80, .23), (1.05, .13)):
            budget = land_allocation(core, ratio, basic_floor=land_count * prices["forest"])
            lands, early, _ = build_mana_base(metadata, prices, colors, None, budget=budget, count=land_count,
                                               price_pressure=pressure, land_utility=land_utility, colorless_utility_slots=2)
            deck = _deck_result(metadata, COMMANDER_KEYS, lands, early, candidates, selected, scores, fit, coverage,
                                policy, 3, [round(row[0], 4) for row in starts], failures, improvements, colors)
            deck["construction"]["spell_role_counts"].update({role: coverage[role] for role in ("Team counters", "Board draw", "Re-entry")})
            deck["construction"]["land_allocation"] = {
                "share_of_nonland_price": ratio, "estimated_cents": budget, "nonland_estimated_cents": core,
            }
            yield deck


def game_plan(deck):
    names = {card["name"] for card in deck["cards"]}
    steps = [
        ("Build a board before Miles",
         "Play repeatable ramp and token makers early. Spread your power across several creatures so every Miles trigger has more creatures to grow.",
         ("Llanowar Elves", "Kazandu Tuskcaller", "Brightcap Badger // Fungus Frolic", "Tendershoot Dryad", "Nissa, Voice of Zendikar")),
        ("Cast Miles before combat",
         "His entry puts a +1/+1 counter on each other creature and gives those creatures trample for the turn. Attack with creatures already eligible to attack, then attack with Miles on later turns to grow the team again.",
         ("Kami of Whispered Hopes", "Kalonian Hydra", "Innkeeper's Talent", "Hardened Scales", "Branching Evolution")),
        ("Protect the counters and finish the attack",
         "Keep mana up for protection when you commit several creatures. Refill your hand from the creatures you’ve grown and time a team-wide pump for a decisive combat.",
         ("Inspiring Call", "Become the Avalanche", "Ohran Frostfang", "Armorcraft Judge", "Return of the Wildspeaker")),
    ]
    highlights = []
    for title, description, cards in steps:
        examples = [name for name in cards if name in names][:3]
        if examples:
            description += " Look for " + ", ".join(examples) + "."
        highlights.append({"title": title, "description": description})
    return highlights
