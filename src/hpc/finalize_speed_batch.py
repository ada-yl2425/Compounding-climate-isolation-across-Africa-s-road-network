"""Finalize all required country/scenario partitions; fail on missing shards."""

import argparse
import csv
import json
from pathlib import Path
from hpc.terrain_attributes import sha256


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--run-root", type=Path, required=True)
    p.add_argument("--scope", type=Path)
    a = p.parse_args()
    scenarios = json.loads((a.run_root / "climate_registry.json").read_text())[
        "scenarios"
    ]
    records = []
    country_count = 0
    excluded_by_country = {}
    scope = None
    if a.scope:
        from hpc.analysis_scope import load_scope

        scope = load_scope(a.scope)
    seen_countries = []
    with (a.run_root / "registry.csv").open() as stream:
        for country in csv.DictReader(stream):
            country_count += 1
            seen_countries.append(country["speed_country"])
            folder = a.run_root / "results/countries" / country["archive_country"]
            manifest = json.loads((folder / "manifest.json").read_text())
            if manifest["status"] != "PASS" or len(manifest["products"]) != len(
                scenarios
            ):
                raise ValueError(f"Incomplete country {country}")
            if (
                sha256(Path(manifest["excluded_terrain_roads_csv"]))
                != manifest["excluded_terrain_roads_sha256"]
            ):
                raise ValueError(f"Terrain exclusion file mismatch {country}")
            excluded_by_country[country["archive_country"]] = manifest[
                "terrain_excluded_rows"
            ]
            if {r["scenario"]["label"] for r in manifest["products"]} != {
                s["label"] for s in scenarios
            }:
                raise ValueError(f"Scenario mismatch {country}")
            for record in manifest["products"]:
                if (
                    record["status"] != "PASS"
                    or sha256(Path(record["parquet"])) != record["sha256"]
                ):
                    raise ValueError(f"Invalid product {record}")
                if sha256(Path(record["csv"])) != record["csv_sha256"]:
                    raise ValueError(f"Invalid graph-consumer CSV {record}")
                records.append(record)
    if scope:
        from hpc.analysis_scope import validate_countries

        validate_countries(seen_countries, scope)
    elif country_count != 49 or len(set(seen_countries)) != 49:
        raise ValueError(f"Expected 49 country partitions, got {country_count}")
    result = {
        "status": "PASS",
        "countries": country_count,
        "scenario_count": len(scenarios),
        "product_count": len(records),
        "terrain_excluded_by_country": excluded_by_country,
        "products": records,
        "included_countries": seen_countries,
        "deferred_countries": scope["deferred_countries"] if scope else [],
    }
    if scope:
        result["scope_id"] = scope["scope_id"]
        result["scope_sha256"] = sha256(a.scope)
    (a.run_root / "results/batch_manifest.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
