"""Measure when draws expose the pieces of a reviewed pressure line."""

from collections import Counter
import random

from ..build_styles.external_validation import cardlist_hash
from ..build_styles.sources import card_key


def draw_access(deck, requirements, *, min_lands=4, turns=(5, 6, 7, 8), trials=12000, seed=197):
    """Count actual cards seen in a seven-card opener and normal turn draws.

    Requirements are groups of interchangeable, reviewed cards. Casters use
    the separate opening-mana benchmark and a play-through of the line to
    check when the pieces can resolve and what they can do together.
    """
    turns = tuple(sorted(set(turns)))
    if not turns or not 1 <= turns[0] <= turns[-1] <= 20 or min_lands < 0 or trials < 1:
        raise ValueError("Provide valid turn, land, and trial counts")
    requirements = tuple(requirements)
    slot_groups = {}
    for index, group in enumerate(requirements):
        names = {card_key(name) for name in group["cards"]}
        if group["minimum"] < 1 or not names or names & slot_groups.keys():
            raise ValueError("Each requirement needs its own set of interchangeable cards")
        slot_groups.update(dict.fromkeys(names, index))
    slots = []
    supported = Counter()
    commanders = {card_key(row["name"]) for row in deck["commanders"]}
    for row in sorted(deck["cards"], key=lambda card: card_key(card["name"])):
        name = card_key(row["name"])
        if name in commanders:
            continue
        index = slot_groups.get(name)
        quantity = row["quantity"]
        land = row["primary_role"] == "Lands"
        slots.extend([(land, index)] * quantity)
        if index is not None:
            supported[index] += quantity
    if len(slots) != 100 - len(commanders):
        raise ValueError("Pressure benchmarking needs the exact deck outside the command zone")

    rng = random.Random(seed)
    successes = Counter()
    for _ in range(trials):
        seen = rng.sample(slots, 7 + turns[-1])
        land_count = 0
        counts = Counter()
        for seen_count, (land, index) in enumerate(seen, 1):
            land_count += land
            if index is not None:
                counts[index] += 1
            turn = seen_count - 7
            if turn in turns and land_count >= min_lands and all(
                counts[index] >= group["minimum"] for index, group in enumerate(requirements)
            ):
                successes[turn] += 1
    return {
        "deck_sha256": cardlist_hash(deck["cards"]), "trials": trials, "seed": seed, "minimum_land_cards": min_lands,
        "requirements": [{**group, "copies_in_deck": supported[index]} for index, group in enumerate(requirements)],
        "draw_access_by_turn_pct": {str(turn): round(100 * successes[turn] / trials, 1) for turn in turns},
    }
