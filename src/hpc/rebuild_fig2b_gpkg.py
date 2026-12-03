"""Join frozen Fig. 2b district metrics to their original GADM geometries.

Build outside iCloud, validate the closed database, then publish one standalone
GeoPackage. Numeric attributes come only from the supplied CSV.
"""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
from datetime import datetime, timezone
import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile

import geopandas as gpd
import numpy as np
import pandas as pd
import pyogrio
import shapely


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def database_check(path, layer, expected):
    with sqlite3.connect(Path(path).as_uri() + "?mode=ro", uri=True) as c:
        require(
            (c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]),
            ("Validation failed in rebuild_fig2b_gpkg.py:33"),
        )
        require(
            (c.execute("PRAGMA foreign_key_check").fetchall() == []),
            ("Validation failed in rebuild_fig2b_gpkg.py:34"),
        )
        require(
            (c.execute("PRAGMA journal_mode").fetchone()[0] == "delete"),
            ("Validation failed in rebuild_fig2b_gpkg.py:35"),
        )
        table, kind, srs = c.execute(
            "SELECT table_name,data_type,srs_id FROM gpkg_contents"
        ).fetchone()
        require(
            ((table, kind, srs) == (layer, "features", 4326)),
            ("Validation failed in rebuild_fig2b_gpkg.py:39"),
        )
        quoted = '"' + layer.replace('"', '""') + '"'
        require(
            (c.execute("SELECT COUNT(*) FROM " + quoted).fetchone()[0] == expected),
            ("Validation failed in rebuild_fig2b_gpkg.py:41"),
        )
        require(
            (
                c.execute(
                    "SELECT COUNT(DISTINCT district_gid) FROM " + quoted
                ).fetchone()[0]
                == expected
            ),
            ("Validation failed in rebuild_fig2b_gpkg.py:42"),
        )
        geometry_column = c.execute(
            "SELECT column_name FROM gpkg_geometry_columns"
        ).fetchone()[0]
        index = "rtree_" + layer + "_" + geometry_column
        require(
            (
                c.execute('SELECT COUNT(*) FROM "' + index + '"').fetchone()[0]
                == expected
            ),
            ("Validation failed in rebuild_fig2b_gpkg.py:45"),
        )


def run(args):
    require(
        (not args.output.exists()),
        ("Choose a new output; existing artifacts are preserved"),
    )
    csv_sha = sha(args.csv)
    metrics = pd.read_csv(args.csv)
    require(
        (len(metrics) == 6431 and metrics.country.nunique() == 49),
        ("Validation failed in rebuild_fig2b_gpkg.py:52"),
    )
    require(
        (metrics.district_gid.notna().all() and metrics.district_gid.is_unique),
        ("Validation failed in rebuild_fig2b_gpkg.py:53"),
    )
    require(
        (metrics.notna().all().all()), ("Validation failed in rebuild_fig2b_gpkg.py:54")
    )
    numeric = list(metrics.select_dtypes("number").columns)
    require(
        (np.isfinite(metrics[numeric].to_numpy()).all()),
        ("Validation failed in rebuild_fig2b_gpkg.py:56"),
    )
    require(
        ((metrics.w0_efficiency > 0).all()),
        ("Validation failed in rebuild_fig2b_gpkg.py:57"),
    )
    formula_error = float(
        np.max(
            np.abs(
                metrics.efficiency_loss_pct
                - 100 * (1 - metrics.w1_efficiency / metrics.w0_efficiency)
            )
        )
    )
    require(
        (formula_error < 1e-7),
        (("CSV efficiency definition inconsistent", formula_error)),
    )
    require_path(args.output.parent).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fig2b-gpkg-build-") as folder:
        work = Path(folder)
        source = work / "source.gpkg"
        shutil.copyfile(args.geometry_source, source)
        source_sha = sha(source)
        with sqlite3.connect(source.as_uri() + "?mode=ro&immutable=1", uri=True) as c:
            require(
                (c.execute("PRAGMA integrity_check").fetchall() == [("ok",)]),
                ("Validation failed in rebuild_fig2b_gpkg.py:69"),
            )
        admin = gpd.read_file(
            source,
            layer=args.source_layer,
            columns=["country", "iso3", "admin_level", "district_gid"],
            engine="pyogrio",
        )
        require(
            (admin.crs.to_epsg() == 4326 and admin.district_gid.is_unique),
            ("Validation failed in rebuild_fig2b_gpkg.py:73"),
        )
        missing = sorted(set(metrics.district_gid) - set(admin.district_gid))
        require((not missing), (("Missing original district polygons", missing)))
        selected = (
            admin.set_index("district_gid").loc[metrics.district_gid].reset_index()
        )
        require(
            (selected.country.tolist() == metrics.country.tolist()),
            ("Country/ID mismatch"),
        )
        require(
            (selected.geometry.notna().all() and not selected.geometry.is_empty.any()),
            ("Validation failed in rebuild_fig2b_gpkg.py:78"),
        )
        require(
            (selected.geometry.is_valid.all()),
            ("Inspect invalid source geometries; do not silently modify boundaries"),
        )
        require(
            (set(selected.geom_type) == {"MultiPolygon"}),
            ("Validation failed in rebuild_fig2b_gpkg.py:80"),
        )
        result = gpd.GeoDataFrame(
            metrics.copy(), geometry=selected.geometry.to_numpy(), crs=admin.crs
        )
        result.insert(1, "iso3", selected.iso3.to_numpy())
        result.insert(2, "admin_level", selected.admin_level.to_numpy())
        built = work / "fig2_b.gpkg"
        result.to_file(
            built,
            layer=args.layer,
            driver="GPKG",
            engine="pyogrio",
            index=False,
            layer_options={"SPATIAL_INDEX": "YES", "GEOMETRY_NAME": "geom"},
            metadata={
                "TITLE": "Fig. 2b: district network efficiency",
                "DESCRIPTION": "6431 districts, 49 countries; join by district_gid; plot efficiency_loss_pct; signed CSV values preserved",
            },
        )
        with sqlite3.connect(built) as c:
            c.execute("PRAGMA journal_mode=DELETE")
            c.execute("PRAGMA synchronous=FULL")
        database_check(built, args.layer, len(metrics))
        restored = gpd.read_file(built, layer=args.layer, engine="pyogrio")
        require(
            (restored.crs.to_epsg() == 4326 and len(restored) == len(metrics)),
            ("Validation failed in rebuild_fig2b_gpkg.py:94"),
        )
        pd.testing.assert_frame_equal(
            restored[metrics.columns], metrics, check_exact=True
        )
        require(
            (
                shapely.equals_exact(
                    restored.geometry.to_numpy(), selected.geometry.to_numpy(), 0
                ).all()
            ),
            ("Validation failed in rebuild_fig2b_gpkg.py:96"),
        )
        require(
            (restored.geometry.is_valid.all() and not restored.geometry.is_empty.any()),
            ("Validation failed in rebuild_fig2b_gpkg.py:97"),
        )
        require(
            (not restored.geometry.isna().any()),
            ("Validation failed in rebuild_fig2b_gpkg.py:98"),
        )
        # A spatial-filter read also checks the RTree against actual features.
        bbox = (33, -5, 42, 6)
        filtered = gpd.read_file(built, layer=args.layer, bbox=bbox, engine="pyogrio")
        expected_ids = set(
            result.loc[result.intersects(shapely.box(*bbox)), "district_gid"]
        )
        require(
            (set(filtered.district_gid) == expected_ids and len(filtered) > 0),
            ("Validation failed in rebuild_fig2b_gpkg.py:103"),
        )
        for suffix in ["-wal", "-shm", "-journal"]:
            require(
                (not Path(str(built) + suffix).exists()),
                ("Validation failed in rebuild_fig2b_gpkg.py:105"),
            )
        expected_sha = sha(built)
        require((sha(args.csv) == csv_sha), ("CSV changed during build"))
        publishing = args.output.with_name("." + args.output.name + ".publishing")
        require(
            (not publishing.exists()),
            ("Validation failed in rebuild_fig2b_gpkg.py:109"),
        )
        shutil.copyfile(built, publishing)
        require(
            (sha(publishing) == expected_sha),
            ("Validation failed in rebuild_fig2b_gpkg.py:111"),
        )
        require(
            (not args.output.exists()),
            ("Validation failed in rebuild_fig2b_gpkg.py:112"),
        )
        os.replace(publishing, args.output)
        database_check(args.output, args.layer, len(metrics))
        cloud_read = gpd.read_file(args.output, layer=args.layer, engine="pyogrio")
        pd.testing.assert_frame_equal(
            cloud_read[metrics.columns], metrics, check_exact=True
        )
        require(
            (len(cloud_read) == 6431 and cloud_read.geometry.is_valid.all()),
            ("Validation failed in rebuild_fig2b_gpkg.py:117"),
        )
        require(
            (sha(args.output) == expected_sha),
            ("Validation failed in rebuild_fig2b_gpkg.py:118"),
        )
        report = {
            "status": "PASS",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "file": str(args.output),
            "layer": args.layer,
            "rows": len(result),
            "countries": 49,
            "crs": "EPSG:4326",
            "geometry_type": "MultiPolygon",
            "csv": str(args.csv),
            "csv_sha256": csv_sha,
            "geometry_source": str(args.geometry_source),
            "geometry_source_layer": args.source_layer,
            "geometry_source_sha256": source_sha,
            "source_geometry_rows": len(admin),
            "source_polygons_without_CSV_row_omitted": len(admin) - len(result),
            "join": "one-to-one district_gid, exact country cross-check, CSV row order",
            "numeric_values_identical_to_csv": True,
            "all_source_geometry_coordinates_preserved": True,
            "invalid_geometry_count": 0,
            "missing_geometry_count": 0,
            "duplicate_ID_count": 0,
            "efficiency_formula_max_rounding_error_pp": formula_error,
            "efficiency_loss_pct_range": [
                float(metrics.efficiency_loss_pct.min()),
                float(metrics.efficiency_loss_pct.max()),
            ],
            "negative_values": "preserved exactly from supplied CSV; no clipping or redefinition",
            "sqlite_integrity_check": "ok",
            "foreign_key_check": "ok",
            "journal_mode": "delete",
            "spatial_index_features": len(result),
            "bbox_filter_read_verified": True,
            "standalone_no_WAL_SHM_journal_required": True,
            "direct_iCloud_path_read_verified": True,
            "sha256": expected_sha,
            "bytes": args.output.stat().st_size,
            "software": {
                "geopandas": gpd.__version__,
                "pyogrio": pyogrio.__version__,
                "shapely": shapely.__version__,
            },
        }
        args.output.with_suffix(".validation.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n"
        )
        print(json.dumps(report, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, required=True)
    parser.add_argument("--geometry-source", type=Path, required=True)
    parser.add_argument("--source-layer", default="district_od_fill")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--layer", default="district_efficiency")
    run(parser.parse_args())
