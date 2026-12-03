"""Map the frozen country registry onto healthcare input/output partitions."""

import argparse
import csv
from pathlib import Path
from hpc.run_health_metrics_partition import run

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--network-root", type=Path, required=True)
    parser.add_argument("--population-root", type=Path, required=True)
    parser.add_argument("--facilities", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    args = parser.parse_args()
    with args.registry.open(newline="") as source:
        rows = list(csv.DictReader(source))
    selected = [row for row in rows if int(row["array_index"]) == args.index]
    if len(selected) != 1:
        raise ValueError("invalid registry index")
    row = selected[0]
    country, iso = row["country_folder"], row["iso3"]
    run(
        argparse.Namespace(
            country=country,
            network=args.network_root / f"country={country}" / "layer=country",
            population=args.population_root
            / f"country={iso}"
            / f"{iso}_population_facility_distance_preprocess.parquet",
            facilities=args.facilities,
            output=args.output_root / f"country={country}",
        )
    )
    print(f"HEALTH_COUNTRY_COMPUTED country={country} iso3={iso}")
