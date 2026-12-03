"""Audit exact duplicate/reversed geometry for selected physical source roads."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, hashlib, json
import pandas as pd
import geopandas as gpd
import shapely
from hpc.remaining49_pipeline import SHARED, registry, write, sha


def geometry_keys(geometry):
    return [
        hashlib.sha256(x).hexdigest()
        for x in shapely.to_wkb(
            shapely.normalize(geometry), output_dimension=2, byte_order=1
        )
    ]


def run(root, index):
    r = registry(root)[index]
    c = r["speed_country"]
    catalog = pd.read_parquet(
        root / "results/selection_catalog" / (c + ".parquet"), columns=["road_id"]
    ).drop_duplicates()
    qc = (
        SHARED
        / "road-speed-align49-7d691fa-20261027-223045/results/admin_units"
        / r["archive_country"]
        / "road_speed_alignment_qc.json"
    )
    source_meta = json.loads(qc.read_text())
    source = Path(source_meta["source_shapefile"])
    require(
        (sha(source) == source_meta["source_shapefile_sha256"]),
        ("Validation failed in selection_geometry49.py:17"),
    )
    roads = gpd.read_file(source)
    roads["road_id"] = [c + "_road_" + str(i) for i in range(len(roads))]
    eligible = pd.read_parquet(
        root
        / "inputs/partitions"
        / ("country=" + c)
        / "layer=africa/physical_roads.parquet",
        columns=["road_id"],
    )
    roads = roads.loc[roads.road_id.isin(eligible.road_id)].to_crs("EPSG:4326")
    require(
        (set(roads.road_id) == set(eligible.road_id)),
        ("Validation failed in selection_geometry49.py:22"),
    )
    geometry_dir = root / "results/road_geometries"
    require_path(geometry_dir).mkdir(exist_ok=True)
    pd.DataFrame(
        {
            "road_id": roads.road_id.to_numpy(),
            "geometry_wkb": shapely.to_wkb(
                roads.geometry.to_numpy(), output_dimension=2, byte_order=1
            ),
        }
    ).to_parquet(geometry_dir / (c + ".parquet"), index=False, compression="zstd")
    selected = roads.loc[roads.road_id.isin(catalog.road_id)]
    require(
        (set(selected.road_id) == set(catalog.road_id)),
        ("Validation failed in selection_geometry49.py:26"),
    )
    table = pd.DataFrame(
        {
            "road_id": selected.road_id.to_numpy(),
            "geometry_sha256": geometry_keys(selected.geometry.to_numpy()),
        }
    )
    out = root / "results/selection_geometry"
    require_path(out).mkdir(exist_ok=True)
    table.to_parquet(out / (c + ".parquet"), index=False, compression="zstd")
    write(
        out / (c + ".json"),
        {
            "status": "PASS",
            "country": c,
            "selected_distinct_source_roads": len(table),
            "exact_normalized_geometries": table.geometry_sha256.nunique(),
            "duplicate_geometry_rows": int(table.geometry_sha256.duplicated().sum()),
            "geometry_crs": "EPSG:4326",
            "all_eligible_graph_road_geometries": len(roads),
            "all_geometry_parquet_sha256": sha(geometry_dir / (c + ".parquet")),
            "definition": "Exact normalized 2D WKB in WGS84, reversing line direction and normalizing multipart ordering; no near-overlap geometric union or cost inference",
            "source_shapefile_sha256": sha(source),
            "code_sha256": sha(__file__),
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--index", type=int, required=True)
    a = p.parse_args()
    run(a.root, a.index)
