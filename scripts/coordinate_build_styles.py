#!/usr/bin/env python3
"""Coordinate collection through GitHub metadata; never request EDHREC pages.

Uses only Python's standard library and the runner's GitHub CLI, so watchdogs
and cooldown checks do not install analysis dependencies or restore deck data.
"""

from __future__ import annotations

import argparse
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
from itertools import tee
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

# The watchdog does not install collector dependencies. This receipt predicate
# and both package initializers use only the standard library.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from edhrec_affinity.build_styles.rate_events import confirmed_rate_stop

COLLECTOR = "build-commander-styles.yml"
DISTRIBUTED_COLLECTOR = "collect-distributed-build-styles.yml"
COLLECTORS = (COLLECTOR, DISTRIBUTED_COLLECTOR)
COOLDOWN = "resume-build-styles.yml"
FRONTEND = "deploy-frontend.yml"
ENVIRONMENT = "build-style-cooldown"
MAX_WAIT_ATTEMPTS = 48
MAX_PREPARATION_TIMEOUTS = 3
ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}


def timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result.astimezone(timezone.utc) if result.tzinfo is not None else None
    except ValueError:
        return None


def reject_nonfinite(value):
    raise ValueError(f"Invalid nonfinite JSON value: {value}")


@dataclass
class Snapshot:
    run_id: int
    summary: dict
    durable: bool = True


class GitHub:
    def __init__(self, repository):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("Invalid GitHub repository")
        self.repository = repository
        self.root = f"repos/{repository}"
        self.default_branch = self.api(self.root)["default_branch"]
        self._runs = None

    def command(self, args, *, body=None):
        result = subprocess.run(["gh", *args], input=body, text=True, capture_output=True, timeout=90)
        if result.returncode:
            raise RuntimeError(f"GitHub command failed: {' '.join(args[:3])}")
        return result.stdout

    def api(self, endpoint, *, body=None):
        args = ["api", endpoint]
        if body is not None:
            args.extend(["--method", "POST", "--input", "-"])
        text = self.command(args, body=json.dumps(body) if body is not None else None)
        return json.loads(text, parse_constant=reject_nonfinite) if text.strip() else None

    def runs(self):
        if self._runs is None:
            runs = [run for workflow in COLLECTORS for run in self.api(
                f"{self.root}/actions/workflows/{workflow}/runs?per_page=30")["workflow_runs"]]
            self._runs = sorted({run["id"]: run for run in runs}.values(), key=lambda run: run["id"], reverse=True)
        return self._runs

    def trusted(self, run, workflow=None):
        workflows = COLLECTORS if workflow is None else (workflow,)
        return (run.get("head_branch") == self.default_branch and not str(run.get("event", "")).startswith("pull_request")
                and any(str(run.get("path", "")).split("@", 1)[0].endswith(f"/{name}") for name in workflows))

    def active(self, excluding=None):
        return any(self.trusted(run) and run.get("status") in ACTIVE and run["id"] != excluding
                   for run in self.runs())

    def snapshot(self, run, *, allow_uploaded=False):
        statuses = {"completed", "in_progress"} if allow_uploaded else {"completed"}
        if not self.trusted(run) or run.get("status") not in statuses:
            return None
        run_id = run["id"]
        artifacts = self.api(f"{self.root}/actions/runs/{run_id}/artifacts?per_page=100")["artifacts"]
        available = [artifact for artifact in artifacts if artifact.get("expired") is False]
        summary_name = f"build-style-summary-{run_id}"
        if not any(artifact["name"] == summary_name for artifact in available):
            return None
        durable = any(artifact["name"].startswith("build-styles-") for artifact in available)
        with tempfile.TemporaryDirectory(prefix="build-style-summary-") as directory:
            self.command(["run", "download", str(run_id), "--repo", self.repository,
                          "--name", summary_name, "--dir", directory])
            path = Path(directory) / "build_style_batch.json"
            value = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
            if not isinstance(value, dict):
                raise ValueError("Invalid collector summary")
        if value.get("preflight_skipped"):
            return None
        return Snapshot(run_id, value, durable)

    def snapshots(self):
        for run in self.runs():
            if self.trusted(run) and run.get("status") == "completed":
                value = self.snapshot(run)
                if value is not None:
                    yield value

    def interruption_guard(self, checkpoint_run_id):
        """Retry only proven preparation timeouts that never started sources.

        A missing summary after source work may hide a newly observed access
        stop. Never silently fall back to older, less restrictive controls.
        """
        interrupted = [run for run in self.runs() if self.trusted(run)
            and run.get("status") == "completed" and run.get("conclusion") not in {"success", "skipped", "neutral"}
            and (checkpoint_run_id is None or run["id"] > checkpoint_run_id)]
        if not interrupted:
            return None
        held = {"run": False, "interrupted_run_id": interrupted[0]["id"],
                "reason": "Interrupted collector has no newer durable source controls; review before automatic restart"}
        if checkpoint_run_id is None:
            return held
        retry_runners = None
        for run in interrupted:
            if not self.trusted(run, DISTRIBUTED_COLLECTOR):
                return held
            full_pool = re.fullmatch(r"Distributed collector \(([2-9]|1[0-6]) runners\)",
                                     str(run.get("display_title", "")))
            if full_pool is None:
                return held  # A pilot or unknown scope cannot become a full retry.
            if retry_runners is None:
                retry_runners = int(full_pool[1])
            jobs = self.api(f"{self.root}/actions/runs/{run['id']}/jobs?per_page=100")["jobs"]
            plans = [job for job in jobs if job.get("name") == "Restore one canonical checkpoint and partition owned work"]
            if len(plans) != 1 or any(job.get("conclusion") != "skipped" for job in jobs if job not in plans):
                return held
            plan = plans[0]
            if plan.get("conclusion") not in {"cancelled", "timed_out"}:
                return held
            readiness = [step for step in plan.get("steps", []) if step.get("name") == "Check active collectors and source controls"]
            if len(readiness) != 1 or readiness[0].get("conclusion") != "success":
                return held
            annotations = self.api(f"{self.root}/check-runs/{plan['id']}/annotations?per_page=100")
            # GitHub formats hour-long budgets as 1h0m0s, while older receipts
            # use 60m0s. Both require the exact provider timeout message.
            if not any(isinstance(annotation.get("message"), str) and re.fullmatch(
                    r"The job has exceeded the maximum execution time of (?:\d+h)?\d+m\d+s",
                    annotation["message"]) for annotation in annotations):
                return held  # A manual cancellation is not permission to restart.
        if len(interrupted) >= MAX_PREPARATION_TIMEOUTS:
            return {**held, "preparation_timeouts": len(interrupted),
                    "reason": "Repeated preparation timeouts reached the automatic retry bound; review the checkpoint transfer"}
        return {"run": True, "interrupted_run_id": interrupted[0]["id"],
                "preparation_timeouts": len(interrupted), "retry_checkpoint_run_id": checkpoint_run_id,
                "retry_runner_count": retry_runners}

    def source(self, run_id, *, allow_uploaded=False):
        return self.snapshot(self.api(f"{self.root}/actions/runs/{run_id}"), allow_uploaded=allow_uploaded)

    def publication_exists(self, source_run_id):
        runs = self.api(f"{self.root}/actions/workflows/{FRONTEND}/runs?per_page=30")["workflow_runs"]
        for run in runs:
            match = re.fullmatch(r"Publish collector #(\d+)", str(run.get("display_title", "")))
            if (self.trusted(run, FRONTEND) and match and int(match[1]) >= source_run_id
                    and (run.get("status") in ACTIVE or run.get("conclusion") == "success")):
                return True
        return False

    def cooldown_exists(self, source_run_id):
        runs = self.api(f"{self.root}/actions/workflows/{COOLDOWN}/runs?per_page=30")["workflow_runs"]
        title = rf"Resume collector #{source_run_id} after cooldown \(attempt \d+\)"
        for run in sorted(runs, key=lambda value: value["id"], reverse=True):
            if self.trusted(run, COOLDOWN) and re.fullmatch(title, str(run.get("display_title", ""))):
                # A successful earlier attempt may only have queued a longer
                # wait. A later failed attempt must remain repairable.
                return run.get("status") in ACTIVE or run.get("conclusion") == "success"
        return False

    def verify_timer(self):
        environment = self.api(f"{self.root}/environments/{ENVIRONMENT}")
        rules = environment.get("protection_rules", [])
        timers = [rule.get("wait_timer", 0) for rule in rules if rule.get("type") == "wait_timer"]
        if not timers or not all(isinstance(value, int) and not isinstance(value, bool) and value >= 60 for value in timers):
            raise ValueError(f"Environment {ENVIRONMENT} must have a wait timer of at least 60 minutes")
        if any(rule.get("type") == "required_reviewers" and rule.get("reviewers") for rule in rules):
            raise ValueError(f"Environment {ENVIRONMENT} must not require manual reviewers")

    def dispatch(self, workflow, inputs=None):
        self.api(f"{self.root}/actions/workflows/{workflow}/dispatches",
                 body={"ref": self.default_branch, "inputs": inputs or {}})


def actual_rate_limit(summary):
    stats = summary.get("measured_request_rate") or {}
    stop = summary.get("source_stop") or {}
    return (summary.get("blocked") is True and not summary.get("preflight_skipped")
            and summary.get("block_reason") != "access_restriction"
            and (confirmed_rate_stop(stop) or type(stats.get("throttles")) is int and stats["throttles"] > 0))


def automatic_continuation_allowed(summary):
    if summary.get("automatic_continuation_allowed") is False:
        return False
    scope = summary.get("scope")
    if scope is None:
        return True  # Older full-catalog pipeline summaries predate this field.
    return (isinstance(scope, dict) and not scope.get("commanders") and not scope.get("max_commanders")
            and not scope.get("refresh") and scope.get("sample_decks") is None)


def distributed_runners(value=None):
    """Explicit repository rollout control; zero/one retains the legacy route."""
    value = os.environ.get("BUILD_STYLE_DISTRIBUTED_RUNNERS", "0") if value is None else value
    if isinstance(value, bool) or not re.fullmatch(r"\d+", str(value)) or not 0 <= int(value) <= 16:
        raise ValueError("Distributed runner count must be an integer from 0 to 16")
    return int(value)


def dispatch_collector(client, result, *, runners=None):
    count = distributed_runners(runners)
    if count >= 2:
        client.dispatch(DISTRIBUTED_COLLECTOR, {"runners": str(count), "pilot": "false"})
        result.pop("validate_power", None)  # Distributed source and power jobs run together.
        result["distributed_runners"] = count
    else:
        client.dispatch(COLLECTOR, {"validate_power": "true"} if result.get("validate_power") else None)
    result["dispatched"] = True


def block_reason(snapshot, older):
    summary = snapshot.summary
    explicit = summary.get("block_reason")
    if explicit in {"rate_limit", "access_restriction"}:
        return explicit
    if actual_rate_limit(summary):
        return "rate_limit"
    if (summary.get("measured_request_rate") or {}).get("requests_started", 0):
        return "access_restriction"
    # Older cooldown-only jobs did not retain the reason. Recover it from the
    # immediately preceding real collection attempt, never from a stored cap.
    for previous in older:
        if previous.run_id == snapshot.run_id:
            continue
        if not previous.summary.get("blocked"):
            return "unknown"
        if actual_rate_limit(previous.summary):
            return "rate_limit"
        if (previous.summary.get("measured_request_rate") or {}).get("requests_started", 0):
            return "access_restriction"
    return "unknown"


def decision(snapshot, *, now, older=(), allow_bounded=False, collect_only=False):
    if snapshot is None:
        return {"run": True, "reason": "No previous durable checkpoint"}
    summary = snapshot.summary
    if summary.get("blocked") and summary.get("block_reason") == "access_restriction":
        return {"run": False, "reason": "Source access restriction requires review" if snapshot.durable
                else "Latest checkpoint expired or is missing; saved source access restriction still requires review"}
    if not snapshot.durable:
        return {"run": False, "reason": "Latest checkpoint expired or is missing; check artifact retention and upload status"}
    if not allow_bounded and not automatic_continuation_allowed(summary):
        return {"run": False, "reason": "The previous manual or finite batch does not permit automatic continuation"}
    if summary.get("blocked"):
        expiry = timestamp(summary.get("blocked_until"))
        if expiry is None:
            return {"run": False, "reason": "Blocked source has no verified cooldown expiry"}
        if expiry > now:
            return {"run": False, "reason": "Source cooldown is still active", "retry_at": expiry.isoformat()}
        if block_reason(snapshot, older) != "rate_limit":
            return {"run": False, "reason": "Source access restriction requires review"}
        return {"run": True, "reason": "Verified rate-limit cooldown expired"}
    if summary.get("resource_limit"):
        return {"run": False, "reason": "Previous collection reached a resource limit"}
    if allow_bounded and not automatic_continuation_allowed(summary):
        return {"run": True, "reason": "An explicit collector request follows the previous bounded batch"}
    collect_only = collect_only or summary.get("collect_only") is True
    distributed = summary.get("distributed")
    if isinstance(distributed, dict):
        if distributed.get("systemic_block"):
            return {"run": False, "reason": "Distributed workers reported a systemic source restriction"}
        if summary.get("continuation_needed") is True and not summary.get("no_progress"):
            return {"run": True, "reason": "More previews are due" if collect_only
                    else "Distributed collection and power work continue together"}
        if distributed.get("missing_workers") or distributed.get("invalid_workers"):
            return {"run": False, "reason": "Distributed checkpoints need review before continuation"}
        checked = timestamp((summary.get("capacity") or {}).get("evaluated_at"))
        if checked is None or checked + timedelta(days=1) > now:
            return {"run": False, "reason": "Distributed batch is bounded, idle, or made no progress"}
    if collect_only:
        if summary.get("continuation_needed") is True and not summary.get("no_progress"):
            return {"run": True, "reason": "More previews are due"}
        checked = timestamp((summary.get("capacity") or {}).get("evaluated_at"))
        if checked and checked + timedelta(days=1) > now:
            return {"run": False, "reason": "No immediate preview work is due"}
        return {"run": True, "reason": "Check the preview queue"}
    official = summary.get("official_validation")
    if isinstance(official, dict):
        pending = official.get("pending")
        retry_at = official.get("retry_at")
        retry = timestamp(retry_at)
        checks_due = retry_at is None or retry is not None and retry <= now
        progress = any(type(official.get(key)) is int and official[key] > 0
                       for key in ("checked", "repaired_reports", "changed_reports"))
        if (type(pending) is int and pending > 0 and (progress or retry is not None and retry <= now)
                and checks_due and (not official.get("source_blocked") or retry is not None)
                and (not official.get("metadata_source_blocked") or retry is not None)):
            if summary.get("power_validation") is True:
                return {"run": True,
                        "reason": "Alternate saved EDHPowerLevel work with a source collection batch"}
            return {"run": True, "validate_power": True,
                    "reason": "Saved EDHPowerLevel deck checks or restriction repairs remain"}
    else:
        official = {}
    retry_at = official.get("retry_at")
    retry = timestamp(retry_at)
    checks_due = retry_at is None or retry is not None and retry <= now
    new_lists = (isinstance(summary.get("completed"), list) and bool(summary["completed"])
                 or type((summary.get("deck_rebuild") or {}).get("changed_deck_lists")) is int
                 and summary["deck_rebuild"]["changed_deck_lists"] > 0)
    if (new_lists and summary.get("power_validation") is not True and checks_due
            and (not official.get("source_blocked") or retry is not None)
            and (not official.get("metadata_source_blocked") or retry is not None)):
        return {"run": True, "validate_power": True, "reason": "New generated deck lists need EDHPowerLevel checks"}
    rebuild = summary.get("deck_rebuild")
    if isinstance(rebuild, dict):
        pending = rebuild.get("pending")
        metadata = rebuild.get("metadata_prefetch") or {}
        metadata_blocked = (rebuild.get("metadata_source_blocked") is True
                            or isinstance(metadata, dict) and (metadata.get("blocked") is True
                                or metadata.get("status") == "source_access_stopped"))
        progress = (any(type(rebuild.get(key)) is int and rebuild[key] > 0
                        for key in ("regenerated", "scored_reports", "power_refreshed_reports"))
                    or rebuild.get("durable_metadata_progress") is True)
        if type(pending) is int and pending > 0 and progress and not metadata_blocked:
            return {"run": True, "reason": "Saved package-deck rebuild work remains"}
    checked = timestamp((summary.get("capacity") or {}).get("evaluated_at"))
    if checked is not None:
        retry_delay = 1800 if summary.get("failures") and summary.get("no_progress") else 86400
        if summary.get("remaining_in_batch") == 0 and checked + timedelta(seconds=retry_delay) > now:
            return {"run": False, "reason": "No eligible collection work is due yet"}
    return {"run": True, "reason": "Collection work remains"}


def power_only_readiness(snapshot):
    if snapshot is None or not snapshot.durable:
        return {"run": False, "reason": "Power backfill requires a durable saved collector checkpoint"}
    if snapshot.summary.get("blocked"):
        return {"run": False, "reason": "Saved source controls remain blocked; power backfill will not replace them"}
    if snapshot.summary.get("resource_limit"):
        return {"run": False, "reason": "Previous collection reached a resource limit"}
    rebuild = snapshot.summary.get("deck_rebuild")
    if isinstance(rebuild, dict):
        metadata = rebuild.get("metadata_prefetch")
        if (rebuild.get("metadata_source_blocked") is True or isinstance(metadata, dict)
                and (metadata.get("blocked") is True or metadata.get("status") == "source_access_stopped")):
            return {"run": False, "reason": "Saved card-metadata access controls require review before backfill"}
    return {"run": True, "restore_run_id": snapshot.run_id,
            "reason": "Offline power backfill uses the saved collector checkpoint"}


def prepare_power_only_summary(snapshot, *, now):
    ready = power_only_readiness(snapshot)
    if not ready["run"] or snapshot.summary.get("preflight_skipped"):
        raise ValueError(ready["reason"] if not ready["run"] else "Skipped preflight is not a source checkpoint")
    summary = deepcopy(snapshot.summary)
    summary.update(publish_needed=False, continuation_needed=False, no_progress=True,
                   power_only=True, power_only_source_run_id=snapshot.run_id,
                   power_only_started_at=now.isoformat())
    summary.pop("deck_rebuild", None)
    return summary


def classify_outcome(summary):
    if summary.get("blocked"):
        if timestamp(summary.get("blocked_until")) is not None and (
                summary.get("block_reason") == "rate_limit" or actual_rate_limit(summary)):
            return "rate_limit_paused"
        return "failed"
    return "failed" if summary.get("failures") and summary.get("no_progress") else "success"


def publish_source(client, source, *, pending_changes=False):
    if source is None or not source.durable:
        raise ValueError("Frontend publication requires an uploaded collector checkpoint and summary")
    if not pending_changes and source.summary.get("publish_needed", bool(source.summary.get("completed"))) is not True:
        return {"publication_dispatched": False}
    if client.publication_exists(source.run_id):
        return {"publication_dispatched": False, "publication_current": True}
    client.dispatch(FRONTEND, {"source_run_id": str(source.run_id)})
    return {"publication_dispatched": True, "publication_source_run_id": source.run_id}


def repair_publication(client, source, older):
    if source.summary.get("publish_needed", bool(source.summary.get("completed"))) is True:
        return publish_source(client, source)
    # An unchanged batch still includes previous cumulative reports. If their
    # dispatch failed, publish the newest checkpoint rather than losing that
    # retry opportunity or rolling the website back to an older checkpoint.
    pending = next((previous for previous in older if previous.durable and
                    previous.summary.get("publish_needed", bool(previous.summary.get("completed"))) is True), None)
    if pending is None or client.publication_exists(pending.run_id):
        return {"publication_dispatched": False}
    return publish_source(client, source, pending_changes=True)


def queue_cooldown(client, source, *, now):
    if source is None or not source.durable:
        raise ValueError("Cooldown scheduling requires an uploaded collector checkpoint and summary")
    expiry = timestamp(source.summary.get("blocked_until"))
    if (not actual_rate_limit(source.summary) or not automatic_continuation_allowed(source.summary)
            or expiry is None or expiry <= now):
        return {"cooldown_dispatched": False}
    if client.cooldown_exists(source.run_id):
        return {"cooldown_dispatched": False, "cooldown_current": True}
    client.verify_timer()
    client.dispatch(COOLDOWN, {"source_run_id": str(source.run_id), "attempt": "0"})
    return {"cooldown_dispatched": True, "cooldown_source_run_id": source.run_id}


def recovery_plan(latest, older, *, requested_run_id, now):
    if latest is None or latest.run_id != requested_run_id or latest.durable:
        return {"run": False, "reason": "Recovery must name the latest incomplete trusted collector run"}
    if latest.summary.get("block_reason") == "access_restriction":
        return {"run": False, "reason": "Recovery cannot bypass a source access restriction"}
    known_expiry = timestamp(latest.summary.get("blocked_until"))
    if latest.summary.get("blocked_until") is not None and known_expiry is None:
        return {"run": False, "reason": "Recovery source has an invalid cooldown expiry"}
    if known_expiry is not None and known_expiry > now:
        return {"run": False, "reason": "Source cooldown is still active", "retry_at": known_expiry.isoformat()}
    if latest.summary.get("blocked"):
        expiry = timestamp(latest.summary.get("blocked_until"))
        if expiry is None or block_reason(latest, iter(older)) != "rate_limit":
            return {"run": False, "reason": "Recovery cannot bypass a source access restriction"}
        if expiry > now:
            return {"run": False, "reason": "Source cooldown is still active", "retry_at": expiry.isoformat()}
    checkpoint = next((snapshot for snapshot in older if snapshot.durable), None)
    if checkpoint is None:
        return {"run": False, "reason": "No older durable checkpoint is available for recovery"}
    if checkpoint.summary.get("block_reason") == "access_restriction":
        return {"run": False, "reason": "The restored checkpoint retains a source access restriction"}
    following = older[older.index(checkpoint) + 1:]
    ready = decision(checkpoint, now=now, older=iter(following), allow_bounded=True)
    if not ready["run"]:
        return {"run": False, "reason": f"Restored checkpoint is not ready: {ready['reason']}"}
    validated_rate_control(latest.summary.get("source_rate", {}))
    return {"run": True, "recovery_run_id": latest.run_id, "restore_run_id": checkpoint.run_id,
            "reason": "Explicit recovery from an older checkpoint with newer source controls retained"}


def validated_rate_control(value):
    if not isinstance(value, dict):
        raise ValueError("Invalid recovery source rate controls")
    for field in ("learned_rate", "observed_requests_per_second"):
        rate = value.get(field)
        if rate is not None and (isinstance(rate, bool) or not isinstance(rate, (int, float))
                                 or not math.isfinite(rate) or rate <= 0):
            raise ValueError(f"Invalid recovery {field}")
    count = value.get("throttles", 0)
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ValueError("Invalid recovery throttle count")
    return value


def merge_recovery_controls(state, summary, *, source_run_id, checkpoint_run_id, now):
    if (not isinstance(state, dict) or state.get("schema_version") != 1
            or not isinstance(state.get("commanders"), dict)):
        raise ValueError("Invalid restored collection checkpoint")
    if state.get("block_reason") == "access_restriction" or summary.get("block_reason") == "access_restriction":
        raise ValueError("Recovery cannot replace a source access restriction with a rate-limit pause")
    for checkpoint in (state, summary):
        expiry = timestamp(checkpoint.get("blocked_until"))
        if checkpoint.get("blocked_until") is not None and expiry is None:
            raise ValueError("Recovery source has an invalid cooldown expiry")
        if expiry is not None and expiry > now:
            raise ValueError("Recovery must wait for the source cooldown to expire")
    previous = validated_rate_control(state.get("source_rate", {}))
    newer = validated_rate_control(summary.get("source_rate", {}))
    merged = dict(previous)
    ceilings = [control["learned_rate"] for control in (previous, newer) if control.get("learned_rate") is not None]
    if ceilings:
        merged["learned_rate"] = min(ceilings)
    observations = [(timestamp(control.get("observed_rate_at")), control) for control in (previous, newer)
                    if control.get("observed_requests_per_second") is not None]
    observations = [(observed, control) for observed, control in observations if observed is not None]
    if observations:
        _, control = max(observations, key=lambda candidate: candidate[0])
        merged.update(observed_requests_per_second=control["observed_requests_per_second"],
                      observed_rate_at=control["observed_rate_at"])
    merged["throttles"] = max(previous.get("throttles", 0), newer.get("throttles", 0))
    throttles = [control.get("last_throttle") for control in (previous, newer)]
    throttles = [item for item in throttles if isinstance(item, dict) and timestamp(item.get("at")) is not None]
    if throttles:
        merged["last_throttle"] = max(throttles, key=lambda item: timestamp(item["at"]))
    state["source_rate"] = merged
    expiries = [value for value in (timestamp(state.get("blocked_until")), timestamp(summary.get("blocked_until")))
                if value is not None]
    if expiries:
        state["blocked_until"] = max(expiries).isoformat()
    if summary.get("blocked"):
        state["block_reason"] = "rate_limit"  # The recovery plan rejects all other block reasons.
    state["recovery"] = {"source_run_id": source_run_id, "checkpoint_run_id": checkpoint_run_id,
                         "recovered_at": now.isoformat()}


def access_review_plan(latest, *, requested_run_id, now):
    """Permit only checks of the exact latest paused checkpoint, not collection.

    The same runner must subsequently verify ordinary provider responses and
    audit the restored state before a bounded collector can use that copy.
    """
    if latest is None or latest.run_id != requested_run_id or not latest.durable:
        return {"run": False, "reason": "Access review must name the latest durable collector checkpoint"}
    if not latest.summary.get("blocked") or latest.summary.get("block_reason") != "access_restriction":
        return {"run": False, "reason": "Access review requires a saved access restriction"}
    expiry = timestamp(latest.summary.get("blocked_until"))
    if expiry is None or expiry > now:
        return {"run": False, "reason": "Access review must wait for the verified cooldown expiry"}
    return {"run": True, "restore_run_id": latest.run_id, "access_review_run_id": latest.run_id,
            "reason": "Review current ordinary provider access before one bounded collection visit"}


def coordinate(client, mode, *, now, current_run_id=None, source_run_id=None, attempt=0,
               recovery_run_id=None, access_review_run_id=None, power_only=False, route_distributed=False,
               runner_count=None, collect_only=False):
    if access_review_run_id and (mode != "preflight" or recovery_run_id or power_only or route_distributed):
        raise ValueError("Access review is an explicit bounded preflight without other recovery or power modes")
    if power_only and (mode != "preflight" or recovery_run_id):
        raise ValueError("Power-only readiness is available only for preflight without checkpoint recovery")
    if route_distributed and (mode != "preflight" or power_only or recovery_run_id):
        raise ValueError("Distributed redirection is only available for ordinary full-catalog preflight")
    if mode == "prepare-cooldown":
        # The collector dispatches immediately after immutable artifact upload,
        # before its own final bookkeeping steps finish.
        source = client.source(source_run_id, allow_uploaded=True)
        if (source is None or not source.durable or not actual_rate_limit(source.summary)
                or not automatic_continuation_allowed(source.summary)):
            return {"wait": False, "reason": "No durable rate-limit pause to resume"}
        if timestamp(source.summary.get("blocked_until")) is None:
            return {"wait": False, "reason": "No verified rate-limit expiry"}
        if attempt >= MAX_WAIT_ATTEMPTS:
            return {"wait": False, "reason": "Cooldown waiter retry bound reached; watchdog remains available"}
        if timestamp(source.summary.get("blocked_until")) <= now:
            return {"wait": False, **coordinate(client, "watchdog", now=now, current_run_id=current_run_id,
                                                 collect_only=collect_only)}
        client.verify_timer()
        return {"wait": True, "source_run_id": source.run_id, "attempt": attempt,
                "reason": "Waiting through the configured GitHub environment timer"}
    downstream = {}
    prefetched = None
    if mode == "watchdog":
        prefetched = iter(client.snapshots())
        candidate = next(prefetched, None)
        if candidate is not None and candidate.durable:
            history, prefetched = tee(prefetched)
            checks = [("cooldown", lambda: queue_cooldown(client, candidate, now=now))]
            if not collect_only and candidate.summary.get("collect_only") is not True:
                checks.insert(0, ("publication", lambda: repair_publication(client, candidate, history)))
            for name, dispatch in checks:
                try:
                    downstream.update(dispatch())
                except (ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
                    # A broken downstream route must not stop collection or
                    # prevent the independent publication/cooldown repair.
                    downstream[f"{name}_error"] = str(error)
    if client.active(excluding=current_run_id):
        return {"run": False, "reason": "A collector is already running or queued", **downstream}
    if mode == "continue":
        latest = client.source(source_run_id, allow_uploaded=True)
        snapshots = iter(())
    elif prefetched is not None:
        latest, snapshots = candidate, prefetched
    else:
        snapshots = iter(client.snapshots())
        latest = next(snapshots, None)
    interruption = None
    if mode in {"watchdog", "resume", "continue"} and (latest is None or latest.durable):
        interruption = client.interruption_guard(latest.run_id if latest is not None else None)
        if interruption and not interruption["run"]:
            return {**interruption, **downstream}
    if mode == "preflight" and access_review_run_id:
        result = access_review_plan(latest, requested_run_id=access_review_run_id, now=now)
    elif mode == "preflight" and power_only:
        result = power_only_readiness(latest)
    elif mode == "preflight" and recovery_run_id:
        result = recovery_plan(latest, list(snapshots), requested_run_id=recovery_run_id, now=now)
    else:
        result = decision(latest, now=now, older=snapshots, allow_bounded=mode == "preflight", collect_only=collect_only)
    if interruption:
        result.update({key: value for key, value in interruption.items() if key != "run"})
        if runner_count is None:
            runner_count = interruption.get("retry_runner_count")
    if mode == "resume" and result.get("retry_at"):
        if latest is not None and block_reason(latest, client.snapshots()) == "rate_limit" and attempt + 1 < MAX_WAIT_ATTEMPTS:
            client.verify_timer()
            origin = next((snapshot for snapshot in client.snapshots() if actual_rate_limit(snapshot.summary)), None)
            if origin is None:
                return result
            client.dispatch(COOLDOWN, {"source_run_id": str(origin.run_id), "attempt": str(attempt + 1)})
            result["requeued"] = True
        return result
    if mode == "preflight" and route_distributed and result["run"] and distributed_runners() >= 2:
        dispatch_collector(client, result, runners=runner_count)
        result.update(run=False, redirected=True, reason="Full-catalog collection moved to distributed workers")
    elif mode in {"watchdog", "resume", "continue"} and result["run"]:
        if mode == "continue" and (latest is None or not latest.durable):
            raise ValueError("Continuation requires the exact uploaded collector checkpoint")
        dispatch_collector(client, result, runners=runner_count)
    if latest is not None:
        result["snapshot"] = latest.summary
    return {**result, **downstream}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "watchdog", "prepare-cooldown", "resume", "continue", "outcome", "recover-control", "publish", "publication", "queue-cooldown", "prepare-power-only"))
    parser.add_argument("--repository", default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--current-run-id", type=int, default=int(os.environ.get("GITHUB_RUN_ID", "0")))
    parser.add_argument("--source-run-id", type=int)
    parser.add_argument("--attempt", type=int, default=0)
    parser.add_argument("--summary-file", type=Path)
    parser.add_argument("--recovery-run-id", type=int)
    parser.add_argument("--access-review-run-id", type=int)
    parser.add_argument("--restored-run-id", type=int)
    parser.add_argument("--state-file", type=Path)
    parser.add_argument("--power-only", action="store_true")
    parser.add_argument("--route-distributed", action="store_true")
    parser.add_argument("--distributed-runners", type=int,
                        help="Retain the current distributed generation's approved runner count on continuation")
    args = parser.parse_args()
    try:
        if not 0 <= args.attempt <= MAX_WAIT_ATTEMPTS:
            raise ValueError("Invalid cooldown attempt")
        if args.mode in {"prepare-cooldown", "resume", "continue"} and not args.source_run_id:
            raise ValueError("A source collector run is required")
        if args.recovery_run_id and args.mode not in {"preflight", "recover-control"}:
            raise ValueError("Checkpoint recovery is available only for an explicit collector request")
        if args.recovery_run_id and os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch":
            raise ValueError("Checkpoint recovery requires an explicit workflow_dispatch request")
        if args.access_review_run_id and (args.mode != "preflight" or args.access_review_run_id <= 0
                or os.environ.get("GITHUB_EVENT_NAME") != "workflow_dispatch"):
            raise ValueError("Access review requires an explicit workflow_dispatch for a positive checkpoint run")
        if args.power_only and (args.mode != "preflight" or args.recovery_run_id):
            raise ValueError("Power-only readiness is available only for preflight without checkpoint recovery")
        if args.mode == "prepare-power-only":
            if not args.source_run_id or args.source_run_id <= 0 or args.summary_file is None:
                raise ValueError("Power backfill requires the exact restored source run and a summary file")
            source = GitHub(args.repository).source(args.source_run_id)
            summary = prepare_power_only_summary(source, now=datetime.now(timezone.utc))
            args.summary_file.parent.mkdir(parents=True, exist_ok=True)
            temporary = args.summary_file.with_suffix(".power.tmp")
            temporary.write_text(json.dumps(summary, allow_nan=False), encoding="utf-8")
            temporary.replace(args.summary_file)
            result = {"prepared": True, "source_run_id": source.run_id, "power_only": True}
        elif args.mode == "outcome":
            summary = json.loads(args.summary_file.read_text(), parse_constant=reject_nonfinite)
            result = {"status": classify_outcome(summary)}
            if result["status"] == "rate_limit_paused":
                message = ("the separate cooldown timer resumes collection" if automatic_continuation_allowed(summary)
                           else "this bounded run does not restart collection automatically")
                print(f"::notice::Rate-limit cooldown is active. Progress is saved; {message}.")
        elif args.mode in {"publish", "publication", "queue-cooldown"}:
            if args.mode == "publication" and args.source_run_id is None:
                result = {"publish": True}
            else:
                if args.source_run_id is None or args.source_run_id <= 0:
                    raise ValueError("A valid collector source run is required")
                client = GitHub(args.repository)
                source = client.source(args.source_run_id, allow_uploaded=True)
                if args.mode == "publish":
                    result = publish_source(client, source)
                elif args.mode == "queue-cooldown":
                    result = queue_cooldown(client, source, now=datetime.now(timezone.utc))
                elif source is None or not source.durable:
                    raise ValueError("Frontend publication source is not a trusted uploaded collector checkpoint")
                else:
                    # An explicit validated dispatch may repair a missed prior
                    # publication using this newer cumulative checkpoint.
                    result = {"publish": True, "source_run_id": source.run_id}
        elif args.mode == "recover-control":
            if not args.recovery_run_id or not args.restored_run_id or args.state_file is None:
                raise ValueError("Recovery requires the interrupted run, restored run and state file")
            client = GitHub(args.repository)
            snapshots = iter(client.snapshots())
            latest = next(snapshots, None)
            now = datetime.now(timezone.utc)
            plan = recovery_plan(latest, list(snapshots), requested_run_id=args.recovery_run_id, now=now)
            if not plan.get("run") or plan["restore_run_id"] != args.restored_run_id:
                raise ValueError("Restored checkpoint does not match the reviewed recovery plan")
            state = json.loads(args.state_file.read_text(encoding="utf-8"), parse_constant=reject_nonfinite)
            merge_recovery_controls(state, latest.summary, source_run_id=latest.run_id,
                                    checkpoint_run_id=args.restored_run_id, now=now)
            temporary = args.state_file.with_suffix(".recovery.tmp")
            temporary.write_text(json.dumps(state, allow_nan=False, separators=(",", ":")), encoding="utf-8")
            temporary.replace(args.state_file)
            result = {"recovered": True, "source_run_id": latest.run_id, "checkpoint_run_id": args.restored_run_id}
        else:
            result = coordinate(GitHub(args.repository), args.mode, now=datetime.now(timezone.utc),
                current_run_id=args.current_run_id, source_run_id=args.source_run_id, attempt=args.attempt,
                recovery_run_id=args.recovery_run_id, power_only=args.power_only,
                access_review_run_id=args.access_review_run_id,
                route_distributed=args.route_distributed, runner_count=args.distributed_runners,
                collect_only=os.environ.get("BUILD_STYLE_COLLECT_ONLY") == "true")
        snapshot = result.pop("snapshot", {})
        if args.mode == "preflight" and not result["run"] and args.summary_file is not None:
            snapshot.update(publish_needed=False, continuation_needed=False, preflight_skipped=True,
                            measured_request_rate=None, preflight_reason=result["reason"])
            args.summary_file.parent.mkdir(parents=True, exist_ok=True)
            args.summary_file.write_text(json.dumps(snapshot, allow_nan=False), encoding="utf-8")
        output_path = os.environ.get("GITHUB_OUTPUT")
        if output_path:
            with open(output_path, "a", encoding="utf-8") as output:
                for key, value in result.items():
                    output.write(f"{key}={str(value).lower() if isinstance(value, bool) else value}\n")
        print(json.dumps(result, allow_nan=False))
        return 1 if result.get("publication_error") or result.get("cooldown_error") else 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"::error::{error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
