"""Verify and gather all country-batched district outputs without another graph run."""

import argparse
import json
from pathlib import Path
import pandas as pd
from hpc.network_batch import sha256


def finalize(registry, root, *, expanded_only=False, scope_path=None):
    countries = pd.read_csv(registry).speed_country.tolist()
    if scope_path:
        from hpc.analysis_scope import load_scope, validate_countries

        validate_countries(countries, load_scope(scope_path))
    if not scope_path and (len(countries) != 49 or len(set(countries)) != 49):
        raise ValueError("Expected 49 unique countries or an explicit scope")
    records, inputs = [], {}
    for country in countries:
        manifest_path = root / country / "manifest.json"
        manifest = json.loads(manifest_path.read_text())
        archive = (
            None
            if expanded_only
            else json.loads((root / f"{country}_archive.json").read_text())
        )
        if manifest["status"] != "PASS" or (archive and archive["status"] != "PASS"):
            raise ValueError(f"Incomplete local result: {country}")
        if archive and (
            sha256(manifest_path) != archive["manifest_sha256"]
            or sha256(root / archive["archive"]) != archive["sha256"]
        ):
            raise ValueError(f"Archive checksum mismatch: {country}")
        for name, digest in manifest["outputs"].items():
            if sha256(root / country / name) != digest:
                raise ValueError(f"Output checksum mismatch: {country}/{name}")
        rows = json.loads((root / country / "district_metrics.json").read_text())
        if len(rows) != manifest["n_completed_districts"]:
            raise ValueError(f"District count mismatch: {country}")
        records.extend(rows)
        inputs[country] = {
            "manifest_sha256": sha256(manifest_path),
            "archive_sha256": archive["sha256"] if archive else None,
            "n_districts": len(rows),
        }
    table = pd.DataFrame(records)
    table.to_csv(root / "all_district_network_metrics.csv", index=False)
    table.to_parquet(
        root / "all_district_network_metrics.parquet", index=False, compression="zstd"
    )
    output = {
        "status": "PASS",
        "n_countries": len(countries),
        "n_districts": len(table),
        "included_countries": countries,
        "verification_mode": (
            "expanded_output_hashes"
            if expanded_only
            else "expanded_output_and_country_archive_hashes"
        ),
        "country_outputs": inputs,
        "registry_sha256": sha256(registry),
        "outputs": {
            name: sha256(root / name)
            for name in (
                "all_district_network_metrics.csv",
                "all_district_network_metrics.parquet",
            )
        },
    }
    (root / "local_network_final_manifest.json").write_text(
        json.dumps(output, indent=2) + "\n"
    )
    print(
        json.dumps(
            {"status": "PASS", "countries": len(countries), "districts": len(table)}
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--scope", type=Path)
    parser.add_argument("--expanded-only", action="store_true")
    args = parser.parse_args()
    finalize(
        args.registry,
        args.root,
        expanded_only=args.expanded_only,
        scope_path=args.scope,
    )
