"""Export full >=50 m baseline unpaved-road speeds on original FRST lines.

The national network uses >=100 m roads. Keep that subset explicitly flagged,
but include every eligible baseline speed row for compatibility with the
original Fig. 2e road-speed map. No routing or speed model is rerun here.
"""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
from datetime import datetime, timezone
import argparse
import csv
import gc
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import traceback

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely

LAYER = "unpaved_delta_v"
NUMERIC = [
    "length_km",
    "V_normal",
    "V_extreme",
    "delta_V_pct",
    "speed_loss_pct",
    "speed_change_pct",
]


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def write(path, value):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(path)


def geometry_digest(geometries):
    h = hashlib.sha256()
    for wkb in shapely.to_wkb(
        shapely.normalize(geometries), output_dimension=2, byte_order=1
    ):
        h.update(wkb)
    return h.hexdigest()


def numeric_digest(frame):
    return hashlib.sha256(
        np.ascontiguousarray(frame[NUMERIC].to_numpy(dtype="<f8")).tobytes()
    ).hexdigest()


def run(args, state):
    root, out = args.root, args.output
    regional_root = Path(
        json.loads((root / "config/study_contract.json").read_text())[
            "regional_source_root"
        ]
    )
    entries = list(csv.DictReader((root / "config/registry.csv").open()))
    require(
        (len(entries) == 49 and len({r["speed_country"] for r in entries}) == 49),
        ("Validation failed in export_fig2e_roads49.py:63"),
    )
    # A small first country exercises export/read conventions before larger shards.
    entries.sort(key=lambda r: (r["speed_country"] != "Djibouti", r["speed_country"]))
    expected = pd.read_csv(out / "expected_country_network_metrics.csv").set_index(
        "country"
    )
    require((len(expected) == 49), ("Validation failed in export_fig2e_roads49.py:67"))
    gpkg = out / "fig2_e.gpkg"
    require(
        (not gpkg.exists() or args.resume), ("Do not append blindly to a prior export")
    )
    pyogrio.set_gdal_config_options(
        {"OGR_SQLITE_SYNCHRONOUS": "OFF", "OGR_SQLITE_CACHE": "256"}
    )
    qc_root = (
        root.parent / "road-speed-align49-7d691fa-20261027-223045/results/admin_units"
    )
    records = []
    if args.resume:
        require((gpkg.exists()), ("Validation failed in export_fig2e_roads49.py:74"))
        records = json.loads((out / "country_export_records.json").read_text())
        for record in records:
            # Previous committed shards passed the stricter >=-40 S guard.
            record.setdefault("roads_south_of_40S", 0)
        require(
            (len({r["country"] for r in records}) == len(records)),
            ("Validation failed in export_fig2e_roads49.py:79"),
        )
        info = pyogrio.read_info(gpkg, layer=LAYER)
        require(
            (info["features"] == sum(r["roads"] for r in records)),
            ("Validation failed in export_fig2e_roads49.py:81"),
        )
        require(
            (info["crs"] == "EPSG:4326"),
            ("Validation failed in export_fig2e_roads49.py:82"),
        )
        completed = {r["country"] for r in records}
        require(
            (completed <= {e["speed_country"] for e in entries}),
            ("Validation failed in export_fig2e_roads49.py:84"),
        )
        entries = [e for e in entries if e["speed_country"] not in completed]
        print(
            "RESUME_COMMITTED_COUNTRIES",
            len(records),
            sum(r["roads"] for r in records),
            flush=True,
        )
    for entry in entries:
        country, archive = entry["speed_country"], entry["archive_country"]
        state.update(
            stage="export", current_country=country, completed_countries=len(records)
        )
        write(out / "status.json", state)
        speed_folder = root / "inputs/speed" / archive / "baseline"
        speed_qc = json.loads((speed_folder / "qc.json").read_text())
        require(
            (
                speed_qc["status"] == "PASS"
                and speed_qc["scenario"]["label"] == "baseline"
            ),
            ("Validation failed in export_fig2e_roads49.py:93"),
        )
        require(
            (speed_qc["passability_count"] == 1),
            ("Validation failed in export_fig2e_roads49.py:94"),
        )
        require(
            (
                speed_qc["iterations"] == 12
                and abs(speed_qc["dt_year"] - 1 / 12) < 1e-12
            ),
            ("Validation failed in export_fig2e_roads49.py:95"),
        )
        require(
            (sha(speed_folder / "speed.parquet") == speed_qc["sha256"]),
            ("Validation failed in export_fig2e_roads49.py:96"),
        )
        speeds = pd.read_parquet(
            speed_folder / "speed.parquet",
            columns=["road_id", "length_km", "V_normal", "V_extreme"],
        )
        require(
            (len(speeds) == speed_qc["rows"] and speeds.road_id.is_unique),
            ("Validation failed in export_fig2e_roads49.py:98"),
        )
        require(
            ((speeds.length_km >= 0.05).all()),
            ("Validation failed in export_fig2e_roads49.py:99"),
        )
        require(
            (np.isfinite(speeds[["length_km", "V_normal", "V_extreme"]]).all().all()),
            ("Validation failed in export_fig2e_roads49.py:100"),
        )
        require(
            ((speeds[["V_normal", "V_extreme"]] > 0).all().all()),
            ("Validation failed in export_fig2e_roads49.py:101"),
        )
        source_qc = json.loads(
            (qc_root / archive / "road_speed_alignment_qc.json").read_text()
        )
        source = Path(source_qc["source_shapefile"])
        require(
            (sha(source) == source_qc["source_shapefile_sha256"]),
            ("Validation failed in export_fig2e_roads49.py:104"),
        )
        raw = pyogrio.read_dataframe(source, columns=["Surface"], use_arrow=True)
        require(
            (len(raw) == source_qc["source_features"] and raw.crs is not None),
            ("Validation failed in export_fig2e_roads49.py:106"),
        )
        prefix = country + "_road_"
        require(
            (speeds.road_id.str.startswith(prefix).all()),
            ("Validation failed in export_fig2e_roads49.py:108"),
        )
        positions = speeds.road_id.str[len(prefix) :].astype("int64").to_numpy()
        require(
            (len(np.unique(positions)) == len(speeds)),
            ("Validation failed in export_fig2e_roads49.py:110"),
        )
        require(
            (positions.min() >= 0 and positions.max() < len(raw)),
            ("Validation failed in export_fig2e_roads49.py:111"),
        )
        selected = raw.iloc[positions].reset_index(drop=True).to_crs(4326)
        del raw
        require(
            (selected.Surface.astype(str).str.lower().str.contains("unpaved").all()),
            ("Validation failed in export_fig2e_roads49.py:114"),
        )
        geometry = selected.geometry.to_numpy()
        require(
            (
                not shapely.is_missing(geometry).any()
                and not shapely.is_empty(geometry).any()
            ),
            ("Validation failed in export_fig2e_roads49.py:116"),
        )
        require(
            (
                shapely.is_valid(geometry).all()
                and np.isin(shapely.get_type_id(geometry), [1, 5]).all()
            ),
            ("Validation failed in export_fig2e_roads49.py:117"),
        )
        bounds = shapely.total_bounds(geometry)
        # South African source roads include Marion Island (~46.9 S, 37.8 E).
        # Preserve those original eligible rows; use the documented mainland
        # bbox when drawing the continental panel rather than deleting data.
        require(
            (
                bounds[0] >= -25
                and bounds[2] <= 60
                and bounds[1] >= -55
                and bounds[3] <= 40
            ),
            ((country, bounds)),
        )
        # Wrap single lines as one-part multilines; coordinates remain unchanged.
        single = shapely.get_type_id(geometry) == 1
        geometry[single] = shapely.multilinestrings(geometry[single, None])
        loss = 100 * (1 - speeds.V_extreme.to_numpy() / speeds.V_normal.to_numpy())
        edges_path = (
            root / "inputs/network" / ("country=" + country) / "physical_roads.parquet"
        )
        graph_manifest = json.loads(
            (
                regional_root
                / "inputs/partitions"
                / ("country=" + country)
                / "layer=country/partition_manifest.json"
            ).read_text()
        )
        require(
            (
                graph_manifest["status"] == "PASS"
                and sha(edges_path)
                == graph_manifest["outputs"]["physical_roads.parquet"]
            ),
            ("Validation failed in export_fig2e_roads49.py:129"),
        )
        edges = pd.read_parquet(
            edges_path,
            columns=[
                "road_id",
                "length_km",
                "w0",
                "w1",
                "delta_V_pct",
                "surface",
                "synthetic",
                "in_lcc",
            ],
        )
        require(
            (edges.road_id.is_unique and not edges.synthetic.any()),
            ("Validation failed in export_fig2e_roads49.py:131"),
        )
        require(
            (edges.surface.astype(str).str.lower().str.contains("unpaved").all()),
            ("Validation failed in export_fig2e_roads49.py:132"),
        )
        require(
            (len(edges) == int(expected.loc[country, "n_physical_roads"])),
            ("Validation failed in export_fig2e_roads49.py:133"),
        )
        lookup = speeds.set_index("road_id").reindex(edges.road_id)
        require(
            (lookup.notna().all().all()),
            ("Validation failed in export_fig2e_roads49.py:135"),
        )
        np.testing.assert_allclose(
            lookup.V_normal, edges.length_km / edges.w0, rtol=1e-12, atol=1e-12
        )
        np.testing.assert_allclose(
            lookup.V_extreme, edges.length_km / edges.w1, rtol=1e-12, atol=1e-12
        )
        np.testing.assert_allclose(
            edges.delta_V_pct.to_numpy(),
            100 * (lookup.V_extreme.to_numpy() / lookup.V_normal.to_numpy() - 1),
            rtol=1e-10,
            atol=1e-10,
        )
        network_loss = float(np.mean(100 * (1 - lookup.V_extreme / lookup.V_normal)))
        np.testing.assert_allclose(
            network_loss,
            float(expected.loc[country, "mean_physical_speed_reduction_pct"]),
            rtol=1e-9,
            atol=1e-8,
        )
        graph_lcc = speeds.road_id.map(edges.set_index("road_id").in_lcc)
        frame = gpd.GeoDataFrame(
            {
                "road_id": speeds.road_id.to_numpy(),
                "country": country,
                "Surface": selected.Surface.to_numpy(),
                "length_km": speeds.length_km.to_numpy(),
                "V_normal": speeds.V_normal.to_numpy(),
                "V_extreme": speeds.V_extreme.to_numpy(),
                "delta_V_pct": loss,
                "speed_loss_pct": loss,
                "speed_change_pct": -loss,
                "in_country_network": speeds.road_id.isin(edges.road_id).to_numpy(),
                "in_country_lcc": graph_lcc.map({True: 1.0, False: 0.0}).to_numpy(),
            },
            geometry=geometry,
            crs=4326,
        )
        record = {
            "country": country,
            "roads": len(frame),
            "network_roads_ge_100m": len(edges),
            "speed_only_roads_below_network_threshold": int(
                (~frame.in_country_network).sum()
            ),
            "speed_mean_loss_pct": float(loss.mean()),
            "network_mean_loss_pct": network_loss,
            "speed_loss_min_pct": float(loss.min()),
            "speed_loss_max_pct": float(loss.max()),
            "negative_loss_roads": int((loss < 0).sum()),
            "total_length_km": float(frame.length_km.sum()),
            "roads_south_of_40S": int((shapely.bounds(geometry)[:, 1] < -40).sum()),
            "source_geometry_sha256": source_qc["source_shapefile_sha256"],
            "source_speed_sha256": speed_qc["sha256"],
            "source_graph_sha256": graph_manifest["outputs"]["physical_roads.parquet"],
            "source_shapefile": str(source),
            "speed_baseline": speed_qc["scenario"],
            "geometry_digest": geometry_digest(frame.geometry.to_numpy()),
            "numeric_digest": numeric_digest(frame),
            "ID_digest": hashlib.sha256("\n".join(frame.road_id).encode()).hexdigest(),
        }
        pyogrio.write_dataframe(
            frame,
            gpkg,
            layer=LAYER,
            driver="GPKG",
            append=bool(records),
            geometry_type="MultiLineString",
            use_arrow=True,
            layer_options=(
                {"GEOMETRY_NAME": "geom", "SPATIAL_INDEX": "YES"}
                if not records
                else None
            ),
        )
        records.append(record)
        state.update(
            completed_countries=len(records),
            exported_roads=sum(r["roads"] for r in records),
            current_country=country,
        )
        write(out / "country_export_records.json", records)
        write(out / "status.json", state)
        print(
            "COUNTRY_EXPORTED",
            country,
            len(frame),
            "countries",
            len(records),
            flush=True,
        )
        del selected, geometry, speeds, edges, lookup, frame
        gc.collect()
    state.update(stage="validate", completed_countries=49)
    write(out / "status.json", state)
    total = sum(r["roads"] for r in records)
    with sqlite3.connect(gpkg) as c:
        c.execute("PRAGMA journal_mode=DELETE")
        c.execute("PRAGMA synchronous=FULL")
        c.execute("CREATE INDEX country_index ON unpaved_delta_v(country)")
        c.execute(
            "CREATE UNIQUE INDEX physical_road_id_unique ON unpaved_delta_v(road_id)"
        )
        c.commit()
        require(
            (c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]),
            ("Validation failed in export_fig2e_roads49.py:183"),
        )
        require(
            (not c.execute("PRAGMA foreign_key_check").fetchall()),
            ("Validation failed in export_fig2e_roads49.py:184"),
        )
        require(
            (c.execute("SELECT COUNT(*) FROM unpaved_delta_v").fetchone()[0] == total),
            ("Validation failed in export_fig2e_roads49.py:185"),
        )
        require(
            (
                c.execute("SELECT COUNT(*) FROM rtree_unpaved_delta_v_geom").fetchone()[
                    0
                ]
                == total
            ),
            ("Validation failed in export_fig2e_roads49.py:186"),
        )
        require(
            (
                c.execute(
                    "SELECT COUNT(DISTINCT country) FROM unpaved_delta_v"
                ).fetchone()[0]
                == 49
            ),
            ("Validation failed in export_fig2e_roads49.py:187"),
        )
    for i, record in enumerate(records):
        restored = pyogrio.read_dataframe(
            gpkg,
            layer=LAYER,
            where="country='" + record["country"] + "'",
            use_arrow=True,
        )
        require(
            (len(restored) == record["roads"] and restored.crs.to_epsg() == 4326),
            ("Validation failed in export_fig2e_roads49.py:190"),
        )
        require(
            (restored.geometry.notna().all() and not restored.geometry.is_empty.any()),
            ("Validation failed in export_fig2e_roads49.py:191"),
        )
        require(
            (
                restored.geometry.is_valid.all()
                and set(restored.geom_type) == {"MultiLineString"}
            ),
            ("Validation failed in export_fig2e_roads49.py:192"),
        )
        require(
            (
                geometry_digest(restored.geometry.to_numpy())
                == record["geometry_digest"]
            ),
            ("Validation failed in export_fig2e_roads49.py:193"),
        )
        require(
            (numeric_digest(restored) == record["numeric_digest"]),
            ("Validation failed in export_fig2e_roads49.py:194"),
        )
        require(
            (
                hashlib.sha256("\n".join(restored.road_id).encode()).hexdigest()
                == record["ID_digest"]
            ),
            ("Validation failed in export_fig2e_roads49.py:195"),
        )
        print("COUNTRY_READBACK_PASS", record["country"], len(restored), flush=True)
        state["validated_countries"] = i + 1
        write(out / "status.json", state)
        del restored
        gc.collect()
    for suffix in ["-wal", "-shm", "-journal"]:
        require(
            (not Path(str(gpkg) + suffix).exists()),
            ("Validation failed in export_fig2e_roads49.py:202"),
        )
    table = pd.DataFrame(
        [
            {
                k: v
                for k, v in r.items()
                if k not in ["speed_baseline", "source_shapefile"]
            }
            for r in records
        ]
    )
    table.to_csv(out / "fig2_e_roads_country_summary.csv", index=False)
    report = {
        "status": "PASS",
        "created_at_utc": now(),
        "layer": LAYER,
        "geometry_column": "geom",
        "countries": 49,
        "roads": total,
        "network_roads_ge_100m": int(table.network_roads_ge_100m.sum()),
        "rows_ge_50m_and_below_network_cutoff": int(
            table.speed_only_roads_below_network_threshold.sum()
        ),
        "crs": "EPSG:4326",
        "geometry_type": "MultiLineString",
        "map_scope": "All 49-country eligible baseline unpaved speed rows, >=50 m; full original road line coordinates, all components",
        "network_scope": "in_country_network selects the original >=100 m national-network cohort; in_country_lcc is null for roads outside that cohort",
        "recommended_plot_field": "speed_loss_pct",
        "delta_V_pct_definition": "100*(V_normal-V_extreme)/V_normal, positive=slowdown; alias speed_loss_pct; matches original compute_road_speed.py",
        "speed_change_pct_definition": "100*(V_extreme/V_normal-1), negative=slowdown; opposite sign to speed_loss_pct; matches network checkpoint delta_V_pct",
        "units": {
            "V_normal": "km/h, effective passability applied once",
            "V_extreme": "km/h, effective passability applied once",
            "length_km": "km",
            "speed_loss_pct": "percent",
        },
        "negative_loss_values": "retained, indicate modelled speed increase; no clipping",
        "original_mainland_plot_bbox": [-19.24, -36.63, 52.70, 39.14],
        "offshore_scope_note": "Full speed rows include South African offshore island roads outside the original continental plot bbox. Preserve in the source map; use bbox for the original mainland layout.",
        "offshore_coordinate_reference": "https://www.sanap.ac.za/explore/stations",
        "geometry_integrity": "All source geometries valid; normalized 2D WKB digests match every output geometry after one-part multiline wrapping",
        "speed_integrity": "SHA verified source baseline Parquet; exact numeric readback; same-road network weights match effective speeds; network country means match frozen 49-country CSV",
        "not_accessibility_loss": True,
        "percolation_csv": "fig2_e.csv remains inset-only; no road-level interpretation or 93.4% reproduction",
        "sqlite_integrity_check": "ok",
        "foreign_keys": "ok",
        "spatial_index_features": total,
        "unique_physical_road_ID_index": True,
        "country_index": True,
        "standalone_journal_mode": "DELETE",
        "gpkg_bytes": gpkg.stat().st_size,
        "gpkg_sha256": sha(gpkg),
        "source_root": str(root),
        "source_script_sha256": sha(__file__),
    }
    write(out / "fig2_e.validation.json", report)
    state.update(stage="package", validated_countries=49)
    write(out / "status.json", state)
    packed = out / "fig2_e.gpkg.zst"
    with packed.open("wb") as f:
        subprocess.run(["zstd", "-3", "-T4", "-c", str(gpkg)], stdout=f, check=True)
    prefix = "fig2e_map49_20261102"
    delivery = out / "delivery"
    require_path(delivery).mkdir()
    parts = []
    with packed.open("rb") as source:
        while True:
            content = source.read(240 * 1024 * 1024)
            if not content:
                break
            path = delivery / (prefix + ".gpkg.zst.part%03d" % (len(parts) + 1))
            path.write_bytes(content)
            parts.append(
                {
                    "file": path.name,
                    "bytes": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                }
            )
    for name in [
        "fig2_e.validation.json",
        "fig2_e_roads_country_summary.csv",
        "country_export_records.json",
    ]:
        shutil.copy2(out / name, delivery / (prefix + "." + name))
    manifest = {
        "status": "PASS",
        "created_at_utc": now(),
        "package_prefix": prefix,
        "compression": "one complete GeoPackage compressed with zstd, split only for bounded bulk transfer",
        "gpkg_bytes": report["gpkg_bytes"],
        "gpkg_sha256": report["gpkg_sha256"],
        "compressed_bytes": packed.stat().st_size,
        "compressed_sha256": sha(packed),
        "parts": parts,
        "sidecars": {
            p.name: {"bytes": p.stat().st_size, "sha256": sha(p)}
            for p in delivery.iterdir()
            if p.suffix in [".csv", ".json"]
        },
        "countries": 49,
        "roads": total,
        "network_roads_ge_100m": report["network_roads_ge_100m"],
    }
    write(delivery / (prefix + ".manifest.json"), manifest)
    state.update(
        status="PASS",
        stage="ready_for_relay",
        finished_at_utc=now(),
        delivery_parts=len(parts),
        compressed_bytes=packed.stat().st_size,
    )
    write(out / "status.json", state)
    print("FIG2E_FULL_MAP_READY", json.dumps(state), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    state = {
        "status": "RUNNING",
        "stage": "start",
        "started_at_utc": now(),
        "pbs_job_id": os.environ.get("PBS_JOBID"),
    }
    try:
        run(args, state)
    except BaseException as exc:
        state.update(
            status="FAILED",
            error=str(exc),
            traceback=traceback.format_exc(),
            finished_at_utc=now(),
        )
        write(args.output / "status.json", state)
        raise
