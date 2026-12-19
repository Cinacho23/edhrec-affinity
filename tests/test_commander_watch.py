import json
from pathlib import Path
import runpy
from urllib.error import HTTPError

import pytest

from edhrec_affinity.build_styles.eligibility import CommanderBelowMinimum, require_eligible_commander
from edhrec_affinity.build_styles.watchlist import load_watchlist, watch_index, watch_preview_progress


ROOT = Path(__file__).resolve().parents[1]
refresh = runpy.run_path(ROOT / "scripts/update_commander_watch.py")["refresh"]


def test_refresh_reads_only_the_selected_commander_metadata():
    calls = []

    def fetch(url):
        calls.append(url)
        slug = url.rsplit("/", 1)[1].removesuffix(".json")
        return {"container": {"json_dict": {"card": {
            "url": f"/commanders/{slug}", "num_decks": 15, "rank": 6021,
        }}}}

    snapshot = refresh({"rare-commander": "Rare Commander"}, fetch=fetch, sleep=lambda _: None)
    assert calls == ["https://json.edhrec.com/pages/commanders/rare-commander.json"]
    assert snapshot["commanders"] == [{"slug": "rare-commander", "total_decks": 15, "rank": 6021}]


def test_source_redirect_stops_before_requesting_another_commander():
    calls = []

    def refused(url):
        calls.append(url)
        raise HTTPError(url, 307, "Temporary Redirect", {"Location": "https://edhrec.com/rate-limit"}, None)

    with pytest.raises(HTTPError):
        refresh({"first": "First", "second": "Second"}, fetch=refused, sleep=lambda _: None)
    assert len(calls) == 1


def test_watchlist_fills_small_or_missing_commander_index_entries(tmp_path):
    path = tmp_path / "watch.json"
    path.write_text(json.dumps([{"slug": "small", "name": "Small"}, {"slug": "missing", "name": "Missing"}]))
    scope = load_watchlist(path)
    rows = [{"commander_slug": "untracked", "total_decks": 99_000}, {"commander_slug": "small", "total_decks": 4}]
    assert watch_index(rows, scope, {"schema_version": 1, "commanders": [{"slug": "missing", "total_decks": 12}]}) == [
        {"commander_slug": "small", "commander_name": "Small", "total_decks": 4},
        {"commander_slug": "missing", "commander_name": "Missing", "total_decks": 12},
    ]
    assert require_eligible_commander(4, watchlisted=True) == 4
    with pytest.raises(CommanderBelowMinimum):
        require_eligible_commander(4)


def test_preview_coverage_requires_every_indexed_list_and_a_durable_date():
    dated = "2026-12-18T05:31:00+00:00"
    complete = {"coverage_complete": True, "frame_decks": 7, "previews_loaded": 7,
                "current_previews": 7, "unavailable_previews": 0, "verified_at": dated,
                "last_collection_at": dated}
    state = {"commanders": {
        "complete": complete,
        "missing": {**complete, "unavailable_previews": 1, "previews_loaded": 6, "current_previews": 6},
        "stale-card": {**complete, "current_previews": 6},
        "undated": {**complete, "verified_at": None},
        "untracked": complete,
    }}
    progress = watch_preview_progress(state, ["complete", "missing", "stale-card", "undated"])
    assert [row["slug"] for row in progress] == ["complete", "missing", "stale-card", "undated"]
    assert [row["completed_at"] for row in progress] == [dated, None, None, None]
    assert progress[1]["unavailable_previews"] == 1
