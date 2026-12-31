"""Compare opening mana for casting a commander using the exact deck list."""

import argparse
from collections import Counter
from dataclasses import dataclass, replace
from itertools import permutations
import json
from pathlib import Path
import random
import re

from ..build_styles.deckbuilding import _is_land, _land_information, _oracle
from ..build_styles.sources import card_key
from . import brass, hakbal, lathril, miles, pantlaza, raffine, rog_silas, saheeli, shilgengar, sita, slimefoot, yshtola, yuna
from .catalog import card_faces, load_catalog
from .mana_plan import land_option
from .yshtola import _mana_value


@dataclass(frozen=True)
class Land:
    colors: frozenset
    restricted: bool
    types: frozenset
    basic: bool
    entry: str
    required_types: frozenset
    fetch_basic: bool
    fetch: bool
    fetch_tapped: bool
    choose_color: bool
    creature_burst: bool


@dataclass(frozen=True)
class Ramp:
    cost: int
    pips: tuple
    colors: frozenset
    restricted: bool
    taps: int
    discount: int
    fetch_basic: bool
    fetch_types: frozenset
    untap_forest: bool = False
    first_level: bool = False
    land_look: int = 0


def _land(card, text, colors, creature_type):
    option = land_option(card, colors, creature_type)
    info = _land_information(card)
    entry = "untapped"
    required = frozenset()
    if "a land an opponent controls could produce" in text:
        entry = "orchard"
    elif "first, second, or third turn" in text:
        entry = "first-three-turns"
    elif "two or fewer other lands" in text:
        entry = "fast"
    elif "two or more other lands" in text:
        entry = "slow"
    elif "two or more basic lands" in text:
        entry = "battle"
    elif match := re.search(r"unless you control (?:a |an )?(forest|mountain|plains|swamp|island) or (?:a |an )?(forest|mountain|plains|swamp|island)", text):
        entry, required = "check", frozenset(match.groups())
    elif "enters tapped unless you control a forest." in text:
        entry, required = "check", frozenset({"forest"})
    elif "enters tapped" in text and "pay 2 life" not in text and "two or more opponents" not in text:
        entry = "tapped"
    return Land(option.colors, option.restricted, option.types,
                card["type_line"].startswith("Basic Land"), entry,
                frozenset(info["search_types"]) if option.fetch else required, info["basic_fetch"],
                option.fetch, "onto the battlefield tapped" in text, card.get("layout") == "modal_dfc",
                "{2}{g}{g}, {t}: add six {g}." in text and "spend this mana only to cast creature spells" in text)


def _ramp(card, text, roles, identity, *, free_commander_colors=frozenset(), creature_type=None):
    if "Early ramp" not in roles:
        return None
    front = card_faces(card)[0]
    pips = tuple(frozenset(pip.split("/")) & identity for pip in re.findall(r"\{([^}]+)\}", front["mana_cost"])
                 if any(color in pip for color in identity))
    permanent = bool(re.search(r"\b(?:Artifact|Creature|Enchantment)\b", front["type_line"].split("—", 1)[0]))
    reduction = re.search(r"(?:creature|dinosaur) spells (?:you cast )?costs? \{(\d+)\} less", text)
    if creature_type and "Tribal ramp" in roles:
        reduction = re.search(r"(?:of the chosen type|" + re.escape(creature_type.casefold()) +
                              r" spells(?: and \w+ spells)?)(?: you cast)? costs? \{(\d+)\} less", text)
    land_search = re.search(r"search your library\b[^.\n]*onto the battlefield", text)
    if land_search and (not permanent or "enters" in text):
        basic = bool(re.search(r"\bbasic (?:land|forest|plains|mountain|island|swamp) cards?", land_search[0]))
        types = frozenset(re.findall(r"\b(?:forest|plains|mountain|island|swamp)\b", land_search[0]))
        return Ramp(int(card["cmc"]), pips, frozenset(), False, 0, 0, basic, types)
    if reduction:
        return Ramp(int(card["cmc"]), pips, frozenset(), False, 0, int(reduction[1]), False, frozenset())
    if identity == {"G"} and re.search(r"whenever enchanted (?:forest|land) is tapped for mana", text):
        return Ramp(int(card["cmc"]), pips, frozenset(identity), False, 1, 0, False, frozenset())
    if permanent and re.search(r"(?m)^\{t\}: untap target forest\.", text):
        return Ramp(int(card["cmc"]), pips, frozenset(), False, 0, 0, False, frozenset(), untap_forest=True)
    if permanent and "level up {1}{g}" in text and "level 1-4\n" in text and "{t}: add {g}{g}." in text:
        return Ramp(int(card["cmc"]), pips, frozenset("G"), False, 0, 0, False, frozenset(), first_level=True)
    if re.search(r"enters, look at the top five cards of your library\. you may put a land card from among them onto the battlefield tapped", text):
        return Ramp(int(card["cmc"]), pips, frozenset(), False, 0, 0, False, frozenset(), land_look=5)
    if permanent and re.search(r"\{t\}[^:\n]*: add ", text):
        colors = frozenset(card.get("produced_mana", ())) & identity
        # A separate paid ability can filter mana without increasing the supply.
        free_mana = re.search(r"(?m)^\{t\}(?:, pay 1 life)?: add ([^.\n]+)", text)
        free_ability = free_mana[1] if free_mana else text
        if "legendary creatures and planeswalkers you control" in free_ability:
            colors = free_commander_colors
        elif "one mana of any color" in free_ability:
            colors = frozenset(identity)
        elif free_mana and re.match(r"\{[wubrgc]\}", free_ability) and "spend this mana only" not in text:
            colors = frozenset(re.findall(r"\{([wubrgc])\}", free_ability.upper(), re.I)) & identity
        restricted = "spend this mana only" in text
        return Ramp(int(card["cmc"]), pips, colors, restricted, 2 if re.match(r"\{([cg])\}\{\1\}", free_ability) else 1,
                    0, False, frozenset())
    return None


def _pays(sources, cost, pips, *, commander_cast=False):
    castable = [(colors, restricted) for colors, restricted, generic in sources if commander_cast or not restricted or generic]
    if len(castable) < cost:
        return False
    available = tuple(colors if commander_cast or not restricted else frozenset() for colors, restricted in castable)
    eligible = tuple(i for i, colors in enumerate(available) if any(colors & pip for pip in pips))
    return any(all(available[index] & pip for index, pip in zip(indices, pips))
               for indices in permutations(eligible, len(pips)))


def _source_weight(land, current):
    colors = Counter(color for existing, _, _ in current for color in existing)
    return sum((1.22 if color == "G" else 1) / (1 + colors[color]) for color in land.colors) * (.70 if land.restricted else 1)


def _untapped(land, board, turn):
    if land.entry == "battle":
        return sum(item.basic for item in board) >= 2
    if land.entry == "check":
        return any(item.types & land.required_types for item in board)
    if land.entry == "fast":
        return len(board) <= 2
    if land.entry == "first-three-turns":
        return turn <= 3
    if land.entry == "slow":
        return len(board) >= 2
    if land.entry == "orchard":
        return turn > 1
    return land.entry == "untapped"


def _fetch(library, current, *, basic, types):
    return max(((index, land) for index, (land, _) in enumerate(library)
                if land is not None and not land.fetch and (not basic or land.basic)
                and (bool(land.types & types) if types else basic)),
               key=lambda row: _source_weight(row[1], current), default=None)


def _draw_game(cards, rng, pips, mana_value, last_turn, *, commander_cast=True):
    library = list(cards)
    rng.shuffle(library)
    hand, library = library[:7], library[7:]
    board, sources = [], []
    discount = 0
    forest_untaps = 0
    unlevelled = 0
    for turn in range(1, last_turn + 1):
        hand.append(library.pop())
        mana = list(sources)
        burst_land = next((land for land in board if land.creature_burst), None)
        choices = []
        for index, (land, _) in enumerate(hand):
            if land is None:
                continue
            target = _fetch(library, sources, basic=land.fetch_basic, types=land.required_types) if land.fetch else None
            if land.fetch and target is None:
                continue
            real_land = target[1] if target else land
            if real_land.choose_color and real_land.colors:
                real_land = max((replace(real_land, colors=frozenset(color)) for color in sorted(real_land.colors)),
                                key=lambda side: _source_weight(side, sources))
            untapped = _untapped(real_land, board, turn) and (not target or not land.fetch_tapped)
            choices.append((1.50 * untapped + _source_weight(real_land, sources), index, real_land, untapped, target))
        if choices:
            _, index, land, untapped, target = max(choices, key=lambda row: (row[0], -row[1]))
            hand.pop(index)
            if target:
                library.pop(target[0])
                rng.shuffle(library)
            board.append(land)
            source = land.colors, land.restricted, True
            sources.append(source)
            if untapped:
                mana.append(source)
                if land.creature_burst:
                    burst_land = land
        if forest_untaps:
            forest = max((land for land in board if "forest" in land.types),
                         key=lambda land: _source_weight(land, sources), default=None)
            if forest:
                mana.extend([(forest.colors, forest.restricted, False)] * forest_untaps)
        payment = max(len(pips), mana_value - discount) if commander_cast else mana_value
        if _pays(mana, payment, pips, commander_cast=commander_cast):
            return turn
        if commander_cast and burst_land and payment <= 6 and all("G" in pip for pip in pips):
            other_mana = list(mana)
            other_mana.remove((burst_land.colors, burst_land.restricted, True))
            if _pays(other_mana, 4, (frozenset({"G"}),) * 2):
                return turn
        if unlevelled and _pays(mana, 2, (frozenset("G"),)):
            unlevelled -= 1
            sources.extend([(frozenset("G"), False, False)] * 2)
            continue
        ramp = min(((index, rock) for index, (_, rock) in enumerate(hand) if rock is not None and _pays(mana, rock.cost, rock.pips)),
                   key=lambda row: (row[1].cost, not row[1].fetch_basic and not row[1].fetch_types, -len(row[1].colors)), default=None)
        if ramp is None:
            continue
        index, rock = ramp
        hand.pop(index)
        discount += rock.discount
        forest_untaps += rock.untap_forest
        unlevelled += rock.first_level
        sources.extend([(rock.colors, rock.restricted, False)] * rock.taps)
        if rock.fetch_basic or rock.fetch_types:
            target = _fetch(library, sources, basic=rock.fetch_basic, types=rock.fetch_types)
            if target:
                library.pop(target[0])
                rng.shuffle(library)
                land = target[1]
                board.append(land)
                sources.append((land.colors, land.restricted, True))
        if rock.land_look:
            looked = library[-rock.land_look:]
            library = library[:-rock.land_look]
            target = max(((index, land) for index, (land, _) in enumerate(looked) if land is not None and not land.fetch),
                         key=lambda row: _source_weight(row[1], sources), default=None)
            if target:
                index, land = target
                looked.pop(index)
                board.append(land)
                sources.append((land.colors, land.restricted, True))
            library = looked + library
    return last_turn + 1



def opening_turns(report, catalog, classify, *, creature_type=None, target_commander=None, trials=6000, seed=197,
                  last_turn=5, activation_cost=None):
    """Model land drops and early ramp for a cast or a separate ability payment."""
    deck = report["deck"]
    command_cards = {card_key(row["name"]): catalog[card_key(row["name"])] for row in deck["commanders"]}
    if not target_commander and len(command_cards) != 1:
        raise ValueError("The opening benchmark needs one commander to measure")
    commander = command_cards[card_key(target_commander)] if target_commander else next(iter(command_cards.values()))
    identity = {color for card in command_cards.values() for color in card["color_identity"]}
    free_colors = frozenset(color for card in command_cards.values() if card["mana_cost"] == "{0}"
                            for color in card.get("colors", ()))
    mana_cost = commander["mana_cost"] if activation_cost is None else activation_cost
    mana_value = int(commander["cmc"]) if activation_cost is None else _mana_value(mana_cost)
    pips = tuple(frozenset(pip.split("/")) & identity for pip in re.findall(r"\{([^}]+)\}", mana_cost)
                 if any(color in pip for color in identity))
    cards = []
    for row in deck["cards"]:
        if card_key(row["name"]) in command_cards:
            continue
        card = catalog[card_key(row["name"])]
        text = re.sub(r"\([^)]*\)", "", _oracle(card).casefold())
        if _is_land(card):
            entry = (_land(card, text, identity, creature_type), None)
        else:
            entry = (None, _ramp(card, text, classify(card).roles, identity, free_commander_colors=free_colors,
                                 creature_type=creature_type))
        cards.extend([entry] * row["quantity"])
    if len(cards) != 100 - len(command_cards):
        raise ValueError("The benchmark expects a complete deck outside the command zone")
    randomizer = random.Random(seed)
    return Counter(_draw_game(cards, randomizer, pips, mana_value, last_turn, commander_cast=activation_cost is None)
                   for _ in range(trials))


def benchmark(report, catalog, *, trials=6000, seed=197):
    keys = frozenset(card_key(row["name"]) for row in report["deck"]["commanders"])
    policies = (pantlaza, yshtola, rog_silas, miles, lathril, sita, hakbal, yuna, saheeli, raffine, shilgengar, brass, slimefoot)
    policy = {frozenset(mod.COMMANDER_KEYS): mod for mod in policies}[keys]
    tribe = {pantlaza: "Dinosaur", lathril: "Elf", hakbal: "Merfolk", brass: "Pirate"}.get(policy)
    target = rog_silas.SILAS if policy is rog_silas else None
    last_turn = 6 if policy in (miles, shilgengar, brass) else 5
    turns = opening_turns(report, catalog, policy.classify_spell, creature_type=tribe, target_commander=target,
                          trials=trials, seed=seed, last_turn=last_turn)
    first_turn = 2 if policy is sita else 3
    result = {"trials": trials, **{f"commander_by_turn_{turn}": round(
        sum(turns[played] for played in range(1, turn + 1)) / trials * 100, 1) for turn in range(first_turn, last_turn + 1)}}
    if policy is sita:
        for x, turn in ((2, 5), (4, 6)):
            payments = opening_turns(report, catalog, policy.classify_spell, trials=trials, seed=seed, last_turn=turn,
                                     activation_cost=f"{{{x}}}{{G}}{{G}}{{U}}")
            result[f"x{x}_exhaust_mana_by_turn_{turn}"] = round(
                sum(payments[played] for played in range(1, turn + 1)) / trials * 100, 1)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--oracle-jsonl", required=True, type=Path)
    parser.add_argument("--catalog-updated-at", required=True)
    parser.add_argument("--trials", type=int, default=12000)
    parser.add_argument("reports", type=Path, nargs="+")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be positive")
    catalog, _ = load_catalog(args.oracle_jsonl, args.catalog_updated_at)
    results = {str(path): benchmark(json.loads(path.read_text(encoding="utf-8")), catalog, trials=args.trials)
               for path in args.reports}
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    raise SystemExit(main())
