"""Versioned country graph partitions and physical-edge OD computations on cx3."""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import hashlib
import io
import json
import math
import warnings
import zipfile
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from result1.network_pipeline import _merge_endpoints


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def make_graph(edges, n_nodes):
    import igraph as ig

    graph = ig.Graph(
        n=n_nodes, edges=edges[["u", "v"]].to_numpy(dtype=np.int64), directed=False
    )
    graph.es["w0"] = edges.w0.tolist()
    graph.es["w1"] = edges.w1.tolist()
    return graph


def snap_cities(cities, nodes, *, lcc_only):
    available = nodes[nodes.in_lcc] if lcc_only else nodes
    if available.empty:
        raise ValueError("No network nodes available for city snapping")
    distance, nearest = cKDTree(available[["lon", "lat"]].to_numpy()).query(
        cities[["lon", "lat"]].to_numpy()
    )
    result = cities.copy()
    result["node"] = available.node.to_numpy()[nearest]
    result["snap_dist_km"] = distance * 111.0
    return result


def sampled_network_metrics(edges, nodes):
    """Match legacy first-300-source efficiency on the LCC, in bounded chunks."""
    graph = make_graph(edges, len(nodes))
    original_nodes = nodes.loc[nodes.in_lcc, "node"].to_numpy(dtype=int)
    graph = graph.induced_subgraph(original_nodes.tolist())
    n = graph.vcount()
    count = min(300, n)
    report = {
        "n_lcc_nodes": n,
        "efficiency_source_count": count,
        "sampling": "first 300 source nodes in stable source geometry order; all LCC targets",
        "efficiency_unit": "per hour",
        "diameter_unit": "hour",
    }
    for field in ("w0", "w1"):
        inverse_sum, diameter = 0.0, 0.0
        for start in range(0, count, 8):
            distance = np.asarray(
                graph.distances(
                    source=list(range(start, min(start + 8, count))), weights=field
                )
            )
            valid = np.isfinite(distance) & (distance > 0)
            inverse_sum += float(np.sum(1 / distance[valid]))
            diameter_rows = max(0, min(len(distance), 150 - start))
            if diameter_rows:
                finite = distance[:diameter_rows][np.isfinite(distance[:diameter_rows])]
                if len(finite):
                    diameter = max(diameter, float(finite.max()))
        report[f"{field}_efficiency"] = (
            inverse_sum / (count * (n - 1)) if n > 1 else None
        )
        report[f"{field}_sampled_diameter"] = diameter
    e0, e1 = report["w0_efficiency"], report["w1_efficiency"]
    report["efficiency_loss_pct"] = 100 * (1 - e1 / e0) if e0 else None
    report["mean_physical_speed_reduction_pct"] = float(
        (100 * (1 - edges.w0 / edges.w1)).mean()
    )
    return report, original_nodes[:count]


def route_pairs(edges, nodes, cities):
    """Use igraph physical multiedges so a fixed path holds exact road IDs."""
    graph = make_graph(edges, int(nodes.node.max()) + 1)
    w0, w1 = edges.w0.to_numpy(), edges.w1.to_numpy()
    lengths = edges.length_km.to_numpy()
    ids = edges.road_id.to_numpy()
    synthetic = edges.synthetic.to_numpy(dtype=bool)
    rows = []
    records = cities.to_dict("records")
    for i, origin in enumerate(records[:-1]):
        destinations = records[i + 1 :]
        targets = [int(r["node"]) for r in destinations]
        source = int(origin["node"])
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            paths = graph.get_shortest_paths(
                source, to=targets, weights="w0", output="epath"
            )
        # igraph's Dijkstra implementation rejects duplicate target vertices.
        # Several distinct cities can snap to the same physical node, so query
        # each target once and expand the results back to the original OD rows.
        unique_targets = list(dict.fromkeys(targets))
        unique_times = graph.distances(
            source=[source], target=unique_targets, weights="w1"
        )[0]
        time_by_target = dict(zip(unique_targets, unique_times))
        rerouted = [time_by_target[target] for target in targets]
        for dest, path, t1 in zip(destinations, paths, rerouted):
            same_node = source == int(dest["node"])
            connected = bool(path) and math.isfinite(t1)
            row = {
                "origin_id": origin["city_id"],
                "destination_id": dest["city_id"],
                "origin_country": origin["country_folder"],
                "destination_country": dest["country_folder"],
                "origin_node": source,
                "destination_node": int(dest["node"]),
                "international": origin["country_folder"] != dest["country_folder"],
                "od_weight": float(origin["population"]) * float(dest["population"]),
                "status": (
                    "same_snapped_node"
                    if same_node
                    else "connected" if connected else "unreachable"
                ),
                "t_baseline_h": 0.0 if same_node else None,
                "t_fixed_extreme_h": 0.0 if same_node else None,
                "t_rerouted_extreme_h": 0.0 if same_node else None,
                "baseline_path_road_ids": [],
                "direct_increase_pct": None,
                "net_increase_pct": None,
                "rerouting_relief_h": None,
                "baseline_physical_length_km": None,
                "baseline_synthetic_length_km": None,
                "baseline_physical_speed_reduction_pct": None,
            }
            if connected:
                p = np.asarray(path, dtype=np.int64)
                t0, fixed = float(w0[p].sum()), float(w1[p].sum())
                if t1 > fixed + 1e-8 * max(1.0, fixed):
                    raise ValueError("Rerouted shortest time exceeds fixed route")
                physical = p[~synthetic[p]]
                length = float(lengths[physical].sum())
                p0, p1 = float(w0[physical].sum()), float(w1[physical].sum())
                row.update(
                    t_baseline_h=t0,
                    t_fixed_extreme_h=fixed,
                    t_rerouted_extreme_h=t1,
                    direct_increase_pct=100 * (fixed / t0 - 1) if t0 else None,
                    net_increase_pct=100 * (t1 / t0 - 1) if t0 else None,
                    rerouting_relief_h=fixed - t1,
                    baseline_path_road_ids=ids[p].tolist(),
                    baseline_physical_length_km=length,
                    baseline_synthetic_length_km=float(lengths[p[synthetic[p]]].sum()),
                    baseline_physical_speed_reduction_pct=(
                        100 * (1 - p0 / p1) if p1 else None
                    ),
                )
            rows.append(row)
    if rows:
        return pd.DataFrame(rows)
    return pd.DataFrame(
        columns=[
            "origin_id",
            "destination_id",
            "international",
            "status",
            "od_weight",
            "t_baseline_h",
            "t_fixed_extreme_h",
            "t_rerouted_extreme_h",
            "direct_increase_pct",
            "net_increase_pct",
            "rerouting_relief_h",
            "baseline_path_road_ids",
        ]
    )


def summarize_pairs(pairs):
    output = []
    for name, mask in (
        ("all", np.ones(len(pairs), dtype=bool)),
        ("international", pairs.international.astype(bool)),
        ("domestic", ~pairs.international.astype(bool)),
    ):
        subset = pairs.loc[mask]
        usable = subset[subset.status == "connected"]
        row = {
            "od_scope": name,
            "n_pairs": len(subset),
            "n_connected": len(usable),
            "n_same_node": int((subset.status == "same_snapped_node").sum()),
            "n_unreachable": int((subset.status == "unreachable").sum()),
        }
        for mode in ("equal", "population_product"):
            weight = (
                np.ones(len(usable)) if mode == "equal" else usable.od_weight.to_numpy()
            )
            if len(usable) and weight.sum() > 0:
                mean0 = float(np.average(usable.t_baseline_h, weights=weight))
                for metric in (
                    "t_baseline_h",
                    "t_fixed_extreme_h",
                    "t_rerouted_extreme_h",
                    "direct_increase_pct",
                    "net_increase_pct",
                    "rerouting_relief_h",
                ):
                    row[f"{mode}_{metric}"] = float(
                        np.average(usable[metric], weights=weight)
                    )
                row[f"{mode}_change_of_mean_time_pct"] = (
                    100 * (row[f"{mode}_t_rerouted_extreme_h"] / mean0 - 1)
                    if mean0
                    else None
                )
                row[f"{mode}_od_efficiency_normal_per_h"] = float(
                    np.average(1 / usable.t_baseline_h, weights=weight)
                )
                row[f"{mode}_od_efficiency_extreme_per_h"] = float(
                    np.average(1 / usable.t_rerouted_extreme_h, weights=weight)
                )
        output.append(row)
    return pd.DataFrame(output)


def graph_partition(roads, speed, country, layer):
    """Keep every eligible physical feature; project only inside algorithms."""
    selected = roads.copy()
    if layer == "country":
        selected = selected[selected.is_unpaved].copy()
    endpoints, positions, same = [], [], set()
    for geom in selected.geometry:
        if (
            geom is None
            or geom.is_empty
            or geom.geom_type not in ("LineString", "MultiLineString")
        ):
            positions.append(None)
            continue
        if geom.geom_type == "MultiLineString":
            start, end = geom.geoms[0].coords[0], geom.geoms[-1].coords[-1]
        else:
            start, end = geom.coords[0], geom.coords[-1]
        a = len(endpoints)
        endpoints.extend([(start[0], start[1]), (end[0], end[1])])
        positions.append((a, a + 1))
        same.add((a, a + 1))
    if not endpoints:
        raise ValueError(f"{country}: no eligible endpoints")
    mapped, coords = _merge_endpoints(np.asarray(endpoints), same, 0.0045)
    speed_lookup = speed.set_index("road_id")
    paved_speed = float(speed.V_normal.median())
    valid_positions = np.array(
        [i for i, p in enumerate(positions) if p is not None], dtype=int
    )
    selected = selected.iloc[valid_positions]
    ep = np.asarray([positions[i] for i in valid_positions], dtype=int)
    mapped = np.asarray(mapped)
    u, v = mapped[ep[:, 0]], mapped[ep[:, 1]]
    if np.any(u == v):
        raise ValueError("Eligible physical road collapsed into a self-loop")
    matched = selected.road_id.isin(speed_lookup.index).to_numpy()
    missing_unpaved = ~matched & selected.is_unpaved.to_numpy()
    if missing_unpaved.any():
        raise ValueError(
            f"Missing unpaved road speed: {selected.road_id.iloc[np.flatnonzero(missing_unpaved)[0]]}"
        )
    aligned = speed_lookup.reindex(selected.road_id)
    vn = aligned.V_normal.to_numpy(copy=True)
    ve = aligned.V_extreme.to_numpy(copy=True)
    vn[~matched], ve[~matched] = paved_speed, paved_speed
    pb = 1 - aligned.passable_rate_extreme.to_numpy()
    pb[~matched] = 0.0
    if not (
        np.isfinite(vn).all()
        and np.isfinite(ve).all()
        and (vn > 0).all()
        and (ve > 0).all()
    ):
        raise ValueError("Invalid speed in physical road partition")
    length = selected.length_km.to_numpy()
    edges = pd.DataFrame(
        {
            "road_id": selected.road_id.to_numpy(),
            "u": u,
            "v": v,
            "length_km": length,
            "w0": length / vn,
            "w1": length / ve,
            "surface": selected.Surface.to_numpy(),
            "country": country,
            "synthetic": False,
            "p_block": pb,
            "delta_V_pct": 100 * (ve / vn - 1),
            "speed_source": np.where(
                matched, "terrain_climate_speed", "legacy_paved_climate_neutral_median"
            ),
        }
    )
    nodes = pd.DataFrame(
        [{"node": n, "lon": c[0], "lat": c[1]} for n, c in coords.items()]
    )
    graph = make_graph(edges, len(nodes))
    components = graph.connected_components()
    labels = np.asarray(components.membership)
    lcc = int(np.argmax(components.sizes()))
    nodes["in_lcc"] = labels[nodes.node] == lcc
    edges["in_lcc"] = labels[edges.u] == lcc
    return edges, nodes


def prepare(args):
    import geopandas as gpd

    registry = pd.read_csv(args.registry)
    entry = registry.iloc[args.index]
    country, archive = entry.speed_country, entry.archive_country
    qc_path = args.source_qc_root / archive / "road_speed_alignment_qc.json"
    source_qc = json.loads(qc_path.read_text())
    shp = Path(source_qc["source_shapefile"])
    speed_path = args.speed_root / archive / args.scenario / f"{country}_road_speed.csv"
    speed = pd.read_csv(speed_path)
    if speed.road_id.duplicated().any() or speed.empty:
        raise ValueError("Speed table must have unique physical IDs")
    roads = gpd.read_file(shp)
    roads["road_id"] = [f"{country}_road_{i}" for i in range(len(roads))]
    roads = roads.to_crs("EPSG:4326")
    valid_geometry = (
        roads.geometry.notna()
        & ~roads.geometry.is_empty
        & roads.geometry.is_valid
        & roads.geom_type.isin(["LineString", "MultiLineString"])
    )
    invalid_geometry = roads.loc[~valid_geometry, ["road_id"]].copy()
    invalid_geometry["reason"] = "invalid_empty_or_non_line_source_geometry"
    # Match terrain/speed eligibility, retaining the original pre-filter IDs.
    roads = roads.loc[valid_geometry].copy()
    roads["length_km"] = roads.to_crs("ESRI:102022").geometry.length / 1000
    roads["is_unpaved"] = (
        roads.Surface.astype(str).str.lower().str.contains("unpaved", na=False)
    )
    roads = roads.loc[roads.length_km >= 0.1].copy()
    exclusions_path = args.speed_root / archive / "excluded_terrain_roads.csv"
    excluded_count = 0
    if exclusions_path.is_file():
        excluded = pd.read_csv(exclusions_path)
        excluded_mask = roads.road_id.isin(excluded.road_id)
        excluded_count = int(excluded_mask.sum())
        roads = roads.loc[~excluded_mask].copy()
    hashes = {
        "source_qc": sha256(qc_path),
        "speed": sha256(speed_path),
        "country_nodes_zip": sha256(args.country_nodes_zip),
    }
    if exclusions_path.is_file():
        hashes["terrain_exclusions"] = sha256(exclusions_path)
    with zipfile.ZipFile(args.country_nodes_zip) as z:
        city_raw = pd.read_csv(
            io.BytesIO(z.read(f"country_layer/{country}_city_nodes.csv"))
        )
    cities = city_raw.rename(columns={"pop_max": "population"}).copy()
    cities["city_id"] = [f"{country}_city_{i}" for i in range(len(cities))]
    cities["population"] = pd.to_numeric(cities.population, errors="raise")
    outputs = []
    for layer in ("country", "africa"):
        out = args.output_root / f"country={country}" / f"layer={layer}"
        if (out / "partition_manifest.json").exists():
            previous = json.loads((out / "partition_manifest.json").read_text())
            if (
                previous.get("status") != "PASS"
                or previous.get("input_sha256") != hashes
                or previous.get("code_commit") != args.code_commit
            ):
                raise ValueError(f"Existing partition has a different version: {out}")
            if any(
                sha256(out / name) != expected
                for name, expected in previous["outputs"].items()
            ):
                raise ValueError(f"Existing partition checksum failed: {out}")
            outputs.append(previous)
            continue
        edges, nodes = graph_partition(roads, speed, country, layer)
        snapped = snap_cities(cities, nodes, lcc_only=True)
        require_path(out).mkdir(parents=True, exist_ok=True)
        invalid_geometry.to_csv(out / "invalid_source_geometry.csv", index=False)
        for filename, table in (
            ("physical_roads.parquet", edges),
            ("nodes.parquet", nodes),
            ("cities_snapped.parquet", snapped),
        ):
            table.to_parquet(out / filename, index=False, compression="zstd")
        if layer == "country":
            pairs = route_pairs(edges, nodes, snapped)
            pairs.to_parquet(
                out / "route_decomposition.parquet", index=False, compression="zstd"
            )
            summarize_pairs(pairs).to_csv(out / "route_summary.csv", index=False)
            metrics, samples = sampled_network_metrics(edges, nodes)
            (out / "network_metrics.json").write_text(
                json.dumps(metrics, indent=2) + "\n"
            )
            pd.DataFrame({"node": samples}).to_csv(
                out / "efficiency_source_nodes.csv", index=False
            )
        manifest = {
            "status": "PASS",
            "country": country,
            "archive_country": archive,
            "layer": layer,
            "scenario": args.scenario,
            "code_commit": args.code_commit,
            "network_source_sha256": sha256(__file__),
            "input_sha256": hashes,
            "n_physical_roads": len(edges),
            "n_nodes": len(nodes),
            "n_lcc_nodes": int(nodes.in_lcc.sum()),
            "n_cities": len(snapped),
            "n_explicit_terrain_exclusions": excluded_count,
            "n_invalid_source_geometry_exclusions": len(invalid_geometry),
            "n_paved_default": int(
                (edges.speed_source == "legacy_paved_climate_neutral_median").sum()
            ),
            "outputs": {p.name: sha256(p) for p in out.iterdir() if p.is_file()},
        }
        (out / "partition_manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n"
        )
        outputs.append(manifest)
    print(json.dumps({"status": "PASS", "country": country, "layers": len(outputs)}))


def merge_africa(args):
    registry = pd.read_csv(args.registry)
    scope = None
    if getattr(args, "scope", None):
        from hpc.analysis_scope import load_scope, validate_countries

        scope = load_scope(args.scope)
        validate_countries(registry.speed_country, scope)
    if not scope and (len(registry) != 49 or registry.speed_country.nunique() != 49):
        raise ValueError("Expected 49 unique countries or an explicit scope")
    edge_parts, node_parts, input_hashes = [], [], {}
    offset = 0
    for entry in registry.itertuples():
        root = args.partition_root / f"country={entry.speed_country}" / "layer=africa"
        manifest_path = root / "partition_manifest.json"
        manifest = json.loads(manifest_path.read_text())
        if manifest["status"] != "PASS" or manifest["scenario"] != args.scenario:
            raise ValueError(f"Invalid network partition: {entry.archive_country}")
        edges = pd.read_parquet(root / "physical_roads.parquet")
        nodes = pd.read_parquet(root / "nodes.parquet")
        for filename in ("physical_roads.parquet", "nodes.parquet"):
            if sha256(root / filename) != manifest["outputs"][filename]:
                raise ValueError(f"Partition hash mismatch: {filename}")
        edges[["u", "v"]] += offset
        nodes["node"] += offset
        nodes["country"] = entry.speed_country
        border = (
            ((nodes.lon - nodes.lon.min()) < 0.5)
            | ((nodes.lon.max() - nodes.lon) < 0.5)
            | ((nodes.lat - nodes.lat.min()) < 0.5)
            | ((nodes.lat.max() - nodes.lat) < 0.5)
        )
        nodes["border_candidate"] = border
        offset += len(nodes)
        edge_parts.append(edges)
        node_parts.append(nodes)
        input_hashes[entry.archive_country] = sha256(manifest_path)
    edges, nodes = pd.concat(edge_parts, ignore_index=True), pd.concat(
        node_parts, ignore_index=True
    )
    border = nodes[nodes.border_candidate]
    # Cross-country tree pairs only: querying the full border cloud also
    # constructs millions of irrelevant within-country candidate pairs.
    groups = [
        (name, group.reset_index(drop=True))
        for name, group in border.groupby("country", sort=True)
    ]
    connector_parts = []
    for i, (_, a) in enumerate(groups[:-1]):
        xy_a = a[["lon", "lat"]].to_numpy()
        tree_a = cKDTree(xy_a)
        for _, b in groups[i + 1 :]:
            xy_b = b[["lon", "lat"]].to_numpy()
            gap = np.maximum(
                0,
                np.maximum(
                    xy_a.min(axis=0) - xy_b.max(axis=0),
                    xy_b.min(axis=0) - xy_a.max(axis=0),
                ),
            )
            if np.linalg.norm(gap) > 0.2:
                continue
            distance = tree_a.sparse_distance_matrix(
                cKDTree(xy_b), 0.2, output_type="coo_matrix"
            )
            if not distance.nnz:
                continue
            u = a.node.to_numpy()[distance.row]
            v = b.node.to_numpy()[distance.col]
            length = distance.data * 111
            connector_parts.append(
                pd.DataFrame(
                    {
                        "road_id": [
                            f"synthetic_border_{int(x)}_{int(y)}" for x, y in zip(u, v)
                        ],
                        "u": u,
                        "v": v,
                        "length_km": length,
                        "w0": length / 40,
                        "w1": length / 40,
                        "surface": "synthetic",
                        "country": "border",
                        "synthetic": True,
                        "p_block": 0.0,
                        "delta_V_pct": 0.0,
                        "speed_source": "legacy_border_40kmh",
                        "in_lcc": False,
                    }
                )
            )
    n_connectors = sum(len(part) for part in connector_parts)
    if connector_parts:
        edges = pd.concat([edges, *connector_parts], ignore_index=True)
    with zipfile.ZipFile(args.africa_nodes_zip) as z:
        raw = pd.read_csv(io.BytesIO(z.read("africa_layer/africa_nodes.csv")))
    from hpc.pan_africa_route_gate import validate_paper_od_nodes

    cities = validate_paper_od_nodes(
        raw,
        set(registry.speed_country),
        deferred_countries=set(scope["deferred_countries"]) if scope else None,
    )
    cities = cities.rename(
        columns={"node_id": "city_id", "name": "city_name", "pop_max": "population"}
    )
    if "population" not in cities:
        raise ValueError(
            f"Africa city population field missing: {cities.columns.tolist()}"
        )
    snapped = snap_cities(cities, nodes, lcc_only=False)
    require_path(args.output_root).mkdir(parents=True, exist_ok=True)
    out = args.output_root
    if (out / "manifest.json").exists():
        raise FileExistsError(out)
    for name, table in (
        ("physical_roads.parquet", edges),
        ("nodes.parquet", nodes),
        ("cities_snapped.parquet", snapped),
    ):
        table.to_parquet(out / name, compression="zstd", index=False)
    pairs = route_pairs(edges, nodes, snapped)
    pairs.to_parquet(
        out / "route_decomposition.parquet", compression="zstd", index=False
    )
    summarize_pairs(pairs).to_csv(out / "route_summary.csv", index=False)
    report = {
        "status": "PASS",
        "scenario": args.scenario,
        "code_commit": args.code_commit,
        "partition_manifest_sha256": input_hashes,
        "n_cities": len(snapped),
        "n_pairs": len(pairs),
        "n_synthetic_connectors": n_connectors,
        "n_physical_roads": int((~edges.synthetic).sum()),
        "outputs": {p.name: sha256(p) for p in out.iterdir() if p.is_file()},
    }
    report["included_countries"] = registry.speed_country.tolist()
    report["deferred_countries"] = scope["deferred_countries"] if scope else []
    report["country_count"] = len(registry)
    if scope:
        report["scope_id"] = scope["scope_id"]
        report["scope_sha256"] = sha256(args.scope)
    (out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n")
    print(
        json.dumps(
            {
                k: report[k]
                for k in ("status", "n_cities", "n_pairs", "n_synthetic_connectors")
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("--index", type=int, required=True)
    prep.add_argument("--source-qc-root", type=Path, required=True)
    prep.add_argument("--speed-root", type=Path, required=True)
    prep.add_argument("--country-nodes-zip", type=Path, required=True)
    merge = commands.add_parser("merge")
    merge.add_argument("--partition-root", type=Path, required=True)
    merge.add_argument("--africa-nodes-zip", type=Path, required=True)
    merge.add_argument("--scope", type=Path)
    for p in (prep, merge):
        p.add_argument("--registry", type=Path, required=True)
        p.add_argument("--scenario", default="baseline")
        p.add_argument("--output-root", type=Path, required=True)
        p.add_argument("--code-commit", required=True)
    args = parser.parse_args()
    prepare(args) if args.command == "prepare" else merge_africa(args)


if __name__ == "__main__":
    main()
