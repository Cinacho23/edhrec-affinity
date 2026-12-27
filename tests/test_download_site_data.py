import importlib.util
import json
from pathlib import Path
from urllib.error import HTTPError

import brotli
import pytest


SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "download_site_data.py"
spec = importlib.util.spec_from_file_location("download_site_data", SCRIPT_PATH)
download_module = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(download_module)


def remote_files(manifest):
    return {
        "site_manifest.json": manifest,
        "leaderboard/index.json": {"pages": []},
        "commanders/index.json": [],
        "tags/index.json": [],
        "theme-brackets/index.json": [],
        "sets/index.json": [],
    }


@pytest.mark.parametrize("include_quirky", [False, True])
def test_download_list_includes_complete_reports_advertised_by_the_manifest(
    monkeypatch, tmp_path, include_quirky
):
    manifest = {
        "summary_files": {"analysis": "summaries/analysis_summary.json"},
        "theme_report_export": {"file": "theme-report.json"},
    }
    if include_quirky:
        # Follow the advertised path rather than requiring a hard-coded name.
        manifest["quirky_builds_export"] = {"file": "reports/quirky-builds.json"}
    files = remote_files(manifest)
    monkeypatch.setattr(download_module, "fetch_json", lambda base_url, path: files[path])

    paths = download_module.build_download_list("https://example.test/", tmp_path)

    expected = {"summaries/analysis_summary.json", "theme-report.json"}
    if include_quirky:
        expected.add("reports/quirky-builds.json")
    assert set(paths) == expected
    assert json.loads((tmp_path / "site_manifest.json").read_text()) == manifest


def test_site_download_writes_quirky_dataset_for_a_fresh_local_checkout(monkeypatch, tmp_path):
    manifest = {"quirky_builds_export": {"file": "quirky-builds.json"}}
    report = {
        "schema_version": 1,
        "coverage": "all_observed_commander_tags",
        "row_fields": ["commander_slug", "theme_affinity_adjusted_pct"],
        "commanders": [],
        "themes": [],
    }
    files = {**remote_files(manifest), "quirky-builds.json": report}
    monkeypatch.setattr(download_module, "fetch_json", lambda base_url, path: files[path])

    download_module.download_site_data("https://example.test", tmp_path)

    assert json.loads((tmp_path / "quirky-builds.json").read_text()) == report


def test_site_download_follows_the_pages_manifest_to_its_pinned_data_host(monkeypatch, tmp_path):
    external = "https://abcdef01-edhrec-affinity-data.example.workers.dev/data/latest"
    files = {**remote_files({"quirky_builds_export": {"file": "quirky-builds.json"}}), "quirky-builds.json": {"commander": "test"}}
    calls = []

    def fetch(base, path):
        calls.append((base, path))
        if len(calls) == 1:
            return {"data_base_url": external}
        assert base == external + "/"
        return files[path]

    monkeypatch.setattr(download_module, "fetch_json", fetch)
    download_module.download_site_data("https://example.test", tmp_path)
    assert json.loads((tmp_path / "quirky-builds.json").read_text()) == {"commander": "test"}


def test_downloads_brotli_site_data_when_plain_resource_is_absent(monkeypatch):
    report = {"packages": [1, 2, 3], "primer": "[[Éowyn, Shieldmaiden]]", "score": 6.71}
    calls = []

    def fetch(url):
        calls.append(url)
        if not url.endswith(".br"):
            raise HTTPError(url, 404, "Missing", {}, None)
        return brotli.compress(json.dumps(report).encode()), ""

    monkeypatch.setattr(download_module, "fetch_bytes", fetch)
    assert download_module.fetch_json("https://example.test/", "report.json") == report
    assert calls == ["https://example.test/report.json", "https://example.test/report.json.br"]


def test_download_does_not_mask_encoded_corruption_or_service_failure(monkeypatch):
    def corrupt(url):
        return (b"<!doctype html><html>Shell</html>" if not url.endswith(".br") else b"corrupt"), ""

    monkeypatch.setattr(download_module, "fetch_bytes", corrupt)
    with pytest.raises(brotli.error):
        download_module.fetch_json("https://example.test/", "report.json")

    def unavailable(url):
        raise RuntimeError("HTTP 503")

    monkeypatch.setattr(download_module, "fetch_bytes", unavailable)
    with pytest.raises(RuntimeError, match="HTTP 503"):
        download_module.fetch_json("https://example.test/", "report.json")


def test_authenticated_download_keeps_the_access_token_on_the_site(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setenv("EDHREC_SITE_ACCESS_TOKEN", "fake.access.token")

    def protected(request, *, timeout):
        assert request.get_header("Cf-access-token") == "fake.access.token"
        raise HTTPError(request.full_url, 302, "Sign in", {"Location": "https://elsewhere.test"}, None)

    def public(request, *, timeout):
        assert request.get_header("Cf-access-token") is None
        raise HTTPError(request.full_url, 404, "Missing", {}, None)

    def opener(handler):
        assert handler.redirect_request(None, None, 302, "", {}, "https://elsewhere.test") is None
        return SimpleNamespace(open=protected)

    monkeypatch.setattr(download_module, "build_opener", opener)
    monkeypatch.setattr(download_module, "urlopen", public)
    with pytest.raises(RuntimeError, match="Cloudflare Access denied"):
        download_module.fetch_bytes(download_module.DEFAULT_BASE_URL + "site_manifest.json")
    with pytest.raises(HTTPError, match="404"):
        download_module.fetch_bytes("https://elsewhere.test/data/latest/site_manifest.json")
