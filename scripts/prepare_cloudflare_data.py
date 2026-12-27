#!/usr/bin/env python3
"""Stage website data for the private Cloudflare Worker and collector inputs for CI.

Only exported website files are moved. Collector checkpoints are never inputs.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil

from pack_site_data import pack_site, site_sizes

MAX_ASSETS = 20_000
MAX_ASSET_BYTES = 25 * 1024 * 1024


def validate_assets(root: Path, *, max_files: int = MAX_ASSETS,
                    max_file_bytes: int = MAX_ASSET_BYTES) -> dict:
    sizes = site_sizes(root)  # Also rejects links.
    if sizes["files"] > max_files:
        raise ValueError(f"Cloudflare Free supports {max_files:,} assets; found {sizes['files']:,}")
    oversized = [(size, name) for size, name in sizes["largest"] if size > max_file_bytes]
    if oversized:
        raise ValueError(f"Cloudflare assets exceed {max_file_bytes:,} bytes per file; split before publishing: {oversized}")
    return sizes


def prepare_data(data_dir: Path, output_dir: Path, *, build_id: str, collector_dir: Path,
                 max_asset_bytes: int = MAX_ASSET_BYTES) -> dict:
    data_dir, output_dir, collector_dir = (path.resolve() for path in (data_dir, output_dir, collector_dir))
    if not all((data_dir / name).is_file() for name in ("site_manifest.json", "commanders/index.json")):
        raise ValueError("Expected an exported site manifest and commander index")
    directories = (data_dir, output_dir, collector_dir)
    if (not build_id or max_asset_bytes <= 0 or output_dir.exists() or collector_dir.exists()
            or any(left.is_relative_to(right) or right.is_relative_to(left)
                   for i, left in enumerate(directories) for right in directories[i + 1:])):
        raise ValueError("Use fresh, separate output directories and a nonempty build ID")
    site_sizes(data_dir)  # Reject links before moving anything.
    target = output_dir / "data/latest"
    target.parent.mkdir(parents=True)
    shutil.move(str(data_dir), target)
    manifest_path = target / "site_manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["data_build_id"] = build_id
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    collector_dir.mkdir(parents=True)
    shutil.copyfile(manifest_path, collector_dir / "site_manifest.json")
    shutil.copyfile(target / "commanders/index.json", collector_dir / "commander_index.json")
    # Cloudflare has per-file and asset-count limits, rather than Pages' 1 GB total.
    pack_site(output_dir, max_bytes=None)
    manifest_hash = hashlib.sha256(manifest_path.read_bytes()).hexdigest()
    metadata = {"schema_version": 1, "build_id": build_id, "manifest_sha256": manifest_hash}
    (output_dir / "deployment.json").write_text(json.dumps(metadata), encoding="utf-8")
    # The browser can read the complete Brotli copy of any oversized plain index.
    omitted_plain_indexes = []
    for source in target.rglob("index.json"):
        if source.stat().st_size > max_asset_bytes:
            encoded = source.with_suffix(".json.br")
            if not encoded.is_file():
                raise ValueError(f"Cannot omit a plain index without its encoded copy: {source}")
            source.unlink()
            omitted_plain_indexes.append(source.relative_to(output_dir).as_posix())
    sizes = validate_assets(output_dir, max_file_bytes=max_asset_bytes)
    print(json.dumps({**metadata, "assets": sizes,
                      "plain_indexes_available_as_brotli": omitted_plain_indexes}, indent=2), flush=True)
    return metadata


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--data-dir", type=Path, default=Path("frontend/public/data/latest"))
    cli.add_argument("--output-dir", type=Path, default=Path("data/cloudflare-static"))
    cli.add_argument("--build-id", required=True)
    cli.add_argument("--collector-dir", type=Path, required=True)
    args = cli.parse_args()
    prepare_data(args.data_dir, args.output_dir, build_id=args.build_id, collector_dir=args.collector_dir)


if __name__ == "__main__":
    main()
