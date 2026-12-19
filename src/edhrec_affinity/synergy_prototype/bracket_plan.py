"""Apply a curated Battlecruiser or Clash target during construction."""

from dataclasses import dataclass, replace

from ..build_styles.deckbuilding import _bracket_flags
from ..build_styles.external_validation import CURRENT_RESTRICTION_CATEGORIES
from ..build_styles.sources import card_key


GAME_CHANGER_ROLE = "Game Changer"
_PERMANENT_FAST_MANA = frozenset(map(card_key, (
    "Ancient Tomb", "Chrome Mox", "Gaea's Cradle", "Gemstone Caverns", "Grim Monolith", "Lion's Eye Diamond",
    "Mana Vault", "Mishra's Workshop", "Mox Amber", "Mox Diamond", "Mox Opal", "Serra's Sanctum",
)))


@dataclass(frozen=True)
class BracketPlan:
    target: int
    excluded_cards: frozenset[str] = frozenset()

    def __post_init__(self):
        if self.target not in {2, 3}:
            raise ValueError("Curated bracket search supports Battlecruiser and Clash")

    @property
    def game_changer_limit(self):
        return 0 if self.target == 2 else 3

    def allows_card(self, key, card):
        game_changer, _, mass_land_denial = _bracket_flags(card)
        return (key not in self.excluded_cards and key not in _PERMANENT_FAST_MANA
                and not mass_land_denial and (self.target == 3 or not game_changer))

    def classify(self, spell, card):
        return replace(spell, roles=spell.roles | {GAME_CHANGER_ROLE}) if card.get("game_changer") else spell

    def limit_spells(self, policy, *, commander_changers):
        available = self.game_changer_limit - commander_changers
        return replace(policy, limits={**policy.limits, GAME_CHANGER_ROLE: available})

    def allows_observation(self, restrictions):
        """Check the observed card restrictions separately from the deck's pace."""
        if not isinstance(restrictions, dict) or set(restrictions) != set(CURRENT_RESTRICTION_CATEGORIES):
            return False
        return (len(restrictions["game_changers"]) <= self.game_changer_limit
                and not any(restrictions[key] for key in ("permanent_fast_mana", "mass_land_denial", "two_card_combos"))
                and len(restrictions["extra_turns"]) <= 1)
