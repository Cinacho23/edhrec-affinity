"""A weekly backup can restore the exact blocked state without collecting again."""

import gzip
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
try:
    import recover_paused_build_styles as recovery
finally:
    sys.path.pop(0)


def make_client(*, newer=False, artifact_available=True):
    stop = {"status_code": 307, "reason": "access_restriction"}
    summary = {"distributed": {"generation": "10"}, "completed": ["example"], "blocked": True,
               "block_reason": "access_restriction", "blocked_until": "2026-12-06T19:20:00Z",
               "source_stop": stop, "source_stops": [stop], "publish_needed": True}
    latest = SimpleNamespace(run_id=10, durable=False, summary=summary)
    return SimpleNamespace(
        root="repos/owner/repo", repository="owner/repo", snapshots=lambda: iter([latest]),
        active=lambda excluding: False, interruption_guard=lambda run: {"run": False} if newer else None,
        trusted=lambda run, workflow: run["name"] == workflow,
        api=lambda path: ({"artifacts": [{"name": "processed-data-2026-12-08", "expired": not artifact_available}]}
                          if path.endswith("artifacts?per_page=100") else
                          {"name": recovery.WEEKLY_WORKFLOW, "conclusion": "success"}),
    ), summary


@pytest.mark.parametrize("wrong_generation", [False, True])
def test_recovery_requires_original_generation_and_keeps_exact_blocked_files(tmp_path, monkeypatch, wrong_generation):
    client, summary = make_client()
    state = {**summary, "schema_version": 1, "commanders": {"example": {}},
             "distributed": {"generation": "9" if wrong_generation else "10"}}
    state_bytes = json.dumps(state).encode()
    preview_bytes = gzip.compress(b'{"decks":["cached"]}')

    def mock_download(command, *, check, timeout):
        assert command[:6] == ["gh", "run", "download", "20", "--repo", client.repository]
        checkpoint = Path(command[-1]) / "build-styles"
        previews = checkpoint / "_collection/previews"
        previews.mkdir(parents=True)
        (checkpoint / "_collection/state.json").write_bytes(state_bytes)
        (checkpoint / "example.json").write_text('{}')
        (previews / "example.json.gz").write_bytes(preview_bytes)

    monkeypatch.setattr(recovery.subprocess, "run", mock_download)
    destination, summary_path = tmp_path / "restored", tmp_path / "summary.json"
    args = dict(source_run=10, weekly_run=20, current_run=30, destination=destination, summary_path=summary_path)
    if wrong_generation:
        with pytest.raises(ValueError, match="does not match"):
            recovery.recover(client, **args)
        assert not destination.exists() and not summary_path.exists()
        return
    recovery.recover(client, **args)
    assert (destination / "_collection/state.json").read_bytes() == state_bytes
    assert (destination / "_collection/previews/example.json.gz").read_bytes() == preview_bytes
    restored = json.loads(summary_path.read_text())
    assert restored["recovered_from_run_id"] == 10 and restored["recovered_from_weekly_run_id"] == 20
    assert restored["blocked"] and restored["source_stops"] == state["source_stops"]
    assert not any(restored[key] for key in ("automatic_continuation_allowed", "continuation_needed", "publish_needed"))


@pytest.mark.parametrize("newer,available,message", [(True, True, "newer collector"), (False, False, "available processed-data")])
def test_untrusted_or_superseded_backup_stops_before_download(tmp_path, monkeypatch, newer, available, message):
    client, _ = make_client(newer=newer, artifact_available=available)
    monkeypatch.setattr(recovery.subprocess, "run", lambda *args, **kwargs: pytest.fail("Unexpected download"))
    with pytest.raises(ValueError, match=message):
        recovery.recover(client, source_run=10, weekly_run=20, current_run=30,
                         destination=tmp_path / "restored", summary_path=tmp_path / "summary.json")
