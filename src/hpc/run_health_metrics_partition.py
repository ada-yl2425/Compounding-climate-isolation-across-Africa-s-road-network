"""Healthcare metrics from frozen physical-road partitions and C05 population.

Road-only hours, no invented off-network access time. Main sample uses 50 km
population/facility snap to the baseline LCC. Sensitivities use 25/50/100 km;
common sample holds 25-km population eligibility across all three thresholds.
"""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np


def weighted_quantile(values, weights, q):
    values, weights = np.asarray(values), np.asarray(weights)
    keep = np.isfinite(values) & np.isfinite(weights) & (weights > 0)
    values, weights = values[keep], weights[keep]
    if not len(values):
        return float("nan")
    order = np.argsort(values, kind="stable")
    index = np.searchsorted(np.cumsum(weights[order]), q * weights.sum(), side="left")
    return float(values[order[min(index, len(order) - 1)]])


def weighted_gini(values, weights):
    values, weights = np.asarray(values), np.asarray(weights)
    keep = np.isfinite(values) & (values >= 0) & np.isfinite(weights) & (weights > 0)
    values, weights = values[keep], weights[keep]
    if not len(values):
        return float("nan")
    order = np.argsort(values, kind="stable")
    values, weights = values[order], weights[order]
    if np.sum(values * weights) == 0:
        return 0.0
    cw = np.cumsum(weights)
    return float(
        np.sum(weights * values * (2 * cw - weights - weights.sum()))
        / (weights.sum() * np.sum(weights * values))
    )


def nearest(lon, lat, node_lon, node_lat, tree=None):
    from scipy.spatial import cKDTree
    from pyproj import Geod
    from hpc.pilot_health_population_denominator import spherical_xyz

    if tree is None:
        tree = cKDTree(spherical_xyz(node_lon, node_lat))
    k = min(16, len(node_lon))
    _, candidates = tree.query(spherical_xyz(lon, lat), k=k)
    candidates = np.asarray(candidates).reshape(len(lon), k)
    best = np.full(len(lon), np.inf)
    selected = np.zeros(len(lon), dtype=np.int64)
    geod = Geod(ellps="WGS84")
    for j in range(k):
        _, _, metres = geod.inv(
            lon, lat, node_lon[candidates[:, j]], node_lat[candidates[:, j]]
        )
        improved = metres / 1000 < best
        best[improved] = metres[improved] / 1000
        selected[improved] = candidates[improved, j]
    return selected, best


def summary(t0, t1, weights, total):
    eligible = weights > 0
    paired = eligible & np.isfinite(t0) & np.isfinite(t1)
    delta = np.full(len(t0), np.nan)
    delta[paired] = t1[paired] - t0[paired]
    p50 = weighted_quantile(delta[paired], weights[paired], 0.5)
    p90 = weighted_quantile(delta[paired], weights[paired], 0.9)
    result = {
        "included_population": float(weights.sum()),
        "total_country_population": total,
        "paired_reachable_population": float(weights[paired].sum()),
        "delta_p50_h_population_weighted": p50,
        "delta_p90_h_population_weighted": p90,
        "tgr_delta_distribution_population_weighted": p90 / p50 if p50 > 0 else None,
        "tgr_delta_distribution_node_unweighted": None,
    }
    node50 = weighted_quantile(delta[paired], np.ones(paired.sum()), 0.5)
    if node50 > 0:
        result["tgr_delta_distribution_node_unweighted"] = (
            weighted_quantile(delta[paired], np.ones(paired.sum()), 0.9) / node50
        )
    for name, times in (("normal", t0), ("extreme", t1)):
        finite = eligible & np.isfinite(times)
        result[f"pwmtt_{name}_reachable_h"] = (
            float(np.average(times[finite], weights=weights[finite]))
            if finite.any()
            else None
        )
        result[f"gini_{name}_reachable"] = weighted_gini(times[finite], weights[finite])
        result[f"unreachable_population_{name}"] = float(
            weights[eligible & ~np.isfinite(times)].sum()
        )
        for hours in (0.5, 1.0, 2.0, 4.0):
            covered = float(weights[eligible & (times <= hours)].sum())
            result[f"covered_population_{name}_{hours:g}h"] = covered
            result[f"coverage_{name}_{hours:g}h_included"] = (
                covered / weights.sum() if weights.sum() else None
            )
            result[f"coverage_{name}_{hours:g}h_lower_bound_total"] = (
                covered / total if total else None
            )
            result[f"coverage_{name}_{hours:g}h_upper_bound_total"] = (
                (covered + total - weights.sum()) / total if total else None
            )
    # Baseline accessibility groups are a separate statistic, never called TGR.
    q50 = weighted_quantile(t0[paired], weights[paired], 0.5)
    q90 = weighted_quantile(t0[paired], weights[paired], 0.9)
    for label, mask in (
        ("baseline_at_or_below_p50", paired & (t0 <= q50)),
        ("baseline_at_or_above_p90", paired & (t0 >= q90)),
    ):
        result[f"mean_delta_{label}_h"] = (
            float(np.average(delta[mask], weights=weights[mask]))
            if mask.any()
            else None
        )
    return result


def run(args):
    import pandas as pd
    import pyarrow as pa
    import pyarrow.parquet as pq
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import dijkstra
    from scipy.spatial import cKDTree
    from hpc.pilot_health_population_denominator import spherical_xyz

    nodes = pd.read_parquet(args.network / "nodes.parquet")
    roads = pd.read_parquet(args.network / "physical_roads.parquet")
    if nodes["node"].duplicated().any() or roads["road_id"].duplicated().any():
        raise ValueError("duplicate node or physical road ID")
    lcc = nodes.loc[nodes["in_lcc"]].reset_index(drop=True)
    if lcc.empty:
        raise ValueError("empty baseline LCC")
    ids = {node: index for index, node in enumerate(lcc["node"])}
    lcc_tree = cKDTree(spherical_xyz(lcc.lon.to_numpy(), lcc.lat.to_numpy()))
    full_tree = cKDTree(spherical_xyz(nodes.lon.to_numpy(), nodes.lat.to_numpy()))
    edges = roads.loc[roads.u.isin(ids) & roads.v.isin(ids)].copy()
    graphs = []
    for column in ("w0", "w1"):
        # Independent min-weight parallel projection; COO sum is not permissible.
        pair = pd.DataFrame(
            {"u": edges.u.map(ids), "v": edges.v.map(ids), "w": edges[column]}
        )
        pair = (
            pd.concat([pair, pair.rename(columns={"u": "v", "v": "u"})])
            .groupby(["u", "v"], as_index=False)
            .w.min()
        )
        if not np.isfinite(pair.w).all() or (pair.w <= 0).any():
            raise ValueError("invalid road travel time")
        graphs.append(
            coo_matrix((pair.w, (pair.u, pair.v)), shape=(len(lcc), len(lcc))).tocsr()
        )
    locked = pd.DataFrame(
        {
            "u": edges.u.map(ids),
            "v": edges.v.map(ids),
            "w0": edges.w0,
            "w1": edges.w1,
            "road_id": edges.road_id,
        }
    )
    locked = pd.concat([locked, locked.rename(columns={"u": "v", "v": "u"})])
    locked = locked.sort_values(["w0", "road_id"], kind="stable").drop_duplicates(
        ["u", "v"]
    )
    lock_lookup = {
        (int(row.u), int(row.v)): (float(row.w1), str(row.road_id))
        for row in locked.itertuples(index=False)
    }
    facilities = (
        pd.read_csv(args.facilities).loc[lambda d: d.country == args.country].copy()
    )
    flon, flat = facilities.lon.to_numpy(), facilities.lat.to_numpy()
    fi, fd = (
        nearest(flon, flat, lcc.lon.to_numpy(), lcc.lat.to_numpy(), lcc_tree)
        if len(flon)
        else (np.array([], dtype=int), np.array([], dtype=float))
    )
    facilities["lcc_node"] = lcc.node.to_numpy()[fi]
    facilities["snap_km"] = fd
    thresholds = (25, 50, 100)
    times = {}
    fixed = {}
    for threshold in thresholds:
        sources = np.unique(fi[fd <= threshold])
        if len(sources):
            normal, predecessors, _ = dijkstra(
                graphs[0],
                directed=False,
                indices=sources,
                min_only=True,
                return_predecessors=True,
            )
            extreme = dijkstra(
                graphs[1], directed=False, indices=sources, min_only=True
            )
            fixed_time = np.full(len(lcc), np.inf)
            destination = np.full(len(lcc), -1, dtype=np.int64)
            physical_road = np.full(len(lcc), "", dtype=object)
            fixed_time[sources] = 0.0
            destination[sources] = lcc.node.to_numpy()[sources]
            # Positive weights guarantee a predecessor is processed first.
            for node in np.argsort(normal, kind="stable"):
                predecessor = int(predecessors[node])
                if predecessor < 0 or not np.isfinite(normal[node]):
                    continue
                weight, road_id = lock_lookup[(predecessor, int(node))]
                fixed_time[node] = fixed_time[predecessor] + weight
                destination[node] = destination[predecessor]
                physical_road[node] = road_id
            finite = np.isfinite(fixed_time)
            if np.any(extreme[finite] > fixed_time[finite] + 1e-8):
                raise AssertionError(
                    "rerouted travel time exceeds available fixed route"
                )
        else:
            normal = extreme = fixed_time = np.full(len(lcc), np.inf)
            predecessors = destination = np.full(len(lcc), -1, dtype=np.int64)
            physical_road = np.full(len(lcc), "", dtype=object)
        times[threshold] = [normal, extreme]
        fixed[threshold] = (fixed_time, predecessors, destination, physical_road)
    own = {threshold: np.zeros(len(lcc)) for threshold in thresholds}
    common = np.zeros(len(lcc))
    require_path(args.output).mkdir(parents=True, exist_ok=False)
    writer = None
    total = 0.0
    exclusion = {
        str(t): {
            "outside_country": 0.0,
            "beyond_lcc_snap": 0.0,
            "included": 0.0,
            "nearest_full_graph_outside_lcc": 0.0,
        }
        for t in thresholds
    }
    try:
        for batch in pq.ParquetFile(args.population).iter_batches(batch_size=200000):
            pixels = batch.to_pandas()
            inside = pixels.inside_country.to_numpy()
            index = np.zeros(len(pixels), dtype=np.int64)
            distance = np.full(len(pixels), np.inf)
            full_outside = np.zeros(len(pixels), dtype=bool)
            if inside.any():
                index[inside], distance[inside] = nearest(
                    pixels.lon.to_numpy()[inside],
                    pixels.lat.to_numpy()[inside],
                    lcc.lon.to_numpy(),
                    lcc.lat.to_numpy(),
                    lcc_tree,
                )
                ai, _ = nearest(
                    pixels.lon.to_numpy()[inside],
                    pixels.lat.to_numpy()[inside],
                    nodes.lon.to_numpy(),
                    nodes.lat.to_numpy(),
                    full_tree,
                )
                full_outside[inside] = ~nodes.in_lcc.to_numpy()[ai]
            pop = pixels.population.to_numpy()
            total += float(pop[inside].sum())
            pixels["lcc_node"] = lcc.node.to_numpy()[index]
            pixels.loc[~inside, "lcc_node"] = -1
            pixels["lcc_snap_km"] = distance
            pixels["nearest_full_graph_outside_lcc"] = full_outside
            for threshold in thresholds:
                include = inside & (distance <= threshold)
                pixels[f"included_{threshold}km"] = include
                np.add.at(own[threshold], index[include], pop[include])
                exclusion[str(threshold)]["outside_country"] += float(
                    pop[~inside].sum()
                )
                exclusion[str(threshold)]["beyond_lcc_snap"] += float(
                    pop[inside & ~include].sum()
                )
                exclusion[str(threshold)]["included"] += float(pop[include].sum())
                exclusion[str(threshold)]["nearest_full_graph_outside_lcc"] += float(
                    pop[inside & full_outside].sum()
                )
            include = inside & (distance <= 25)
            np.add.at(common, index[include], pop[include])
            table = pa.Table.from_pandas(pixels, preserve_index=False)
            if writer is None:
                writer = pq.ParquetWriter(
                    args.output / "population_assignment.parquet",
                    table.schema,
                    compression="zstd",
                )
            writer.write_table(table)
    finally:
        if writer is not None:
            writer.close()
    reports = []
    for threshold in thresholds:
        if not np.isclose(
            own[threshold].sum() + exclusion[str(threshold)]["beyond_lcc_snap"],
            total,
            rtol=1e-10,
            atol=1e-4,
        ):
            raise AssertionError(
                "included/excluded population does not conserve country total"
            )
        for sample, weights in (("own", own[threshold]), ("common_25km", common)):
            report = summary(*times[threshold], weights, total)
            report.update(
                country=args.country,
                snap_km=threshold,
                sample=sample,
                facilities_retained=int((fd <= threshold).sum()),
                facilities_total=len(fd),
            )
            reports.append(report)
        lcc[f"population_{threshold}km"] = own[threshold]
        lcc[f"t_normal_{threshold}km_h"], lcc[f"t_extreme_{threshold}km_h"] = times[
            threshold
        ]
        fixed_time, predecessors, destination, physical_road = fixed[threshold]
        lcc[f"t_fixed_baseline_route_{threshold}km_h"] = fixed_time
        lcc[f"baseline_parent_node_{threshold}km"] = [
            int(lcc.node.iloc[p]) if p >= 0 else -1 for p in predecessors
        ]
        lcc[f"baseline_next_road_id_{threshold}km"] = physical_road
        lcc[f"baseline_facility_node_{threshold}km"] = destination
    lcc.to_parquet(
        args.output / "node_accessibility.parquet", index=False, compression="zstd"
    )
    facilities.to_parquet(
        args.output / "facility_assignment.parquet", index=False, compression="zstd"
    )
    pd.DataFrame(reports).to_csv(args.output / "health_summary.csv", index=False)

    def sha256(path):
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for block in iter(lambda: source.read(8 * 1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    inputs = [
        args.network / "nodes.parquet",
        args.network / "physical_roads.parquet",
        args.population,
        args.facilities,
        Path(__file__),
    ]
    (args.output / "health_metadata.json").write_text(
        json.dumps(
            {
                "country": args.country,
                "total_country_population": total,
                "population_exclusion": exclusion,
                "time_unit": "hours",
                "off_network_time": "not_modelled",
                "facility_source": "legacy_gpkg_reconstruction",
                "nearest_method": "WGS84 refinement of 16 spherical-nearest nodes",
                "common_sample": "population within25km LCC, facilities vary with threshold",
                "coverage_bounds": "Total-population lower bound assumes all excluded population uncovered; upper bound assumes all excluded population covered. Their travel times are unknown. Included-sample coverage is the primary statistic.",
                "input_sha256": {str(path): sha256(path) for path in inputs},
                "output_sha256": {
                    path.name: sha256(path)
                    for path in args.output.iterdir()
                    if path.is_file()
                },
                "status": "COMPUTED_REQUIRES_OUTPUT_REVIEW",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("network", "population", "facilities", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--country", required=True)
    run(parser.parse_args())
