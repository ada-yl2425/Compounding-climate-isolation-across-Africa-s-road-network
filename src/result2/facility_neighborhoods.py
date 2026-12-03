"""Build the ten-nearest-node facility metric defined in Supplementary Methods S11.

Distances are Euclidean in longitude/latitude. Overlapping neighbourhoods are
retained; these records do not define facility catchments or national coverage.
"""

import argparse
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from recalc.paths import require_path


def neighborhood_metrics(nodes, facilities, k=10):
    required = ["lon", "lat", "population", "delta_t", "node_id"]
    if not len(nodes) or not isinstance(k, int) or k < 1:
        raise ValueError("At least one node and a positive integer k are required")
    nodes = nodes[required].copy()
    if nodes.node_id.isna().any() or nodes.node_id.duplicated().any():
        raise ValueError("Node identifiers must be present and unique")
    xy = nodes[["lon", "lat"]].to_numpy(float)
    points = facilities[["lon", "lat"]].to_numpy(float)
    weights = nodes.population.to_numpy(float)
    delta = nodes.delta_t.to_numpy(float)
    if (
        not np.isfinite(xy).all()
        or not np.isfinite(points).all()
        or not np.isfinite(weights).all()
        or (weights < 0).any()
        or not np.isfinite(delta).all()
    ):
        raise ValueError(
            "Coordinates, changes and nonnegative populations must be finite"
        )
    if (np.abs(xy[:, 0]) > 180).any() or (np.abs(xy[:, 1]) > 90).any():
        raise ValueError("Node coordinates must be longitude/latitude in degrees")
    if (np.abs(points[:, 0]) > 180).any() or (np.abs(points[:, 1]) > 90).any():
        raise ValueError("Facility coordinates must be longitude/latitude in degrees")
    tree = cKDTree(xy)
    count = min(k, len(nodes))
    ids = nodes.node_id.astype(str).to_numpy()
    rows = []
    for point in points:
        distance, _ = tree.query(point, k=count)
        radius = np.nextafter(float(np.max(distance)), np.inf)
        candidates = np.array(tree.query_ball_point(point, radius), dtype=int)
        squared = np.sum((xy[candidates] - point) ** 2, axis=1)
        chosen = candidates[np.lexsort((ids[candidates], squared))[:count]]
        population = float(weights[chosen].sum())
        fallback = population == 0
        value = (
            float(delta[chosen].mean())
            if fallback
            else float(np.average(delta[chosen], weights=weights[chosen]))
        )
        rows.append((value, population, count, fallback))
    result = facilities.copy().reset_index(drop=True)
    columns = [
        "pw_delta_t",
        "neighborhood_population",
        "neighborhood_nodes",
        "zero_population_fallback",
    ]
    metrics = pd.DataFrame(rows, columns=columns, index=result.index)
    for column in columns:
        result[column] = metrics[column]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--nodes",
        type=Path,
        required=True,
        help="National CSV: node_id,lon,lat,population,delta_t; changes in hours",
    )
    parser.add_argument(
        "--facilities",
        type=Path,
        required=True,
        help="National facility CSV with lon,lat in EPSG:4326",
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = neighborhood_metrics(pd.read_csv(args.nodes), pd.read_csv(args.facilities))
    require_path(args.output.parent).mkdir(parents=True, exist_ok=True)
    if args.output.suffix.lower() == ".gpkg":
        result["zero_population_fallback"] = result.zero_population_fallback.astype(int)
        gpd.GeoDataFrame(
            result, geometry=gpd.points_from_xy(result.lon, result.lat), crs="EPSG:4326"
        ).to_file(
            args.output, layer="health_facility_pw_delta_t", driver="GPKG", index=False
        )
    elif args.output.suffix.lower() == ".csv":
        result.to_csv(args.output, index=False)
    else:
        raise ValueError("Output must be a CSV or GeoPackage")


if __name__ == "__main__":
    main()
