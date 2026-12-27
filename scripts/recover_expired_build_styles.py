"""Restore a collector checkpoint from published reports and a verified parsed-list backup."""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import gzip
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile

from coordinate_build_styles import GitHub, timestamp, validated_rate_control
from distributed_build_styles import STATE, atomic_json, digest, identifier, source_rate
from download_site_data import DEFAULT_BASE_URL, LEGACY_BASE_URL, fetch_json


def worker_controls(latest, older, checked_at):
    """Carry the last saved controls for each worker, including missing shards."""
    summary = latest.summary
    distributed = summary["distributed"]
    if (distributed.get("pilot") is not False or distributed.get("systemic_block") is not False
            or summary.get("blocked") is not False or summary.get("source_stops") != []
            or summary.get("blocked_until") or summary.get("resource_limit")):
        raise ValueError("This generation has unresolved source or resource controls")
    scope = summary["scope"]
    if scope.get("commanders") or scope.get("max_commanders") or scope.get("refresh") or scope.get("sample_decks") is not None:
        raise ValueError("Expected the latest full-catalog distributed generation")
    workers = distributed["workers"]
    if {row["worker_id"] for row in workers} != {str(i) for i in range(distributed["runners"])}:
        raise ValueError("Expired generation has an incomplete worker roster")
    missing = set(distributed["missing_workers"])
    saved = {}
    for snapshot in older:
        prior = snapshot.summary.get("distributed", {})
        if prior.get("pilot") is not False:
            continue
        for row in prior.get("workers", []):
            if isinstance(row.get("source_control"), dict):
                saved.setdefault(row["worker_id"], row["source_control"])
        if missing <= saved.keys():
            break
    result = {}
    for row in workers:
        worker = row["worker_id"]
        control = saved.get(worker) if worker in missing else row.get("source_control")
        if (not isinstance(control, dict) or control.get("block_reason") == "access_restriction"
                or control.get("source_stop") or control.get("source_stops")):
            raise ValueError(f"Worker {worker} has missing or unresolved source controls")
        if (value := control.get("blocked_until")) is not None:
            expiry = timestamp(value)
            if expiry is None or expiry > checked_at:
                raise ValueError(f"Worker {worker} has an unresolved cooldown")
        rate = validated_rate_control(control["source_rate"])
        if "learned_rate" not in rate:
            raise ValueError(f"Worker {worker} has no recorded request ceiling")
        result[worker] = {**control, "source_rate": source_rate(rate), "commanders": row["commanders"],
                          "generation": str(latest.run_id)}
    return result


def restore_reports(base_url, destination):
    index = fetch_json(base_url, "build-styles/index.json")
    entries = index["commanders"]
    slugs = {identifier(row["commander_slug"]) for row in entries}
    visible = set(index["discovery"]["commander_slugs"])
    if not slugs or len(slugs) != len(entries) or len(slugs) != index["total_available"] or not visible <= slugs:
        raise ValueError("Published build-style index is incomplete")

    def restore(slug):
        report = fetch_json(base_url, f"build-styles/{slug}.json")
        if report.get("commander_slug") != slug or report["deck_analysis"]["status"] not in {"fitted", "insufficient_data"}:
            raise ValueError(f"Published report identity is invalid for {slug}")
        collection = report.get("collection", {})
        dataset = collection.get("dataset_sha256")
        if slug in visible and (not isinstance(dataset, str) or not re.fullmatch(r"[a-f0-9]{64}", dataset)
                               or collection.get("analysis_dataset_sha256") != dataset
                               or collection.get("target_mode") != "all"
                               or collection.get("complete") is not True or collection.get("analysis_current") is not True):
            raise ValueError(f"Visible published report has inconsistent analysis for {slug}")
        atomic_json(destination / f"{slug}.json", report)
        return slug, {"restored_report_dataset_sha256": dataset} if slug in visible else {}

    with ThreadPoolExecutor(max_workers=8) as pool:
        records = dict(pool.map(restore, sorted(slugs)))
    print(f"Restored {len(records):,} published reports, including {len(visible):,} Build Discovery entries.", flush=True)
    return records


def restore_previews(archive, directory, records):
    directory.mkdir(parents=True, exist_ok=True)
    previews = files = 0
    with tarfile.open(archive, "r:") as tar:
        for member in tar:
            match = re.fullmatch(r"([a-z0-9]+(?:-[a-z0-9]+)*)\.json\.gz", member.name)
            if not member.isfile() or match is None:
                raise ValueError("Invalid entry in parsed-preview backup")
            slug = match[1]
            path = directory / member.name
            with tar.extractfile(member) as payload, path.open("xb") as handle:
                shutil.copyfileobj(payload, handle)
            with gzip.open(path, "rt", encoding="utf-8") as stream:
                preview = json.load(stream)
            if (preview.get("commander_slug") != slug or preview.get("schema_version") != 1
                    or preview.get("seed") != 42 or not isinstance(preview.get("results"), dict)
                    or not isinstance(preview.get("frame"), list)):
                raise ValueError(f"Invalid parsed-preview checkpoint for {slug}")
            loaded = sum(bool(row.get("deck")) for row in preview["results"].values())
            records.setdefault(slug, {}).update(frame_decks=len(preview["frame"]), current_previews=loaded)
            previews += loaded
            files += 1
    print(f"Restored {previews:,} parsed lists from {files:,} local checkpoints.", flush=True)
    return previews


def download_backup(client, release_id, source_run, destination):
    release = client.api(f"{client.root}/releases/{release_id}")
    if release["draft"] is not True or release["tag_name"] != f"collector-recovery-{source_run}":
        raise ValueError("Preview backup must be an unpublished release for this recovery")
    assets = [row for row in release["assets"] if row["name"] == "parsed-previews.tar" and row["state"] == "uploaded"]
    if len(assets) != 1 or not re.fullmatch(r"sha256:[a-f0-9]{64}", assets[0].get("digest", "")):
        raise ValueError("Expected one checksummed parsed-preview backup")
    asset = assets[0]
    with destination.open("xb") as handle:
        subprocess.run(["gh", "api", f"{client.root}/releases/assets/{asset['id']}",
                        "-H", "Accept: application/octet-stream"], stdout=handle, check=True, timeout=600)
    if destination.stat().st_size != asset["size"] or f"sha256:{digest(destination)}" != asset["digest"]:
        raise ValueError("Parsed-preview backup checksum mismatch")


def recover(client, source_run, current_run, data_version, release_id, destination, summary_path):
    snapshots = iter(client.snapshots())
    latest = next(snapshots, None)
    older = list(snapshots)
    if latest is None or latest.run_id != source_run or latest.durable or any(old.durable for old in older):
        raise ValueError("Recovery requires the exact latest expired checkpoint and no restorable collector archive")
    if client.active(excluding=current_run) or client.interruption_guard(source_run) is not None:
        raise ValueError("A newer generation needs review before expired-checkpoint recovery")
    workers = worker_controls(latest, older, datetime.now(timezone.utc))
    if re.fullmatch(r"\d+-\d+", data_version):
        base_url = DEFAULT_BASE_URL
        verify_location, version_field, expected_version = base_url, "data_build_id", data_version
    elif re.fullmatch(r"[a-f0-9]{8}", data_version):
        base_url = f"https://{data_version}-edhrec-affinity-data.antoniocinottiballa.workers.dev/data/latest/"
        verify_location, version_field, expected_version = LEGACY_BASE_URL, "data_base_url", base_url.rstrip("/")
    else:
        raise ValueError("Expected a Cloudflare data build ID")
    manifest = fetch_json(verify_location, "site_manifest.json")
    if manifest.get(version_field, "").rstrip("/") != expected_version:
        raise ValueError("The live static-data version differs from the recovery input")
    with tempfile.TemporaryDirectory(prefix="expired-build-styles-", dir=destination.parent) as scratch:
        scratch = Path(scratch)
        checkpoint = scratch / "checkpoint"
        records = restore_reports(base_url, checkpoint)
        if fetch_json(verify_location, "site_manifest.json") != manifest:
            raise ValueError("The live data manifest changed during report recovery")
        archive = scratch / "parsed-previews.tar"
        download_backup(client, release_id, source_run, archive)
        count = restore_previews(archive, checkpoint / "_collection/previews", records)
        if not count:
            raise ValueError("The backup contained no parsed decklists")
        state = {"schema_version": 1, "commanders": records, "published_snapshot": data_version,
                 "source_rate": {"learned_rate": min(c["source_rate"]["learned_rate"] for c in workers.values()),
                                 "throttles": max(c["source_rate"]["throttles"] for c in workers.values())},
                 "distributed": {"schema_version": 1, "generation": str(source_run), "workers": workers}}
        atomic_json(checkpoint / STATE, state)
        if destination.exists():
            raise ValueError("Recovery destination must be empty")
        checkpoint.rename(destination)
    summary = {"schema_version": 1, "pipeline_version": 1, "scope": latest.summary["scope"],
               "recovered_from_run_id": source_run, "published_snapshot": data_version, "recovered_previews": count,
               "automatic_continuation_allowed": True, "continuation_needed": True,
               "remaining_in_batch": latest.summary["remaining_in_batch"], "no_progress": False,
               "publish_needed": False, "blocked": False,
               "distributed": {"runners": len(workers), "systemic_block": False, "pilot": False}}
    atomic_json(summary_path, summary)
    with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as output:
        output.write(f"runners={len(workers)}\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-run-id", type=int, required=True)
    parser.add_argument("--data-version", required=True)
    parser.add_argument("--preview-release-id", type=int, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    parser.add_argument("--summary", type=Path, required=True)
    args = parser.parse_args()
    args.destination.parent.mkdir(parents=True, exist_ok=True)
    recover(GitHub(os.environ["GITHUB_REPOSITORY"]), args.source_run_id, int(os.environ["GITHUB_RUN_ID"]),
            args.data_version, args.preview_release_id, args.destination, args.summary)


if __name__ == "__main__":
    main()
