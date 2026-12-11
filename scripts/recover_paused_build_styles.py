#!/usr/bin/env python3
"""Copy an expired paused checkpoint out of a trusted weekly artifact."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from coordinate_build_styles import GitHub, reject_nonfinite, timestamp


WEEKLY_WORKFLOW = "update-data-and-deploy-full.yml"


def verify_checkpoint(checkpoint, source):
    summary = source.summary
    raw = (checkpoint / "_collection/state.json").read_bytes()
    state = json.loads(raw, parse_constant=reject_nonfinite)
    stop = summary.get("source_stop")
    if (state.get("schema_version") != 1 or not isinstance(state.get("commanders"), dict)
            or state.get("distributed", {}).get("generation") != str(source.run_id)
            or state.get("block_reason") != "access_restriction"
            or timestamp(state.get("blocked_until")) is None
            or not isinstance(stop, dict) or stop.get("reason") != "access_restriction"
            or any(state.get(key) != summary.get(key) for key in ("source_stop", "source_stops", "blocked_until"))):
        raise ValueError("Weekly backup does not match the paused collector generation and its source hold")
    reports = {path.stem for path in checkpoint.glob("*.json") if path.is_file()}
    previews = list((checkpoint / "_collection/previews").glob("*.json.gz"))
    if not reports or not previews or not set(summary["completed"]) <= reports:
        raise ValueError("Weekly backup is missing saved reports or parsed deck previews")
    print(f"Verified {len(reports):,} reports and {len(previews):,} parsed preview files.", flush=True)
    print(f"Original checkpoint state SHA-256 {hashlib.sha256(raw).hexdigest()}", flush=True)


def recover(client, *, source_run, weekly_run, current_run, destination, summary_path):
    latest = next(client.snapshots(), None)
    if (latest is None or latest.run_id != source_run or latest.durable
            or latest.summary.get("blocked") is not True or latest.summary.get("block_reason") != "access_restriction"
            or latest.summary.get("distributed", {}).get("generation") != str(source_run)):
        raise ValueError("Restore requires the latest expired distributed checkpoint with a saved access restriction")
    if client.active(excluding=current_run) or client.interruption_guard(source_run) is not None:
        raise ValueError("A newer collector run must finish or be reviewed before restoration")
    run = client.api(f"{client.root}/actions/runs/{weekly_run}")
    if weekly_run <= source_run or not client.trusted(run, WEEKLY_WORKFLOW) or run.get("conclusion") != "success":
        raise ValueError("Backup must come from a later successful weekly run on the default branch")
    artifacts = client.api(f"{client.root}/actions/runs/{weekly_run}/artifacts?per_page=100")["artifacts"]
    candidates = [item["name"] for item in artifacts if item.get("expired") is False
                  and re.fullmatch(r"processed-data-\d{4}-\d{2}-\d{2}", item["name"])]
    if len(candidates) != 1:
        raise ValueError("Expected one available processed-data artifact from the weekly backup run")
    if destination.exists() or summary_path.exists():
        raise ValueError("Checkpoint restore needs a clean destination")

    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="paused-build-styles-", dir=destination.parent) as scratch:
        subprocess.run(["gh", "run", "download", str(weekly_run), "--repo", client.repository,
                        "--name", candidates[0], "--dir", scratch], check=True, timeout=2700)
        checkpoint = Path(scratch) / "build-styles"
        verify_checkpoint(checkpoint, latest)
        summary = {**latest.summary, "recovered_from_run_id": source_run, "recovered_from_weekly_run_id": weekly_run,
                   "automatic_continuation_allowed": False, "continuation_needed": False, "publish_needed": False}
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        checkpoint.rename(destination)
        summary_path.write_text(json.dumps(summary, allow_nan=False), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run-id", required=True, type=int)
    parser.add_argument("--weekly-run-id", required=True, type=int)
    parser.add_argument("--destination", required=True, type=Path)
    parser.add_argument("--summary", required=True, type=Path)
    args = parser.parse_args()
    recover(GitHub(os.environ["GITHUB_REPOSITORY"]), source_run=args.source_run_id,
            weekly_run=args.weekly_run_id, current_run=int(os.environ["GITHUB_RUN_ID"]),
            destination=args.destination, summary_path=args.summary)


if __name__ == "__main__":
    main()
