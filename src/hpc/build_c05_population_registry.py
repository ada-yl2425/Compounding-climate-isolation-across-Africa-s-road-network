"""Freeze the 49-country C05 input-only registry with source checksums."""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import csv
import hashlib
from pathlib import Path

FIELDS = (
    "array_index",
    "country_folder",
    "iso3",
    "admin_level",
    "worldpop_bytes",
    "worldpop_sha256",
    "boundary_bytes",
    "boundary_sha256",
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def build_registry(
    summary_csv: Path, population_root: Path, boundary_root: Path
) -> list[dict]:
    with summary_csv.open(newline="") as source:
        source_rows = list(csv.DictReader(source))
    if len(source_rows) != 49 or {r["status"] for r in source_rows} != {"PASS"}:
        raise ValueError("GADM summary is not 49/49 PASS")
    records = []
    seen = set()
    for row in source_rows:
        iso = row["iso3"]
        if iso in seen or iso == "ESH":
            raise ValueError(f"duplicate or excluded ISO: {iso}")
        seen.add(iso)
        pop = population_root / f"{iso.lower()}_ppp_2020_UNadj_constrained.tif"
        boundary = boundary_root / iso / f"gadm41_{iso}_{row['admin_level']}.gpkg"
        if not pop.is_file() or not boundary.is_file():
            raise FileNotFoundError(f"missing WorldPop/GADM: {iso}")
        if sha256_file(boundary) != row["output_sha256"]:
            raise ValueError(f"GADM manifest SHA mismatch: {iso}")
        records.append(
            {
                "array_index": len(records),
                "country_folder": row["country_folder"],
                "iso3": iso,
                "admin_level": row["admin_level"],
                "worldpop_bytes": pop.stat().st_size,
                "worldpop_sha256": sha256_file(pop),
                "boundary_bytes": boundary.stat().st_size,
                "boundary_sha256": row["output_sha256"],
            }
        )
    if len(seen) != 49:
        raise ValueError("country set is not 49 unique ISO3")
    return records


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary-csv", type=Path, required=True)
    parser.add_argument("--population-root", type=Path, required=True)
    parser.add_argument("--boundary-root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = build_registry(args.summary_csv, args.population_root, args.boundary_root)
    require_path(args.output.parent).mkdir(parents=True, exist_ok=True)
    with args.output.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=FIELDS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"C05_INPUT_REGISTRY_PASS countries={len(rows)}")


if __name__ == "__main__":
    main()
