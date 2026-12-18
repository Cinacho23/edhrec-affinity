"""The code-managed scope for collection and the public commander watch."""

import json
from pathlib import Path
import re

from .eligibility import valid_deck_count


SNAPSHOT_URL = ("https://raw.githubusercontent.com/Cinacho23/edhrec-affinity/"
                "codex/commander-watch-data/commander-watch.json")


def load_watchlist(path):
    entries = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(entries, list) or not entries:
        raise ValueError("The commander watchlist is empty or invalid")
    watchlist = {}
    for entry in entries:
        slug = entry.get("slug") if isinstance(entry, dict) else None
        name = entry.get("name") if isinstance(entry, dict) else None
        if (not isinstance(slug, str) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug)
                or slug in watchlist or not isinstance(name, str) or not name.strip()):
            raise ValueError(f"Invalid or duplicate commander watch entry: {slug!r}")
        watchlist[slug] = name
    return watchlist


def watch_index(rows, watchlist, snapshot=None):
    indexed = {row["commander_slug"]: row for row in rows if row["commander_slug"] in watchlist}
    stats = snapshot.get("commanders", []) if isinstance(snapshot, dict) and snapshot.get("schema_version") == 1 else []
    if not isinstance(stats, list):
        stats = []
    counts = {row["slug"]: valid_deck_count(row.get("total_decks")) for row in stats
              if isinstance(row, dict) and isinstance(row.get("slug"), str) and row["slug"] in watchlist}
    result = []
    for slug, name in watchlist.items():
        prior = indexed.get(slug, {})
        count = counts.get(slug)
        result.append({**prior, "commander_slug": slug, "commander_name": name,
                       "total_decks": prior.get("total_decks") if count is None else count})
    return result
