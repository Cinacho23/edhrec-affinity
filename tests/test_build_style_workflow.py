"""Regression checks for source-paced collection and honest workflow outcomes."""

import json
import glob
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import textwrap

import pytest


ROOT = Path(__file__).resolve().parents[1]
COLLECTOR = ROOT / ".github/workflows/build-commander-styles.yml"
DEPLOY = ROOT / ".github/workflows/deploy-frontend.yml"
pytestmark = pytest.mark.skipif(not shutil.which("bash"), reason="Requires bash")


def step(path, name):
    lines = []
    for line in path.read_text().split(f"      - name: {name}\n", 1)[1].splitlines():
        if line.strip() and len(line) - len(line.lstrip()) < 8:
            break
        lines.append(line)
    body = "\n".join(lines)
    script = (textwrap.dedent(body.split("        run: |\n", 1)[1]) if "        run: |\n" in body
              else body.split("        run: ", 1)[1].splitlines()[0])
    return body, script


def stub(tmp_path, name, program):
    path = tmp_path / name
    path.write_text(f"#!{sys.executable}\n" + textwrap.dedent(program))
    path.chmod(0o755)


def stub_timeout(tmp_path):
    # macOS has no GNU timeout. Exercise the enclosed command while the
    # watchdog's signal, duration and step ceilings are checked separately.
    stub(tmp_path, "timeout", """\
        import os, sys
        args = sys.argv[1:]
        assert args[:2] == ["--signal=INT", "--kill-after=30s"]
        assert args[2] in {"35m", "21m", "32m"}
        os.execvp(args[3], args[3:])
    """)


def test_scheduled_collection_uses_source_freshness_without_a_completion_deadline(tmp_path):
    _, script = step(COLLECTOR, "Continue the resumable catalog queue")
    stub_timeout(tmp_path)
    stub(tmp_path, "python", """\
        import json, sys
        print(json.dumps(sys.argv[1:]))
    """)
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], text=True, capture_output=True,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "STYLES_DIR": "data/styles", "SAMPLE_DATE": "2026-10-22", "MAX_COMMANDERS": "0",
             "REQUESTS_PER_SECOND": "0.8",
             "COMMANDER_SLUGS": "", "REFRESH_PREVIEWS": "false"})
    assert result.returncode == 0, result.stderr
    args = json.loads(result.stdout)
    assert args[args.index("--freshness-target-hours") + 1] == "96"
    assert args[args.index("--max-runtime-seconds") + 1] == "1800"
    assert args[args.index("--worker-grace-seconds") + 1] == "120"
    assert args[args.index("--workers") + 1] == "2"
    assert args[args.index("--preview-workers") + 1] == "16"
    assert "--collect-only" in args
    assert all(flag not in args for flag in ("--sample-decks", "--max-components", "--analysis-workers", "--target-completion-hours"))
    assert "reset_target" not in COLLECTOR.read_text()


def test_failed_collection_fails_workflow_after_uploading_checkpoints():
    body, script = step(COLLECTOR, "Fail the run after preserving collection progress")
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], text=True, capture_output=True)
    assert result.returncode == 1
    assert "steps.collect_styles.outcome == 'failure'" in body
    assert "steps.collection_status.outputs.status != 'rate_limit_paused'" in body
    workflow = COLLECTOR.read_text()
    assert workflow.index("      - name: Upload collection summary") < workflow.index(
        "      - name: Fail the run after preserving collection progress")
    assert workflow.index("      - name: Upload cumulative build-style samples") < workflow.index(
        "      - name: Fail the run after preserving collection progress")


@pytest.mark.parametrize("maximum", [None, "all", "0", "64"])
def test_pipeline_cli_has_no_default_completion_deadline(tmp_path, maximum):
    index = tmp_path / "index.json"
    index.write_text("[]")
    ceiling = [] if maximum is None else ["--max-components", maximum]
    result = subprocess.run([sys.executable, str(ROOT / "scripts/build_site_build_styles.py"),
        "--pipeline", "--dry-run", "--commander-index", str(index), "--output-dir", str(tmp_path / "styles"), *ceiling],
        text=True, capture_output=True)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["target_completion_hours"] is None
    assert summary["capacity"]["deadline_at"] is None
    assert summary["deadline_target_met"] is None
    assert summary["freshness_target_hours"] == 96
    assert summary["model_policy"]["max_components"] == (64 if maximum == "64" else None)


def test_watchdog_and_free_cooldown_waiter_are_separate_from_the_collector():
    watchdog = (ROOT / ".github/workflows/watch-build-styles.yml").read_text()
    waiter = (ROOT / ".github/workflows/resume-build-styles.yml").read_text()
    collector = COLLECTOR.read_text()
    assert 'cron: "7,17,27,37,47,57 * * * *"' in watchdog
    assert "restore-build-styles" not in watchdog and "pip install" not in watchdog
    assert "schedule:" not in collector
    assert "name: build-style-cooldown" in waiter and "deployment: false" in waiter
    assert "prepare-cooldown" in waiter and " resume " in waiter
    assert "sleep" not in collector and "sleep" not in waiter


def test_batch_cli_rejects_a_lower_minimum_before_reading_the_catalog():
    result = subprocess.run([sys.executable, str(ROOT / "scripts/build_site_build_styles.py"),
                             "--min-total-decks", "0", "--dry-run"], text=True, capture_output=True)
    assert result.returncode == 2
    assert "at least 200" in result.stderr


def test_checkpoint_upload_keeps_durable_inputs_and_excludes_mutable_scratch(tmp_path):
    root = tmp_path / "styles"
    retained = {"commander-a.json", "_collection/state.json", "_collection/previews/a.json.gz",
                "_collection/evidence/a.json.gz", "_collection/sources/a/base.json"}
    scratch = {"_collection/sources/a/previews/deck.rsc", "_collection/sources/a/previews/deck.rsc.meta.json",
               "_collection/sources/a/previews/nested/deck.json", "_collection/analyzed/a/report.json",
               "_collection/state.json.tmp", "_collection/evidence/a.tmp"}
    for relative in retained | scratch:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("test")
    body = COLLECTOR.read_text().split("      - name: Upload cumulative build-style samples\n", 1)[1]
    patterns = body.split("          path: |\n", 1)[1].split("          if-no-files-found:", 1)[0]
    included = set()
    for pattern in textwrap.dedent(patterns).splitlines():
        exclude = pattern.startswith("!")
        pattern = pattern.lstrip("!").replace("${{ env.STYLES_DIR }}", str(root))
        matches = [Path(path) for path in glob.glob(pattern, recursive=True)]
        files = {child for path in matches for child in ([path] if path.is_file() else path.rglob("*")) if child.is_file()}
        included = included - files if exclude else included | files
    assert {str(path.relative_to(root)) for path in included} == retained


def test_explicit_recovery_pins_restore_and_merges_source_controls_before_collection():
    workflow = COLLECTOR.read_text()
    assert "      recovery_run_id:" in workflow
    assert "run-id: ${{ needs.preflight.outputs.restore_run_id }}" in workflow
    restore = workflow.index("      - name: Restore accumulated build-style samples")
    merge = workflow.index("      - name: Preserve newer source limits during explicit checkpoint recovery")
    collect = workflow.index("      - name: Continue the resumable catalog queue")
    assert restore < merge < collect
    _, script = step(COLLECTOR, "Preserve newer source limits during explicit checkpoint recovery")
    assert "recover-control" in script and "--restored-run-id" in script


def test_access_review_pins_exact_checkpoint_and_preserves_failed_probe_summary():
    workflow = COLLECTOR.read_text()
    review, script = step(COLLECTOR, "Review current provider access before one bounded collection visit")
    assert "continue-on-error" not in review
    assert '"${RESTORED_RUN_ID}" == "${ACCESS_REVIEW_RUN_ID}"' in script
    assert '--name "build-style-summary-${ACCESS_REVIEW_RUN_ID}"' in script
    assert script.index("cp data/build-style-artifact/access-review-source/build_style_batch.json") < script.index("python scripts/review_build_style_access.py")
    assert "--expected-state-sha256" in script and "--summary-file" in script
    assert "data/build-style-artifact/access-review.json" in workflow
    assert "scripts/rebuild_generated_decks.py" not in workflow
    assert "scripts/validate_generated_decks.py" not in workflow


def test_access_review_collection_is_one_commander_one_stream_and_ten_minutes(tmp_path):
    _, script = step(COLLECTOR, "Continue the resumable catalog queue")
    stub_timeout(tmp_path)
    stub(tmp_path, "python", "import json,sys; print(json.dumps(sys.argv[1:]))")
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], text=True, capture_output=True,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "STYLES_DIR": "saved/styles", "SAMPLE_DATE": "2026-11-01", "MAX_COMMANDERS": "0",
             "REQUESTS_PER_SECOND": "0.8",
             "COMMANDER_SLUGS": "", "REFRESH_PREVIEWS": "false", "ACCESS_REVIEW_RUN_ID": "123"})
    assert result.returncode == 0, result.stderr
    args = json.loads(result.stdout)
    assert "--collect-only" in args
    for flag, value in {"--max-commanders": "1", "--max-runtime-seconds": "600", "--workers": "1",
                        "--preview-workers": "1"}.items():
        assert args[args.index(flag) + 1] == value


@pytest.mark.parametrize("extra, accepted", [({}, True), ({"REFRESH_PREVIEWS": "true"}, False),
    ({"RECOVERY_RUN_ID": "123"}, False), ({"COMMANDER_SLUGS": "a"}, False), ({"MAX_COMMANDERS": "2"}, False)])
def test_access_review_preflight_cannot_redirect_to_distributed_or_mix_modes(tmp_path, extra, accepted):
    _, script = step(COLLECTOR, "Check active collectors and source cooldown")
    stub(tmp_path, "python3", "import json,sys; print(json.dumps(sys.argv[1:]))")
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], text=True, capture_output=True,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "ACCESS_REVIEW_RUN_ID": "123", "RECOVERY_RUN_ID": "", "COMMANDER_SLUGS": "",
             "MAX_COMMANDERS": "0", "REFRESH_PREVIEWS": "false", **extra})
    assert (result.returncode == 0) is accepted
    if accepted:
        args = json.loads(result.stdout)
        assert args[-2:] == ["--access-review-run-id", "123"] and "--route-distributed" not in args


def test_frontend_routes_an_explicit_source_to_validated_publication_helper(tmp_path):
    _, script = step(DEPLOY, "Inspect collection summary")
    stub(tmp_path, "python3", """\
        import json, sys
        print(json.dumps(sys.argv[1:]))
    """)
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], text=True, capture_output=True,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
             "SOURCE_RUN_ID": "123"})
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == ["scripts/coordinate_build_styles.py", "publication", "--source-run-id", "123"]
    assert "workflow_run:" not in DEPLOY.read_text()
    assert "workflow_dispatch:" in DEPLOY.read_text() and "  push:" in DEPLOY.read_text()


def test_watch_refresh_requires_both_uploads_and_failure_does_not_stop_source_continuation():
    body, script = step(COLLECTOR, "Refresh Commander Watch from the saved checkpoint")
    assert "steps.checkpoint.outcome == 'success'" in body
    assert "steps.collection_summary.outcome == 'success'" in body
    assert "continue-on-error: true" in body
    assert "gh workflow run update-commander-watch.yml" in script
    assert "collection_source_run_id" in script
    workflow = COLLECTOR.read_text()
    assert workflow.index("      - name: Continue from the uploaded checkpoint") < workflow.index(
        "      - name: Report a Commander Watch refresh failure")


def test_cooldown_dispatch_uses_the_token_exception_after_both_durable_uploads():
    body, script = step(COLLECTOR, "Schedule a saved rate-limit cooldown")
    assert "steps.checkpoint.outcome == 'success'" in body
    assert "steps.collection_summary.outcome == 'success'" in body
    assert "continue-on-error: true" in body
    assert "GH_TOKEN: ${{ github.token }}" in body
    assert 'queue-cooldown --source-run-id "${GITHUB_RUN_ID}"' in script
    waiter = (ROOT / ".github/workflows/resume-build-styles.yml").read_text()
    assert "workflow_run:" not in waiter and "workflow_dispatch:" in waiter
    assert "SOURCE_RUN_ID: ${{ inputs.source_run_id }}" in waiter
    assert "Resume collector #{0} after cooldown (attempt {1})" in waiter


def test_work_stage_leaves_time_for_checkpoint_upload_before_the_job_deadline():
    workflow = COLLECTOR.read_text()
    build = workflow.split("  build:\n", 1)[1]
    job_minutes = int(re.search(r"^    timeout-minutes: (\d+)$", build, re.M)[1])
    collect, script = step(COLLECTOR, "Continue the resumable catalog queue")
    work_minutes = int(re.search(r"^        timeout-minutes: (\d+)$", collect, re.M)[1])
    assert job_minutes - work_minutes >= 30
    assert "timeout --signal=INT --kill-after=30s 35m python" in script and "continue-on-error: true" in collect
    checkpoint = workflow.split("      - name: Upload cumulative build-style samples\n", 1)[1].split(
        "      - name: Upload collection summary", 1)[0]
    assert "if: always()" in checkpoint
    assert "timeout-minutes: 15" in checkpoint
    assert "compression-level: 1" in checkpoint
