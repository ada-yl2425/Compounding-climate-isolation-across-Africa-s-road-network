"""Rebuild road-level terrain covariates from original FRST geometry.

Formal inputs accept an attested source archive with its recorded unit
interpretation; missing pixels use documented local sampling, never zero fill.
"""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import hashlib
import json
import math
import time
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from shapely.geometry import LineString, MultiLineString
from shapely.ops import linemerge, transform

ALGORITHM_VERSION = "terrain-attrs-v2-local-gap"
PROJECTED_CRS = "ESRI:102022"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def curvature_deg_km(geometry, transformer: Transformer) -> float:
    """Legacy-compatible sum of absolute heading changes per *whole* road km.

    Sub-1-cm coordinate steps are ignored; two-vertex straight segments have
    zero curvature. Empty/unsupported geometry is rejected by the caller.
    """
    projected = transform(transformer.transform, geometry)
    if isinstance(projected, MultiLineString):
        projected = linemerge(projected)
    lines = (
        list(projected.geoms) if isinstance(projected, MultiLineString) else [projected]
    )
    whole_length_km = sum(line.length for line in lines) / 1000.0
    if whole_length_km <= 0:
        return float("nan")
    angle_sum = 0.0
    for line in lines:
        coords = np.asarray(line.coords, dtype=float)
        if len(coords) < 3:
            continue
        delta = np.diff(coords, axis=0)
        keep = np.hypot(delta[:, 0], delta[:, 1]) > 0.01
        if keep.sum() < 2:
            continue
        angles = np.degrees(np.arctan2(delta[keep, 1], delta[keep, 0]))
        heading_change = np.abs(np.diff(angles))
        angle_sum += np.minimum(heading_change, 360.0 - heading_change).sum()
    return float(angle_sum / whole_length_km)


def validate_raster_manifest(path: Path, raster: Path, *, engineering: bool) -> dict:
    if engineering:
        return {
            "status": "UNVERIFIED_ENGINEERING_ONLY",
            "raster_sha256": sha256(raster),
            "caution": "This raster has no confirmed SRTM/GEE lineage or slope units.",
        }
    if not path:
        raise ValueError("Formal terrain requires --raster-manifest")
    manifest = json.loads(path.read_text())
    required = ("source_type", "slope_unit", "raster_sha256")
    missing = [key for key in required if key not in manifest]
    if missing:
        raise ValueError(f"Raster manifest missing: {missing}")
    if manifest["slope_unit"] != "degree":
        raise ValueError("Slope raster must be interpreted in degrees")
    if manifest["source_type"] == "GEE_EXPORT":
        if (
            manifest.get("source_asset") != "USGS/SRTMGL1_003"
            or manifest.get("source_band") != "elevation"
        ):
            raise ValueError("GEE source must match USGS/SRTMGL1_003 elevation")
        if manifest.get("slope_algorithm") != "ee.Terrain.slope":
            raise ValueError("GEE slope algorithm must be ee.Terrain.slope")
    elif manifest["source_type"] == "USER_ATTESTED_ARCHIVE":
        if not manifest.get("attestation") or not manifest.get("unit_evidence"):
            raise ValueError("Archived slope needs attestation and unit evidence")
    else:
        raise ValueError("Unrecognized slope source type")
    if manifest["raster_sha256"] != sha256(raster):
        raise ValueError("Slope raster SHA-256 differs from manifest")
    return manifest


def sample_slope_degrees(
    raster: Path, lon: np.ndarray, lat: np.ndarray
) -> tuple[np.ndarray, dict]:
    """Nearest-pixel centroid sampling in raster blocks, never filling gaps to zero.

    Sorting road centroids by raster block avoids millions of random reads and
    makes repeated roads in the same 1 km cell cheap to sample.
    """
    with rasterio.open(raster) as src:
        if src.count != 1 or src.crs is None or src.crs.to_epsg() != 4326:
            raise ValueError("Expected one-band EPSG:4326 slope raster")
        if abs(src.transform.b) > 1e-12 or abs(src.transform.d) > 1e-12:
            raise ValueError("Rotated slope rasters are unsupported")
        col = np.floor((lon - src.transform.c) / src.transform.a).astype(np.int64)
        row = np.floor((lat - src.transform.f) / src.transform.e).astype(np.int64)
        outside = (col < 0) | (col >= src.width) | (row < 0) | (row >= src.height)
        values = np.full(len(lon), np.nan, dtype=float)
        valid_index = np.flatnonzero(~outside)
        block_h, block_w = src.block_shapes[0]
        blocks_x = math.ceil(src.width / block_w)
        block_keys = (row[valid_index] // block_h) * blocks_x + (
            col[valid_index] // block_w
        )
        order = np.argsort(block_keys, kind="stable")
        sorted_index = valid_index[order]
        sorted_keys = block_keys[order]
        starts = (
            np.r_[0, np.flatnonzero(np.diff(sorted_keys)) + 1, len(sorted_keys)]
            if len(sorted_keys)
            else np.array([0])
        )
        for first, last in zip(starts[:-1], starts[1:]):
            indexes = sorted_index[first:last]
            key = int(sorted_keys[first])
            top = (key // blocks_x) * block_h
            left = (key % blocks_x) * block_w
            window = rasterio.windows.Window(
                left,
                top,
                min(block_w, src.width - left),
                min(block_h, src.height - top),
            )
            tile = src.read(1, window=window, masked=True)
            sampled = tile[row[indexes] - top, col[indexes] - left]
            values[indexes] = np.ma.filled(sampled.astype(float), np.nan)
        invalid = (~np.isfinite(values)) | (values < 0) | (values >= 90)
        values[invalid] = np.nan
        metadata = {
            "crs": str(src.crs),
            "shape": [src.height, src.width],
            "nodata": src.nodata,
            "mask_flags": [str(flag) for flag in src.mask_flag_enums[0]],
            "outside_count": int(outside.sum()),
            "invalid_or_masked_count": int(invalid.sum()),
            "sampled_blocks": int(len(starts) - 1),
            "warning": "A zero pixel is valid flat terrain only if raster source mask/provenance is documented.",
        }
    return values, metadata


def resolve_slope_gaps(
    raster, geometries, lon, lat, values, *, point_batch_size=100_000
):
    """Same-road valid median, then nearest valid pixel within two raster cells."""
    result = values.copy()
    methods = np.full(len(values), "centroid", dtype=object)
    distances = np.zeros(len(values))
    missing = np.flatnonzero(~np.isfinite(values))
    if point_batch_size < 1:
        raise ValueError("point_batch_size must be positive")
    point_coords, groups = [], []

    def resolve_batch():
        if not point_coords:
            return
        points = np.asarray(point_coords)
        sampled, _ = sample_slope_degrees(raster, points[:, 0], points[:, 1])
        # Points for one road are contiguous. Slicing its own segment avoids
        # scanning every road's points once for each missing road.
        for index, first, last in groups:
            road_samples = sampled[first:last]
            valid = road_samples[np.isfinite(road_samples)]
            if len(valid):
                result[index] = np.median(valid)
                methods[index] = "same_road_valid_median"
        point_coords.clear()
        groups.clear()

    for index in missing:
        first = len(point_coords)
        geom = geometries[index]
        parts = list(geom.geoms) if isinstance(geom, MultiLineString) else [geom]
        for line in parts:
            vertices = np.asarray(line.coords)
            selected = vertices[
                np.unique(
                    np.linspace(0, len(vertices) - 1, min(256, len(vertices))).astype(
                        int
                    )
                )
            ]
            points = [tuple(c[:2]) for c in selected]
            points += [
                (p.x, p.y)
                for p in (
                    line.interpolate(float(t), normalized=True)
                    for t in np.linspace(0, 1, 21)
                )
            ]
            point_coords.extend(points)
        groups.append((index, first, len(point_coords)))
        if len(point_coords) >= point_batch_size:
            resolve_batch()
    resolve_batch()
    with rasterio.open(raster) as src:
        for index in missing[~np.isfinite(result[missing])]:
            row, col = src.index(lon[index], lat[index])
            top, left = max(0, row - 2), max(0, col - 2)
            bottom, right = min(src.height, row + 3), min(src.width, col + 3)
            if top >= bottom or left >= right:
                methods[index] = "unresolved_excluded"
                distances[index] = np.nan
                continue
            tile = src.read(
                1,
                window=rasterio.windows.Window(left, top, right - left, bottom - top),
                masked=True,
            )
            raw = np.ma.filled(tile.astype(float), np.nan)
            rr, cc = np.where(np.isfinite(raw) & (raw >= 0) & (raw < 90))
            if len(rr):
                metric = (rr + top - row) ** 2 + (cc + left - col) ** 2
                closest = int(np.argmin(metric))
                if metric[closest] <= 4:
                    result[index] = raw[rr[closest], cc[closest]]
                    methods[index] = "nearest_valid_pixel_within_2_cells"
                    distances[index] = float(np.sqrt(metric[closest]))
                else:
                    methods[index] = "unresolved_excluded"
                    distances[index] = np.nan
            else:
                methods[index] = "unresolved_excluded"
                distances[index] = np.nan
    return result, methods, distances


def build_attributes(
    shp: Path,
    country: str,
    raster: Path,
    output: Path,
    qc_output: Path,
    *,
    manifest_path: Path | None,
    engineering: bool,
) -> dict:
    started = time.monotonic()
    source = validate_raster_manifest(manifest_path, raster, engineering=engineering)
    print(f"TERRAIN {country} reading_source", flush=True)
    roads = gpd.read_file(shp)
    print(
        f"TERRAIN {country} source_rows={len(roads)} elapsed_s={time.monotonic()-started:.1f}",
        flush=True,
    )
    if roads.crs is None:
        raise ValueError("Road source CRS is missing")
    roads["road_id"] = [f"{country}_road_{i}" for i in range(len(roads))]
    source_rows = len(roads)
    roads = roads.to_crs("EPSG:4326")
    if "Surface" not in roads:
        raise ValueError("FRST Surface column missing")
    unpaved = roads["Surface"].astype(str).str.lower().str.contains("unpaved", na=False)
    roads = roads.loc[unpaved].copy()
    good_geometry = roads.geometry.apply(
        lambda g: isinstance(g, (LineString, MultiLineString))
        and not g.is_empty
        and g.is_valid
    )
    rejected_geometry = int((~good_geometry).sum())
    roads = roads.loc[good_geometry].copy()
    projected = roads.to_crs(PROJECTED_CRS)
    roads["length_km"] = projected.geometry.length.to_numpy() / 1000.0
    rejected_short = int((roads.length_km < 0.05).sum())
    roads = roads.loc[roads.length_km >= 0.05].copy()
    # Use the same geographic centroid convention as the submitted speed code.
    centroids = roads.geometry.centroid
    roads["center_lon"] = centroids.x
    roads["center_lat"] = centroids.y
    transformer = Transformer.from_crs("EPSG:4326", PROJECTED_CRS, always_xy=True)
    print(f"TERRAIN {country} curvature_roads={len(roads)}", flush=True)
    roads["curvature_deg_km"] = [
        curvature_deg_km(g, transformer) for g in roads.geometry
    ]
    print(
        f"TERRAIN {country} centroid_slope elapsed_s={time.monotonic()-started:.1f}",
        flush=True,
    )
    slopes, raster_meta = sample_slope_degrees(
        raster, roads.center_lon.to_numpy(), roads.center_lat.to_numpy()
    )
    initial_missing = int((~np.isfinite(slopes)).sum())
    methods = np.full(len(slopes), "centroid", dtype=object)
    distances = np.zeros(len(slopes))
    if not engineering and initial_missing:
        print(
            f"TERRAIN {country} resolving_missing={initial_missing} point_batch_size=100000",
            flush=True,
        )
        slopes, methods, distances = resolve_slope_gaps(
            raster,
            list(roads.geometry),
            roads.center_lon.to_numpy(),
            roads.center_lat.to_numpy(),
            slopes,
        )
    print(
        f"TERRAIN {country} writing_checkpoint elapsed_s={time.monotonic()-started:.1f}",
        flush=True,
    )
    roads["slope_deg"] = slopes
    roads["slope_sampling_method"] = methods
    roads["slope_fallback_distance_cells"] = distances
    table = pd.DataFrame(
        roads[
            [
                "road_id",
                "length_km",
                "center_lon",
                "center_lat",
                "curvature_deg_km",
                "slope_deg",
                "slope_sampling_method",
                "slope_fallback_distance_cells",
            ]
        ]
    )
    table["terrain_source_sha256"] = source["raster_sha256"]
    table["algorithm_version"] = ALGORITHM_VERSION
    if table.road_id.duplicated().any():
        raise ValueError("Duplicate road IDs")
    if table.curvature_deg_km.isna().any() or (table.curvature_deg_km < 0).any():
        raise ValueError("Invalid curvature on eligible roads")
    require_path(output.parent).mkdir(parents=True, exist_ok=True)
    require_path(qc_output.parent).mkdir(parents=True, exist_ok=True)
    excluded = (
        table.loc[table.slope_deg.isna(), ["road_id"]].copy()
        if not engineering
        else pd.DataFrame(columns=["road_id"])
    )
    excluded["reason"] = "slope_missing_after_same_road_and_2_cell_search"
    excluded_path = output.parent / "excluded_terrain_roads.csv"
    excluded.to_csv(excluded_path, index=False)
    if not engineering:
        table = table.loc[table.slope_deg.notna()].copy()
    if table.empty:
        raise ValueError("No usable terrain roads remain")
    table.to_parquet(output, index=False)
    qc = {
        "status": (
            "ENGINEERING_ONLY"
            if engineering
            else (
                "USER_ATTESTED_CANDIDATE"
                if source["source_type"] == "USER_ATTESTED_ARCHIVE"
                else "PASS"
            )
        ),
        "country": country,
        "algorithm_version": ALGORITHM_VERSION,
        "source_shapefile": str(shp),
        "source_dbf_sha256": sha256(shp.with_suffix(".dbf")),
        "source_shp_sha256": sha256(shp),
        "source_rows": source_rows,
        "unpaved_rows": int(unpaved.sum()),
        "rejected_geometry": rejected_geometry,
        "rejected_short": rejected_short,
        "eligible_rows": len(table),
        "distinct_road_ids": int(table.road_id.nunique()),
        "slope_missing": int(table.slope_deg.isna().sum()),
        "slope_centroid_missing_before_fallback": initial_missing,
        "slope_same_road_fallback": int((methods == "same_road_valid_median").sum()),
        "slope_nearby_pixel_fallback": int(
            (methods == "nearest_valid_pixel_within_2_cells").sum()
        ),
        "terrain_excluded_rows": len(excluded),
        "excluded_terrain_roads_csv": str(excluded_path),
        "excluded_terrain_roads_sha256": sha256(excluded_path),
        "slope_zero": int((table.slope_deg == 0).sum()),
        "curvature_zero": int((table.curvature_deg_km == 0).sum()),
        "slope_deg_quantiles": {
            str(q): float(table.slope_deg.quantile(q)) for q in (0, 0.5, 0.9, 0.99, 1)
        },
        "curvature_deg_km_quantiles": {
            str(q): float(table.curvature_deg_km.quantile(q))
            for q in (0, 0.5, 0.9, 0.99, 1)
        },
        "raster": raster_meta,
        "provenance": source,
        "output_parquet": str(output),
        "output_sha256": sha256(output),
    }
    qc_output.write_text(json.dumps(qc, ensure_ascii=False, indent=2) + "\n")
    return qc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shp", type=Path, required=True)
    parser.add_argument("--country", required=True)
    parser.add_argument("--slope-raster", type=Path, required=True)
    parser.add_argument("--raster-manifest", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--qc-output", type=Path, required=True)
    parser.add_argument("--engineering-unverified", action="store_true")
    args = parser.parse_args()
    qc = build_attributes(
        args.shp,
        args.country,
        args.slope_raster,
        args.output,
        args.qc_output,
        manifest_path=args.raster_manifest,
        engineering=args.engineering_unverified,
    )
    print(
        json.dumps(
            {
                key: qc[key]
                for key in (
                    "status",
                    "country",
                    "eligible_rows",
                    "slope_missing",
                    "output_sha256",
                )
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
