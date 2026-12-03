"""Archive completed country partitions and export GIS data without drawing figures.

Run on cx3 in the production geospatial environment. Partial country exports
remain explicitly partial; scheduler success never implies scientific release.
"""

from recalc.paths import require_path

from recalc.validation import require
import argparse
import hashlib
import json
import shutil
import tarfile
from pathlib import Path


def digest(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def verified_copy(folder, manifest_name, output, hash_key):
    manifest = json.loads((folder / manifest_name).read_text())
    files = manifest[hash_key]
    for filename, expected in files.items():
        source = folder / filename
        if digest(source) != expected:
            raise ValueError("Checksum mismatch: " + str(source))
    require_path(output).mkdir(parents=True, exist_ok=False)
    for filename in list(files) + [manifest_name]:
        shutil.copy2(folder / filename, output / filename)
    return manifest


def check_gpkg(path):
    import sqlite3

    with sqlite3.connect(str(path)) as con:
        require(
            (con.execute("PRAGMA quick_check").fetchone()[0] == "ok"),
            ("Validation failed in export_paper_data_snapshot.py:38"),
        )
        rows = con.execute(
            "SELECT table_name, geometry_type_name, srs_id FROM gpkg_geometry_columns"
        ).fetchall()
        require(
            (rows and all(row[2] == 4326 for row in rows)),
            ("Validation failed in export_paper_data_snapshot.py:40"),
        )
    return rows


def export_snapshot(args):
    import geopandas as gpd
    import numpy as np
    import pandas as pd

    root, speed, output = args.run_root, args.speed_root, args.output
    require_path(output).mkdir(parents=True, exist_ok=False)
    stats, viz = output / "statistics", output / "visualization"
    require_path(stats).mkdir()
    require_path(viz).mkdir()
    registry = pd.read_csv(speed / "road_speed_alignment_registry_2026-10-27.csv")
    boundaries = pd.read_csv(args.c05_root / "inputs/c05_input_registry.csv").set_index(
        "country_folder"
    )
    records = []
    # Snapshot only country shards with an existing complete manifest.
    network = sorted(
        (root / "network/results/partitions").glob(
            "country=*/layer=country/partition_manifest.json"
        )
    )
    for manifest_path in network:
        folder = manifest_path.parent
        m = json.loads(manifest_path.read_text())
        country = m["country"]
        if m["status"] != "PASS":
            continue
        for layer in ("country", "africa"):
            source = folder.parent / ("layer=" + layer)
            verified_copy(
                source,
                "partition_manifest.json",
                stats / "network" / ("country=" + country) / ("layer=" + layer),
                "outputs",
            )
        v = viz / "main/Fig02_network_amplification/partial_countries" / country
        require_path(v).mkdir(parents=True)
        pairs = pd.read_parquet(folder / "route_decomposition.parquet")
        pairs["country"] = country
        pairs["increase_pct"] = pairs["net_increase_pct"]
        # Preserve physical path IDs as JSON, not a Python repr in the CSV.
        pairs["baseline_path_road_ids"] = pairs.baseline_path_road_ids.map(
            lambda x: json.dumps(list(x))
        )
        pairs.to_csv(v / "within_country_city_pairs.csv", index=False)
        metrics = json.loads((folder / "network_metrics.json").read_text())
        pd.DataFrame(
            [
                {
                    "country": country,
                    "road_deg_mean": metrics["mean_physical_speed_reduction_pct"],
                    **metrics,
                }
            ]
        ).to_csv(v / "country_network_metrics.csv", index=False)
        entry = registry.loc[registry.speed_country == country].iloc[0]
        qc = json.loads(
            (
                args.source_qc_root
                / entry.archive_country
                / "road_speed_alignment_qc.json"
            ).read_text()
        )
        roads = gpd.read_file(qc["source_shapefile"])
        roads["road_id"] = [country + "_road_" + str(i) for i in range(len(roads))]
        roads = roads.to_crs(4326)
        speed_path = (
            speed
            / "results/countries"
            / entry.archive_country
            / "baseline/speed.parquet"
        )
        speeds = pd.read_parquet(speed_path)
        selected = roads.loc[
            roads.road_id.isin(speeds.road_id), ["road_id", "geometry"]
        ].merge(speeds, on="road_id", validate="one_to_one")
        selected["country"] = country
        selected["delta_V_pct"] = 100 * (selected.V_extreme / selected.V_normal - 1)
        selected["geometry_source"] = (
            "original source road feature; no straight endpoint reconstruction"
        )
        selected["feature_state"] = "recalculated_country_partial_release"
        if len(selected) != len(speeds) or selected.road_id.duplicated().any():
            raise ValueError("Road geometry/speed join failed: " + country)
        map_dir = (
            viz / "main/Fig02_network_amplification/e_road_speed/partial_countries"
        )
        require_path(map_dir).mkdir(parents=True, exist_ok=True)
        gpkg = map_dir / (country + "_unpaved_delta_v.gpkg")
        selected.to_file(gpkg, layer="unpaved_delta_v", driver="GPKG", index=False)
        layers = check_gpkg(gpkg)
        records.append(
            {
                "stage": "network",
                "country": country,
                "status": "PARTIAL_COUNTRY_HASH_VERIFIED",
                "source_manifest": str(manifest_path),
                "gpkg_layers": layers,
            }
        )
    for metadata in sorted(
        (root / "health/results").glob("country=*/health_metadata.json")
    ):
        folder = metadata.parent
        m = json.loads(metadata.read_text())
        country = m["country"]
        if m["status"] != "COMPUTED_REQUIRES_OUTPUT_REVIEW":
            continue
        verified_copy(
            folder,
            "health_metadata.json",
            stats / "health" / ("country=" + country),
            "output_sha256",
        )
        v = viz / "main/Fig03_inequality/partial_countries" / country
        require_path(v).mkdir(parents=True)
        summary = pd.read_csv(folder / "health_summary.csv")
        summary.to_csv(v / "health_summary.csv", index=False)
        long = []
        for row in summary.to_dict("records"):
            for h in (0.5, 1.0, 2.0, 4.0):
                a = row["coverage_normal_" + format(h, "g") + "h_included"]
                b = row["coverage_extreme_" + format(h, "g") + "h_included"]
                long.append(
                    {
                        "country": country,
                        "snap_km": row["snap_km"],
                        "sample": row["sample"],
                        "threshold_min": h * 60,
                        "normal_pct": 100 * a,
                        "extreme_pct": 100 * b,
                        "loss_pp": 100 * (a - b),
                        "included_population": row["included_population"],
                        "total_country_population": row["total_country_population"],
                        "coverage_denominator": "included_population",
                        "release_state": "PARTIAL_REQUIRES_SCIENTIFIC_REVIEW",
                    }
                )
        pd.DataFrame(long).to_csv(v / "coverage_thresholds.csv", index=False)
        nodes = pd.read_parquet(folder / "node_accessibility.parquet")
        nodegeo = gpd.GeoDataFrame(
            nodes, geometry=gpd.points_from_xy(nodes.lon, nodes.lat), crs=4326
        )
        nodegeo.to_file(
            v / (country + "_health_nodes.gpkg"),
            layer="health_nodes",
            driver="GPKG",
            index=False,
        )
        check_gpkg(v / (country + "_health_nodes.gpkg"))
        records.append(
            {
                "stage": "health",
                "country": country,
                "status": "COMPUTED_HASH_VERIFIED_REQUIRES_SCIENTIFIC_REVIEW",
                "source_manifest": str(metadata),
            }
        )
    for metadata in sorted((root / "local/results").glob("*/manifest.json")):
        folder = metadata.parent
        m = json.loads(metadata.read_text())
        country = m["country"]
        if m["status"] != "PASS":
            continue
        verified_copy(folder, "manifest.json", stats / "local" / country, "outputs")
        b = boundaries.loc[country]
        source = (
            args.c05_root
            / "inputs/boundaries"
            / b.iso3
            / ("gadm41_" + b.iso3 + "_" + str(int(b.admin_level)) + ".gpkg")
        )
        admin = gpd.read_file(source).to_crs(4326)
        admin["district_gid"] = admin["GID_" + str(int(b.admin_level))]
        metrics = pd.read_json(folder / "district_metrics.json")
        admin = admin.merge(
            metrics, on="district_gid", how="left", validate="one_to_one"
        )
        admin["country"] = country
        admin["district_id"] = admin.district_gid
        admin["dE_pct"] = admin.efficiency_loss_pct
        admin["mean_road_degradation_pct"] = admin.mean_physical_speed_reduction_pct
        denom = admin.mean_road_degradation_pct.to_numpy(float)
        admin["amplification_ratio"] = np.divide(
            admin.dE_pct.to_numpy(float),
            denom,
            out=np.full(len(admin), np.nan),
            where=denom > 0,
        )
        admin["ratio_zero_or_missing_denominator"] = ~(denom > 0)
        admin["release_state"] = (
            "district_level_partial; paper_caption_country_level_requires_resolution"
        )
        v = (
            viz
            / "main/Fig02_network_amplification/b_district_amplification/partial_countries"
        )
        require_path(v).mkdir(parents=True, exist_ok=True)
        gpkg = v / (country + "_district_od_fill.gpkg")
        admin.to_file(gpkg, layer="district_od_fill", driver="GPKG", index=False)
        check_gpkg(gpkg)
        records.append(
            {
                "stage": "local",
                "country": country,
                "status": "PARTIAL_COUNTRY_HASH_VERIFIED",
                "source_manifest": str(metadata),
            }
        )
    # Persist expected vs included countries so a partial snapshot cannot look continental.
    meta = {
        "status": "PARTIAL_COUNTRY_SNAPSHOT_NOT_49_COUNTRY_RELEASE",
        "run_root": str(root),
        "expected_countries": 49,
        "records": records,
        "time_unit": "hours",
        "length_unit": "km",
        "map_crs": "EPSG:4326",
        "geometry": "source road features, source GADM polygons, or measured node coordinates",
        "scientific_review": "Healthcare remains COMPUTED_REQUIRES_OUTPUT_REVIEW. No full-continent mean or regression is inferred from this snapshot.",
    }
    files = {}
    for p in output.rglob("*"):
        if p.is_file():
            files[str(p.relative_to(output))] = {
                "sha256": digest(p),
                "bytes": p.stat().st_size,
            }
    meta["files"] = files
    (output / "snapshot_manifest.json").write_text(json.dumps(meta, indent=2) + "\n")
    package = output.with_suffix(".tar.gz")
    with tarfile.open(package, "w:gz", compresslevel=1) as t:
        for p in sorted(output.iterdir()):
            t.add(p, arcname=p.name)
    Path(str(package) + ".sha256").write_text(
        digest(package) + "  " + package.name + "\n"
    )
    print(
        json.dumps(
            {
                "package": str(package),
                "bytes": package.stat().st_size,
                "records": len(records),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("run-root", "speed-root", "c05-root", "source-qc-root", "output"):
        p.add_argument("--" + name, type=Path, required=True)
    export_snapshot(p.parse_args())
