#!/usr/bin/env python3
"""Refresh EDHREC stats or publish coverage from durable collector summaries."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from edhrec_affinity.build_styles.eligibility import valid_deck_count
from edhrec_affinity.build_styles.watchlist import SNAPSHOT_URL, load_watchlist, watch_index


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def fetch_json(url):
    request = Request(url, headers={
        "User-Agent": "edhrec-affinity-analysis-learning-project/0.1 (daily commander metadata)",
        "Accept": "application/json",
    })
    with build_opener(NoRedirect()).open(request, timeout=30) as response:
        return json.load(response)


def refresh(watchlist, *, fetch=fetch_json, sleep=time.sleep, monotonic=time.monotonic):
    commanders = []
    next_request = monotonic()
    for slug in watchlist:
        sleep(max(0, next_request - monotonic()))
        next_request = monotonic() + 1.25
        try:
            data = fetch(f"https://json.edhrec.com/pages/commanders/{slug}.json")
        except HTTPError as error:
            if error.code != 404:
                raise
            commanders.append({"slug": slug, "total_decks": None, "rank": None})
            continue
        card = data["container"]["json_dict"]["card"]
        count = valid_deck_count(card.get("num_decks"))
        if card.get("url") != f"/commanders/{slug}" or count is None:
            raise ValueError(f"Invalid EDHREC metadata for {slug}")
        commanders.append({"slug": slug, "total_decks": count, "rank": valid_deck_count(card.get("rank")) or None})
    if all(row["total_decks"] is None for row in commanders):
        raise ValueError("EDHREC returned no commander statistics")
    return {"schema_version": 1, "checked_at": datetime.now(timezone.utc).isoformat(), "commanders": commanders}


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_suffix(".tmp")
    staged.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    staged.replace(path)


def collection_snapshot(source, watchlist):
    if source is None or not source.durable or source.summary.get("collect_only") is not True:
        return None
    progress = source.summary.get("watch_preview_progress")
    if not isinstance(progress, list):
        raise ValueError("The saved collector summary is missing preview coverage")
    return {"schema_version": 1, "source_run_id": source.run_id,
            "commanders": [row for row in progress if row["slug"] in watchlist]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watchlist", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--from-index", type=Path, help="Prepare collector inputs from the latest saved counts")
    mode.add_argument("--collection-source", type=int, help="Use this exact uploaded collector checkpoint")
    mode.add_argument("--latest-collection", action="store_true", help="Repair coverage from the newest durable summary")
    args = parser.parse_args()
    watchlist = load_watchlist(args.watchlist)
    if args.from_index:
        rows = json.loads(args.from_index.read_text(encoding="utf-8"))
        try:
            snapshot = fetch_json(SNAPSHOT_URL)
        except (URLError, ValueError, TimeoutError):
            snapshot = None
        data = watch_index(rows, watchlist, snapshot)
    elif args.collection_source is not None or args.latest_collection:
        from coordinate_build_styles import GitHub

        client = GitHub(os.environ["GITHUB_REPOSITORY"])
        if args.collection_source is not None:
            source = client.source(args.collection_source, allow_uploaded=True)
            data = collection_snapshot(source, watchlist)
            if data is None:
                raise ValueError("The requested run has no trusted preview-only checkpoint")
        else:
            source = next((item for item in client.snapshots() if item.durable), None)
            data = collection_snapshot(source, watchlist)
            if data is None:
                return
        print(f"Read collection coverage for {len(data['commanders'])} commanders from run {source.run_id}")
    else:
        data = refresh(watchlist)
        print(f"Checked {sum(row['total_decks'] is not None for row in data['commanders'])} of {len(watchlist)} commanders")
    write_json(args.output, data)


if __name__ == "__main__":
    main()
