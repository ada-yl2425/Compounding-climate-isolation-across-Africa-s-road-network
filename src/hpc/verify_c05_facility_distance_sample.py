"""Deterministic, cross-row-group exhaustive facility-distance spot check."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from pyproj import Geod


def verify(
    pixel_parquet: Path, facilities_csv: Path, country: str, sample_size: int = 512
) -> dict:
    reader = pq.ParquetFile(pixel_parquet)
    lengths = np.array(
        [reader.metadata.row_group(i).num_rows for i in range(reader.num_row_groups)],
        dtype=np.int64,
    )
    offsets = np.r_[0, np.cumsum(lengths)]
    total = int(offsets[-1])
    if total == 0:
        raise ValueError("empty Parquet")
    positions = np.unique(
        np.linspace(0, total - 1, min(total, sample_size), dtype=np.int64)
    )
    parts = []
    for group in range(reader.num_row_groups):
        selected = positions[
            (positions >= offsets[group]) & (positions < offsets[group + 1])
        ]
        if len(selected):
            table = reader.read_row_group(
                group,
                columns=("lon", "lat", "inside_country", "nearest_facility_km_pilot"),
            )
            parts.append(table.take((selected - offsets[group]).tolist()).to_pandas())
    sample = pd.concat(parts, ignore_index=True)
    sample = sample.loc[sample["inside_country"]]
    facilities = pd.read_csv(facilities_csv).loc[lambda d: d["country"] == country]
    if sample.empty or facilities.empty:
        raise ValueError("no inside sample pixels or country facilities")
    lon = sample["lon"].to_numpy(dtype=float)
    lat = sample["lat"].to_numpy(dtype=float)
    approximate = sample["nearest_facility_km_pilot"].to_numpy(dtype=float)
    geod = Geod(ellps="WGS84")
    exact = np.full(len(sample), np.inf)
    for facility in facilities.itertuples(index=False):
        _az1, _az2, metres = geod.inv(
            lon, lat, np.full(len(lon), facility.lon), np.full(len(lat), facility.lat)
        )
        exact = np.minimum(exact, metres / 1000.0)
    error = np.abs(approximate - exact)
    return {
        "status": (
            "PASS" if np.isfinite(error).all() and np.max(error) <= 0.1 else "FAIL"
        ),
        "country": country,
        "population_rows": total,
        "sample_positions": len(positions),
        "inside_sample_pixels": len(sample),
        "facilities_exhaustively_compared": len(facilities),
        "max_abs_error_km": float(np.max(error)),
        "pixels_error_gt_0_1km": int(np.sum(error > 0.1)),
        "sampling": "linspace global row positions across all Parquet row groups",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pixels", type=Path, required=True)
    parser.add_argument("--facilities", type=Path, required=True)
    parser.add_argument("--country", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--sample-size", type=int, default=512)
    args = parser.parse_args()
    result = verify(args.pixels, args.facilities, args.country, args.sample_size)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    print(json.dumps(result, sort_keys=True))
    if result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
