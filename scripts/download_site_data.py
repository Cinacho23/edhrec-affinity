#!/usr/bin/env python3
"""
Download the deployed sharded site data into frontend/public/data/latest.

This is intended for local frontend development. It avoids running the full
scrape pipeline when you only need a current JSON dataset for Vite.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import brotli


SITE_ORIGIN = "https://edhrec-affinity.antoniocinottiballa.workers.dev"
DEFAULT_BASE_URL = f"{SITE_ORIGIN}/data/latest/"
LEGACY_BASE_URL = "https://cinacho23.github.io/edhrec-affinity/data/latest/"
DEFAULT_OUTPUT_DIR = Path("frontend/public/data/latest")
MAX_WORKERS = 8
MAX_ATTEMPTS = 4


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def uses_site_access(url: str) -> bool:
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and parsed.netloc == urlsplit(SITE_ORIGIN).netloc
            and parsed.path.startswith("/data/latest/"))


def safe_json_filename(value: str) -> str:
    value = str(value or "").strip().lower()
    value = re.sub(r"[^a-z0-9_-]+", "-", value)
    value = re.sub(r"-+", "-", value)
    value = value.strip("-")
    return value or "unknown"


def fetch_bytes(url: str) -> tuple[bytes, str]:
    headers = {"User-Agent": "edhrec-affinity-local-dev"}
    protected = uses_site_access(url)
    open_url = urlopen
    if protected:
        token = os.environ.get("EDHREC_SITE_ACCESS_TOKEN", "")
        if not token:
            raise RuntimeError("Sign in to Cloudflare Access before downloading protected site data.")
        headers["cf-access-token"] = token
        open_url = build_opener(NoRedirect()).open
    request = Request(url, headers=headers)

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            with open_url(request, timeout=60) as response:
                raw = response.read()
                encoding = response.headers.get("Content-Encoding", "")
            return raw, encoding
        except HTTPError as error:
            if protected and error.code in {301, 302, 303, 307, 308, 401, 403}:
                raise RuntimeError("Cloudflare Access denied the data download. Sign in again with the allowed Google account.") from error
            if error.code == 404:
                raise
            if attempt == MAX_ATTEMPTS or error.code < 500:
                raise RuntimeError(f"HTTP {error.code} while downloading {url}") from error

            time.sleep(attempt * 1.5)
        except URLError as error:
            if attempt == MAX_ATTEMPTS:
                raise RuntimeError(f"Could not download {url}: {error.reason}") from error

            time.sleep(attempt * 1.5)


def fetch_json(base_url: str, relative_path: str) -> object:
    url = urljoin(base_url, relative_path)
    for candidate in (url, url + ".br"):
        try:
            raw, encoding = fetch_bytes(candidate)
        except HTTPError as error:
            if error.code == 404:
                continue
            raise
        if re.match(rb"\s*<(?:!doctype|html\b)", raw[:100], re.I):
            continue
        # urllib does not automatically decode HTTP Content-Encoding.
        if candidate.endswith(".br") or encoding == "br":
            raw = brotli.decompress(raw)
        text = raw.decode("utf-8")
        if text.lstrip().startswith("<"):
            continue
        return json.loads(text)
    raise RuntimeError(f"HTTP 404 or HTML while downloading JSON at {url}")


def is_not_found_error(error: Exception) -> bool:
    return "HTTP 404" in str(error)


def has_valid_local_json(output_dir: Path, relative_path: str) -> bool:
    destination = output_dir / relative_path

    if not destination.exists():
        return False

    try:
        json.loads(destination.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False

    return True


def write_json(output_dir: Path, relative_path: str, data: object) -> None:
    destination = output_dir / relative_path
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False),
        encoding="utf-8",
    )


def download_one(base_url: str, output_dir: Path, relative_path: str) -> str:
    if has_valid_local_json(output_dir, relative_path):
        return relative_path

    data = fetch_json(base_url, relative_path)
    write_json(output_dir, relative_path, data)
    return relative_path


def build_download_list(base_url: str, output_dir: Path) -> list[str]:
    manifest = fetch_json(base_url, "site_manifest.json")
    write_json(output_dir, "site_manifest.json", manifest)

    paths = set(manifest.get("summary_files", {}).values())
    for report_key in ("theme_report_export", "quirky_builds_export"):
        report_file = manifest.get(report_key, {}).get("file")
        if report_file:
            paths.add(report_file)

    # Older deployments do not have build samples. Only request the index when
    # advertised, and follow its actual files rather than every commander slug.
    build_style_index_file = manifest.get("build_style_export", {}).get("index_file")
    if build_style_index_file:
        build_style_index = fetch_json(base_url, build_style_index_file)
        write_json(output_dir, build_style_index_file, build_style_index)
        if isinstance(build_style_index, dict):
            for entry in build_style_index.get("commanders", []):
                if isinstance(entry, dict) and entry.get("commander_slug"):
                    filename = entry.get("file") or f"build-styles/{safe_json_filename(entry['commander_slug'])}.json"
                    if not re.fullmatch(r"build-styles/[a-z0-9_-]+\.json", filename):
                        raise RuntimeError("Build-style index contains an invalid report path")
                    paths.add(filename)

    leaderboard_index = fetch_json(base_url, "leaderboard/index.json")
    write_json(output_dir, "leaderboard/index.json", leaderboard_index)

    for page in leaderboard_index.get("pages", []):
        page_file = page.get("file")

        if page_file:
            paths.add(page_file)

    commander_index = fetch_json(base_url, "commanders/index.json")
    write_json(output_dir, "commanders/index.json", commander_index)

    for commander in commander_index:
        commander_slug = commander.get("commander_slug")

        if commander_slug:
            paths.add(f"commanders/{safe_json_filename(commander_slug)}.json")

    tag_index = fetch_json(base_url, "tags/index.json")
    write_json(output_dir, "tags/index.json", tag_index)

    for tag in tag_index:
        tag_slug = tag.get("tag_slug") or tag.get("slug")

        if tag_slug:
            paths.add(f"tags/{safe_json_filename(tag_slug)}.json")

    try:
        theme_bracket_index = fetch_json(base_url, "theme-brackets/index.json")
    except RuntimeError as error:
        if not is_not_found_error(error):
            raise
        theme_bracket_index = []
    else:
        write_json(
            output_dir,
            "theme-brackets/index.json",
            theme_bracket_index,
        )

    if not isinstance(theme_bracket_index, list):
        theme_bracket_index = []

    for theme in theme_bracket_index:
        if not isinstance(theme, dict):
            continue

        theme_file = theme.get("file")
        theme_slug = theme.get("tag_slug") or theme.get("slug")

        if theme_file:
            paths.add(theme_file)
        elif theme_slug:
            paths.add(
                f"theme-brackets/{safe_json_filename(theme_slug)}.json"
            )

    try:
        set_index = fetch_json(base_url, "sets/index.json")
    except RuntimeError as error:
        if not is_not_found_error(error):
            raise
        set_index = []
    else:
        write_json(output_dir, "sets/index.json", set_index)

    if not isinstance(set_index, list):
        set_index = []

    for set_info in set_index:
        if not isinstance(set_info, dict):
            continue

        set_file = set_info.get("file")
        set_code = set_info.get("set_code") or set_info.get("code")

        if set_file:
            paths.add(set_file)
        elif set_code:
            paths.add(f"sets/{safe_json_filename(set_code)}.json")

    return sorted(paths)


def download_site_data(base_url: str, output_dir: Path) -> None:
    if not base_url.endswith("/"):
        base_url = f"{base_url}/"

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = fetch_json(base_url, "site_manifest.json")
    external_base = manifest.get("data_base_url")
    if external_base:
        parsed = urlsplit(external_base)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise RuntimeError("Site manifest contains an invalid external data URL")
        base_url = external_base.rstrip("/") + "/"
    paths = build_download_list(base_url, output_dir)

    print(f"Downloading {len(paths)} JSON files into {output_dir}...")

    completed = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {
            executor.submit(download_one, base_url, output_dir, path): path
            for path in paths
        }

        for future in as_completed(futures):
            path = futures[future]

            try:
                future.result()
            except Exception as error:
                raise RuntimeError(f"Failed while downloading {path}: {error}") from error

            completed += 1

            if completed % 250 == 0 or completed == len(paths):
                print(f"Downloaded {completed}/{len(paths)} files")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download deployed sharded site JSON for local Vite dev."
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    try:
        if uses_site_access(args.base_url.rstrip("/") + "/") and not os.environ.get("EDHREC_SITE_ACCESS_TOKEN"):
            try:
                token = subprocess.check_output(
                    ["cloudflared", "access", "token", f"--app={SITE_ORIGIN}"], text=True,
                ).strip()
            except FileNotFoundError as error:
                raise RuntimeError("Install cloudflared to sign in with Google and download the protected site data.") from error
            if not re.fullmatch(r"[\w-]+\.[\w-]+\.[\w-]+", token, flags=re.ASCII):
                raise RuntimeError("Cloudflare Access did not return an application token.")
            os.environ["EDHREC_SITE_ACCESS_TOKEN"] = token
        download_site_data(args.base_url, args.output_dir)
    except Exception as error:
        print(error, file=sys.stderr)
        return 1

    print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
