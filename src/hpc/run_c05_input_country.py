"""Run one audited, input-only C05 country partition on cx3."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path

from hpc.pilot_health_population_denominator import run
from hpc.verify_c05_facility_distance_sample import verify


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_country(args: argparse.Namespace) -> dict:
    with args.registry.open(newline="") as source:
        rows = list(csv.DictReader(source))
    selected = [row for row in rows if int(row["array_index"]) == args.index]
    if len(rows) != 49 or len(selected) != 1:
        raise ValueError("registry count/index invalid")
    row = selected[0]
    iso = row["iso3"]
    pop = args.population_root / f"{iso.lower()}_ppp_2020_UNadj_constrained.tif"
    boundary = args.boundary_root / iso / f"gadm41_{iso}_{row['admin_level']}.gpkg"
    for kind, path, size, checksum in (
        ("population", pop, row["worldpop_bytes"], row["worldpop_sha256"]),
        ("boundary", boundary, row["boundary_bytes"], row["boundary_sha256"]),
    ):
        if path.stat().st_size != int(size) or sha256_file(path) != checksum:
            raise ValueError(f"{iso} {kind} source identity mismatch")
    if sha256_file(args.facilities_csv) != args.facilities_sha256:
        raise ValueError("facility CSV source identity mismatch")
    out_dir = args.output_root / f"country={iso}"
    result = run(
        argparse.Namespace(
            country=row["country_folder"],
            iso3=iso,
            population_tif=pop,
            boundary_gpkg=boundary,
            facilities_csv=args.facilities_csv,
            out_dir=out_dir,
            output_stage="preprocess",
        )
    )
    pixel_path = out_dir / f"{iso}_population_facility_distance_preprocess.parquet"
    sample = verify(pixel_path, args.facilities_csv, row["country_folder"])
    sample_path = out_dir / f"{iso}_facility_distance_sample_qc.json"
    sample_path.write_text(json.dumps(sample, indent=2, sort_keys=True) + "\n")
    if sample["status"] != "PASS":
        raise ValueError(f"{iso} facility distance exhaustive sample failed")
    gate = {
        "status": "PASS_INPUT_ONLY_NOT_SCIENTIFIC_RELEASE",
        "country": row["country_folder"],
        "iso3": iso,
        "source_registry_sha256": sha256_file(args.registry),
        "worldpop_sha256": row["worldpop_sha256"],
        "boundary_sha256": row["boundary_sha256"],
        "facilities_sha256": args.facilities_sha256,
        "population_qc_sha256": sha256_file(
            out_dir / f"{iso}_population_denominator_preprocess_qc.json"
        ),
        "distance_sample_qc_sha256": sha256_file(sample_path),
        "pixel_parquet_sha256": result["pixel_parquet_sha256"],
        "pixel_parquet_rows": result["positive_pixels"],
        "population_positive_tif": result["population_positive_tif"],
        "population_inside_country_center": result["population_inside_country_center"],
        "population_outside_country_center": result[
            "population_outside_country_center"
        ],
        "facility_distance_sample_max_error_km": sample["max_abs_error_km"],
        "method": "positive WorldPop pixels; Shapely strict center in GADM union; WGS84 nearest reconstructed facility point; not travel time",
    }
    gate_path = out_dir / f"{iso}_input_preprocess_gate.json"
    gate_path.write_text(json.dumps(gate, indent=2, sort_keys=True) + "\n")
    return gate


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--population-root", type=Path, required=True)
    parser.add_argument("--boundary-root", type=Path, required=True)
    parser.add_argument("--facilities-csv", type=Path, required=True)
    parser.add_argument("--facilities-sha256", required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run_country(args), sort_keys=True))


if __name__ == "__main__":
    main()
