"""Distributed workflow contracts: owned inputs, real VMs and one publisher."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import textwrap

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/collect-distributed-build-styles.yml"
LEGACY = ROOT / ".github/workflows/build-commander-styles.yml"


def step(name):
    lines = []
    for line in WORKFLOW.read_text().split(f"      - name: {name}\n", 1)[1].splitlines():
        if line.strip() and len(line) - len(line.lstrip()) < 8:
            break
        lines.append(line)
    body = "\n".join(lines)
    script = (textwrap.dedent(body.split("        run: |\n", 1)[1]) if "        run: |\n" in body
              else body.split("        run: ", 1)[1].splitlines()[0] if "        run: " in body else "")
    return body, script


def test_distributed_workflow_uses_real_vm_matrix_and_separate_parallel_power_job():
    workflow = WORKFLOW.read_text()
    assert "group: commander-build-style-samples" in workflow
    assert "cancel-in-progress: false" in workflow
    collect = workflow.split("  collect:\n", 1)[1].split("  power:\n", 1)[0]
    assert "runs-on: ubuntu-24.04" in collect
    assert "bash scripts/install_playwright_browser.sh webkit" in collect
    assert "max-parallel: 16" in collect and "fail-fast: false" in collect
    assert "matrix: ${{ fromJSON(needs.plan.outputs.matrix) }}" in collect
    power = workflow.split("  power:\n", 1)[1].split("  merge:\n", 1)[0]
    assert "needs: plan" in power and "needs: collect" not in power
    assert "inputs.pilot != true" in power
    assert "--workers 2" in power and "--max-runtime-seconds 1800" in power
    assert "needs: [plan, collect, power, recover]" in workflow
    assert "if: always() && ((needs.plan.result == 'success'" in workflow


def test_preparation_has_three_hours_without_changing_source_work_budgets():
    workflow = WORKFLOW.read_text()
    preparation = workflow.split("  plan:\n", 1)[1].split("  collect:\n", 1)[0]
    assert "    timeout-minutes: 180" in preparation
    source = workflow.split("  collect:\n", 1)[1].split("  power:\n", 1)[0]
    assert "    timeout-minutes: 360" in source
    assert "900 if pilot else 5400" in preparation
    merging = workflow.split("  merge:\n", 1)[1]
    assert "    timeout-minutes: 120" in merging
    assert "python -u scripts/distributed_build_styles.py merge" in merging


def test_canonical_runs_and_weekly_checkpoint_backups_keep_two_months_of_decklists():
    for name in ("Upload the single canonical cumulative checkpoint", "Upload the canonical summary and pilot evidence",
                 "Save the recovered checkpoint", "Save the recovery summary",
                 "Upload the restored canonical checkpoint", "Upload the preserved access-hold summary"):
        body, _ = step(name)
        assert "retention-days: 60" in body
    for workflow, artifact in ((LEGACY, "build-styles-${{ env.SAMPLE_DATE }}-${{ github.run_id }}"),
                               (LEGACY, "build-style-summary-${{ github.run_id }}"),
                               (ROOT / ".github/workflows/update-data-and-deploy-full.yml", "processed-data-${{ env.SNAPSHOT_DATE }}")):
        blocks = re.split(r"^      - name: ", workflow.read_text(), flags=re.M)
        assert any(f"name: {artifact}\n" in block and "retention-days: 60" in block for block in blocks)
    worker, _ = step("Upload only this VM's durable results and evidence")
    assert "retention-days: 1" in worker


def test_watchdog_checks_collector_completion_and_deployment_without_waiting_for_cron():
    watchdog = (ROOT / ".github/workflows/watch-build-styles.yml").read_text()
    assert "  workflow_run:" in watchdog and "    types: [completed]" in watchdog
    assert 'workflows: ["Update commander build styles", "Collect commander builds on distributed runners"]' in watchdog
    assert "head_branch == github.event.repository.default_branch" in watchdog
    assert "head_repository.full_name == github.repository" in watchdog
    assert "!startsWith(github.event.workflow_run.event, 'pull_request')" in watchdog
    assert "  push:" in watchdog and "scripts/coordinate_build_styles.py" in watchdog
    assert 'cron: "7,17,27,37,47,57 * * * *"' in watchdog
    assert "cancel-in-progress: false" in watchdog
    assert "run: python3 scripts/coordinate_build_styles.py watchdog" in watchdog
    for name in ("watch-build-styles.yml", "resume-build-styles.yml", "build-commander-styles.yml",
                 "collect-distributed-build-styles.yml"):
        assert "  checks: read" in (ROOT / ".github/workflows" / name).read_text()


def test_metadata_pacing_is_divided_across_source_vms_and_power_vm():
    workflow = WORKFLOW.read_text()
    _, plan = step("Get the current index and partition commander ownership")
    assert 'metadata_delay_seconds={(runners + 1) / 5}' in plan
    assert "metadata_delay_seconds: ${{ steps.plan.outputs.metadata_delay_seconds }}" in workflow
    for job, following in (("collect", "power"), ("power", "merge")):
        body = workflow.split(f"  {job}:\n", 1)[1].split(f"  {following}:\n", 1)[0]
        assert "BUILD_STYLE_METADATA_REQUEST_DELAY_SECONDS: ${{ needs.plan.outputs.metadata_delay_seconds }}" in body


def test_edhrec_source_workers_share_a_fixed_budget_in_production():
    from edhrec_affinity.build_styles.sources import edhrec_worker_rate

    for runners in (1, 2, 16):
        assert runners * edhrec_worker_rate(40, runners) == 1
        assert runners * edhrec_worker_rate(.02, runners) <= 1
    _, plan = step("Get the current index and partition commander ownership")
    assert 'edhrec_worker_rate(float(os.environ["REQUESTS_PER_SECOND"]), manifest["runners"])' in plan
    assert "REQUESTS_PER_SECOND: ${{ needs.plan.outputs.request_rate }}" in WORKFLOW.read_text()


def test_each_vm_downloads_only_its_owned_shard_and_shared_metadata():
    workflow = WORKFLOW.read_text()
    collect = workflow.split("  collect:\n", 1)[1].split("  power:\n", 1)[0]
    assert "distributed-base-" not in collect
    assert "name: distributed-input-${{ github.run_id }}-${{ matrix.id }}" in collect
    assert "name: distributed-shared-${{ github.run_id }}" in collect
    assert "--commander-index data/distributed-shared/owned-commander-index.json" in collect
    assert 'owned = set(worker["commanders"])' in collect
    assert 'if row["commander_slug"] in owned' in collect
    assert "--manifest data/distributed-shared/manifest.json --worker" in collect
    assert "--exit-code" in collect


def test_only_merger_and_explicit_offline_recovery_upload_canonical_restore_candidates():
    workflow = WORKFLOW.read_text()
    names = re.findall(r"^          name: (.+)$", workflow, re.M)
    canonical = [name for name in names if name.startswith("build-styles-")]
    assert canonical == ["build-styles-recovered-${{ github.run_id }}", "build-styles-paused-${{ github.run_id }}",
                         "build-styles-distributed-${{ github.run_id }}"]
    for worker in range(16):
        assert f"name: distributed-input-${{{{ github.run_id }}}}-{worker}" in workflow
    merger = workflow.split("  merge:\n", 1)[1]
    recovery = workflow.split("  recover-expired:\n", 1)[1].split("  merge:\n", 1)[0]
    assert "inputs.expired_checkpoint_run_id != ''" in recovery
    assert recovery.index("Save the recovered checkpoint") < recovery.index("Start a ten-minute collection batch")
    assert "distributed-input-${{ github.run_id }}-*" not in merger
    assert "distributed_merge_inputs.py restore" in merger
    assert "--inputs data/distributed-inputs" in merger
    assert "--generation" in merger
    assert merger.index("Merge only each machine's assigned commander state") < merger.index(
        "Upload the single canonical cumulative checkpoint") < merger.index("Publish the immutable distributed checkpoint")
    upload = workflow.split("      - name: Upload the canonical summary and pilot evidence\n", 1)[1].split(
        "      - name:", 1)[0]
    paths = re.findall(r"^            (data/.+)$", upload, re.M)
    assert paths and all(Path(path).parent.as_posix() == "data/build-style-artifact" for path in paths)


def test_weekly_checkpoint_recovery_runs_without_collecting_or_dispatching():
    workflow = WORKFLOW.read_text()
    for job, next_job in (("plan", "collect"), ("recover", "recover-expired"), ("recover-expired", "restore-paused")):
        block = workflow.split(f"  {job}:\n", 1)[1].split(f"  {next_job}:\n", 1)[0]
        assert "inputs.recovery_weekly_run_id == ''" in block.split("runs-on:", 1)[0]
    body = workflow.split("  restore-paused:\n", 1)[1].split("  merge:\n", 1)[0]
    assert "recover_paused_build_styles.py" in body and "actions: read" in body
    assert "gh workflow run" not in body and "playwright" not in body
    assert "restore-paused" not in workflow.split("  merge:\n", 1)[1]


def test_rate_cooldown_is_scheduled_only_after_durable_source_controls_are_uploaded():
    workflow = WORKFLOW.read_text()
    queue, _ = step("Queue a confirmed rate-limit cooldown when collection paused")
    assert "steps.checkpoint.outcome == 'success' && steps.summary.outcome == 'success'" in queue
    assert "env.PILOT != 'true'" in queue
    assert "coordinate_build_styles.py queue-cooldown" in queue
    assert workflow.index("Upload the canonical summary and pilot evidence") < workflow.index(
        "Queue a confirmed rate-limit cooldown when collection paused")


def test_machine_evidence_and_checkpoint_upload_survive_collection_failure():
    body, _ = step("Collect and analyze this owned commander queue")
    assert "continue-on-error: true" in body
    body, script = step("Capture final public egress and checkpoint owned results")
    assert "if: always() && steps.extract.outcome == 'success'" in body
    assert "--phase after" in script and "--exit-code" in script
    body, _ = step("Upload only this VM's durable results and evidence")
    assert "if: always() && steps.extract.outcome == 'success'" in body
    assert "path: data/distributed-result/" in body


def test_initial_machine_evidence_is_small_available_early_and_cannot_block_source_work():
    workflow = WORKFLOW.read_text()
    capture, _ = step("Capture this machine's initial public egress")
    assert "continue-on-error: true" in capture
    upload, _ = step("Upload early machine identity evidence")
    assert "if: always() && steps.extract.outcome == 'success'" in upload
    assert "continue-on-error: true" in upload
    assert "name: distributed-machine-${{ github.run_id }}-${{ matrix.id }}" in upload
    assert "path: data/distributed-result/egress-before.json" in upload
    assert "if-no-files-found: warn" in upload
    assert workflow.index("Capture this machine's initial public egress") < workflow.index(
        "Upload early machine identity evidence") < workflow.index("Collect and analyze this owned commander queue")
    _, checkpoint = step("Capture final public egress and checkpoint owned results")
    assert '|| echo "::warning::Final egress capture failed' in checkpoint


def test_pilot_is_two_machines_bounded_and_requires_explicit_review_for_scale_up():
    workflow = WORKFLOW.read_text()
    _, script = step("Get the current index and partition commander ownership")
    assert "pilot and runners != 2" in script
    assert "900 if pilot else 5400" in script
    assert "pilot and seconds > 1800" in script
    body, script = step("Assess the two-machine pilot without automatically increasing runners")
    assert "env.PILOT == 'true'" in body
    assert "check_distributed_pilot.py assess" in script
    body, script = step("Continue approved full collection from this uploaded generation")
    assert "env.PILOT != 'true'" in body
    assert '--distributed-runners "${{ needs.recover.outputs.runners || needs.plan.outputs.runners }}"' in script
    assert "actions/variables" not in workflow


def test_merge_only_recovery_skips_source_jobs_and_publishes_a_new_durable_checkpoint():
    workflow = WORKFLOW.read_text()
    plan = workflow.split("  plan:\n", 1)[1].split("  collect:\n", 1)[0]
    assert "if: inputs.recover_run_id == ''" in plan
    recovery = workflow.split("  recover:\n", 1)[1].split("  merge:\n", 1)[0]
    assert "if: inputs.recover_run_id != ''" in recovery
    assert "check-recovery" in recovery and "--fetch" not in recovery
    merger = workflow.split("  merge:\n", 1)[1]
    assert "needs.recover.result == 'success'" in merger
    assert 'generation "${SOURCE_RUN_ID}"' in merger
    assert "name: build-styles-distributed-${{ github.run_id }}" in merger
    assert "recovered_from_run_id" in merger


@pytest.mark.skipif(not shutil.which("bash"), reason="Requires bash")
def test_worker_shell_invokes_owned_minimum_200_uncapped_pipeline_with_bounded_watchdog(tmp_path):
    _, script = step("Collect and analyze this owned commander queue")
    for name, program in {
        "python": 'import json,sys; print(json.dumps(sys.argv[1:]))',
        "timeout": 'import os,sys; assert sys.argv[1:4]==["--signal=INT","--kill-after=30s","1080s"]; os.execvp(sys.argv[4],sys.argv[4:])',
    }.items():
        executable = tmp_path / name
        executable.write_text(f"#!{sys.executable}\n{program}\n")
        executable.chmod(0o755)
    result = subprocess.run(["bash", "-euo", "pipefail", "-c", script], capture_output=True, text=True,
        env={**os.environ, "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"], "STYLES_DIR": "owned/styles",
             "COLLECT_SECONDS": "900", "REQUESTS_PER_SECOND": "1.318359375"})
    assert result.returncode == 0, result.stderr
    args = json.loads(result.stdout)
    for flag, expected in {"--min-total-decks": "200", "--sample-decks": "all", "--max-components": "all",
                           "--workers": "2", "--preview-workers": "16", "--analysis-workers": "2",
                           "--max-runtime-seconds": "900", "--worker-grace-seconds": "120",
                           "--requests-per-second": "1.318359375",
                           "--commander-index": "data/distributed-shared/owned-commander-index.json"}.items():
        assert args[args.index(flag) + 1] == expected


@pytest.mark.skipif(not shutil.which("bash"), reason="Requires bash")
def test_all_embedded_distributed_shell_steps_have_valid_syntax():
    workflow = WORKFLOW.read_text()
    for block in workflow.split("        run: |\n")[1:]:
        lines = []
        for line in block.splitlines():
            if line.strip() and not line.startswith("          "):
                break
            lines.append(line[10:])
        script = re.sub(r"\$\{\{.*?\}\}", "test-value", "\n".join(lines))
        result = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert result.returncode == 0, result.stderr


def test_legacy_debug_routes_and_watchdog_inherit_distributed_rollout_setting():
    workflow = LEGACY.read_text()
    preflight = workflow.split("      - name: Check active collectors and source cooldown\n", 1)[1].split(
        "      - name: Retain a skipped-run summary", 1)[0]
    assert "--route-distributed" in preflight
    assert '-z "${RECOVERY_RUN_ID}"' in preflight and '-z "${COMMANDER_SLUGS:-}"' in preflight
    assert '"${MAX_COMMANDERS:-0}" == "0"' in preflight
    assert '"${SAMPLE_DECKS:-all}" == "all"' in preflight
    assert "coordinate_build_styles.py continue --source-run-id" in workflow
    for name in ("build-commander-styles.yml", "watch-build-styles.yml", "resume-build-styles.yml"):
        assert "vars.BUILD_STYLE_DISTRIBUTED_RUNNERS" in (ROOT / ".github/workflows" / name).read_text()


def test_owned_deck_upgrades_are_cache_only_bounded_and_precede_checkpoint():
    body, script = step("Upgrade saved decks in this owned shard")
    assert "steps.collect.outcome == 'success'" in body and "inputs.pilot != true" in body
    assert "continue-on-error: true" in body
    assert '--build-styles-dir "${STYLES_DIR}"' in script
    assert all(option in script for option in ("--only-outdated", "--current-discovery-only", "--max-runtime-seconds 900"))
    assert "--fetch-metadata" not in script and "--scores-only" not in script
    workflow = WORKFLOW.read_text()
    assert workflow.index("      - name: Collect and analyze this owned commander queue") < workflow.index(
        "      - name: Upgrade saved decks in this owned shard") < workflow.index(
        "      - name: Capture final public egress and checkpoint owned results")
