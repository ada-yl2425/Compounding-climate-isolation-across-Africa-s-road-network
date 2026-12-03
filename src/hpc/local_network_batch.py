"""Country-batched legacy district networks, retaining source physical road IDs."""

from __future__ import annotations

from recalc.paths import require_path
import argparse
import json
import tarfile
import warnings
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.spatial import cKDTree
from hpc.network_batch import graph_partition, sampled_network_metrics, sha256
from hpc.physical_percolation import physical_bridges, run_percolation


def assign_districts(roads, boundaries, gid):
    """Legacy WGS84 centroid/within and nearest administrative centroid fallback."""
    import geopandas as gpd

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", UserWarning)
        points = gpd.GeoDataFrame(geometry=roads.geometry.centroid, crs=roads.crs)
        joined = gpd.sjoin(
            points, boundaries[[gid, "geometry"]], how="left", predicate="within"
        )
        joined = joined.loc[~joined.index.duplicated(keep="first")].reindex(roads.index)
        labels = joined[gid].copy()
        missing = labels.isna()
        if missing.any():
            center = boundaries.geometry.centroid
            tree = cKDTree(np.column_stack([center.x, center.y]))
            pts = points.loc[missing].geometry
            _, nearest = tree.query(np.column_stack([pts.x, pts.y]))
            labels.loc[missing] = boundaries[gid].to_numpy()[nearest]
    return labels, missing


def run(args):
    import geopandas as gpd

    registry = pd.read_csv(args.registry)
    entry = registry.iloc[args.index]
    country, archive = entry.speed_country, entry.archive_country
    c05 = pd.read_csv(args.boundary_registry).set_index("country_folder").loc[country]
    boundary = (
        args.boundary_root / c05.iso3 / f"gadm41_{c05.iso3}_{int(c05.admin_level)}.gpkg"
    )
    qc_path = args.source_qc_root / archive / "road_speed_alignment_qc.json"
    qc = json.loads(qc_path.read_text())
    shp = Path(qc["source_shapefile"])
    speed_path = args.speed_root / archive / "baseline" / f"{country}_road_speed.csv"
    speed = pd.read_csv(speed_path)
    if speed.empty or speed.road_id.duplicated().any():
        raise ValueError("Empty/duplicate speed IDs")
    roads = gpd.read_file(shp).to_crs(4326)
    roads["road_id"] = [f"{country}_road_{i}" for i in range(len(roads))]
    roads["length_km"] = roads.to_crs("ESRI:102022").geometry.length / 1000
    roads["is_unpaved"] = (
        roads.Surface.astype(str).str.lower().str.contains("unpaved", na=False)
    )
    roads = roads.loc[roads.is_unpaved & (roads.length_km >= 0.1)].copy()
    exclusion_path = args.speed_root / archive / "excluded_terrain_roads.csv"
    excluded_count = 0
    if exclusion_path.exists():
        mask = roads.road_id.isin(pd.read_csv(exclusion_path).road_id)
        excluded_count = int(mask.sum())
        roads = roads.loc[~mask].copy()
    # Explicitly exclude invalid source geometry rather than constructing fictional endpoints.
    valid = roads.geometry.notna() & ~roads.geometry.is_empty & roads.geometry.is_valid
    invalid_ids = roads.loc[~valid, ["road_id"]]
    roads = roads.loc[valid].copy()
    boundaries = gpd.read_file(boundary).to_crs(4326)
    gid = f"GID_{int(c05.admin_level)}"
    labels, fallback = assign_districts(roads, boundaries, gid)
    roads["district_gid"] = labels
    roads["centroid_fallback"] = fallback
    out = args.output_root / country
    require_path(out).mkdir(parents=True, exist_ok=True)
    assignment = roads[["road_id", "district_gid", "length_km", "centroid_fallback"]]
    assignment.to_parquet(
        out / "road_district_assignment.parquet", index=False, compression="zstd"
    )
    invalid_ids.to_csv(out / "invalid_source_geometry.csv", index=False)
    (
        metrics,
        curves,
        bridges,
        origins,
        removal,
        edge_parts,
        node_parts,
        efficiency_origins,
    ) = ([], [], [], [], [], [], [], [])
    skipped = []
    for identity, group in roads.groupby("district_gid", sort=True):
        if len(group) < 5:
            skipped.append(
                {
                    "district_gid": identity,
                    "n_roads": len(group),
                    "reason": "legacy_MIN_ROADS_5",
                }
            )
            continue
        print(f"DISTRICT {country} {identity} roads={len(group)}", flush=True)
        edges, nodes = graph_partition(group, speed, country, "country")
        metric, sources = sampled_network_metrics(edges, nodes)
        efficiency_origins.append(
            pd.DataFrame({"district_gid": identity, "node": sources})
        )
        curve, meta, order, fixed = run_percolation(edges, steps=50, sample_size=200)
        bridge = physical_bridges(edges)
        metrics.append(
            {
                "country": country,
                "district_gid": identity,
                "n_physical_roads": len(edges),
                "n_physical_bridges": len(bridge),
                **metric,
                **meta,
            }
        )
        for table, collection in (
            (curve, curves),
            (bridge, bridges),
            (fixed, origins),
            (order, removal),
            (edges, edge_parts),
            (nodes, node_parts),
        ):
            table["district_gid"] = identity
            collection.append(table)
    pd.DataFrame(metrics).to_json(
        out / "district_metrics.json", orient="records", indent=2
    )
    pd.DataFrame(skipped).to_csv(out / "skipped_districts.csv", index=False)
    for name, parts in (
        ("percolation_curves", curves),
        ("physical_bridges", bridges),
        ("percolation_origins", origins),
        ("removal_order", removal),
        ("physical_roads", edge_parts),
        ("nodes", node_parts),
        ("efficiency_origins", efficiency_origins),
    ):
        (pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()).to_parquet(
            out / f"{name}.parquet", index=False, compression="zstd"
        )
    hashes = {
        "source_qc": sha256(qc_path),
        "speed": sha256(speed_path),
        "boundary": sha256(boundary),
    }
    if hashes["boundary"] != c05.boundary_sha256:
        raise ValueError("Boundary checksum mismatch")
    if exclusion_path.exists():
        hashes["terrain_exclusions"] = sha256(exclusion_path)
    manifest = {
        "status": "PASS",
        "country": country,
        "archive_country": archive,
        "admin_level": int(c05.admin_level),
        "district_rule": "WGS84 road centroid within polygon; nearest WGS84 polygon centroid fallback; keep whole feature",
        "minimum_physical_roads": 5,
        "minimum_road_length_km": 0.1,
        "road_id_rule": "original country source feature position before filters",
        "n_completed_districts": len(metrics),
        "n_skipped_districts": len(skipped),
        "n_centroid_fallback": int(fallback.sum()),
        "n_terrain_excluded": excluded_count,
        "n_invalid_geometry_excluded": len(invalid_ids),
        "code_commit": args.code_commit,
        "input_sha256": hashes,
        "source_sha256": sha256(__file__),
        "outputs": {p.name: sha256(p) for p in out.iterdir() if p.is_file()},
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    package = args.output_root / f"{country}_local_network.tar.gz"
    with tarfile.open(package, "w:gz") as tar:
        tar.add(out, arcname=country)
    (args.output_root / f"{country}_archive.json").write_text(
        json.dumps(
            {
                "status": "PASS",
                "archive": package.name,
                "sha256": sha256(package),
                "manifest_sha256": sha256(out / "manifest.json"),
            },
            indent=2,
        )
        + "\n"
    )
    print(
        json.dumps({"status": "PASS", "country": country, "districts": len(metrics)}),
        flush=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "registry",
        "boundary-registry",
        "boundary-root",
        "source-qc-root",
        "speed-root",
        "output-root",
    ):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--code-commit", required=True)
    run(parser.parse_args())
