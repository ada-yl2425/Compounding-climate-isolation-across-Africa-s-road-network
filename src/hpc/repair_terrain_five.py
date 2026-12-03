"""Patch five country terrain gaps from aligned Earth Engine exports.

The archived rasters are never modified. The two output rasters retain their
grid, type, and all original finite values. Only country-masked slope NaNs and
the corresponding zero elevations are eligible for replacement.
"""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import struct
from pathlib import Path

import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.windows import Window
from shapely import wkb
from shapely.geometry import mapping

COUNTRIES = ("TZA", "CIV", "COG", "GMB", "SWZ")
ROAD_LABELS = {
    "TZA": "Tanzania",
    "CIV": "IvoryCoast",
    "COG": "Congo",
    "GMB": "Gambia",
    "SWZ": "Swaziland",
}
GPKG_ENVELOPE_BYTES = {0: 0, 1: 32, 2: 48, 3: 48, 4: 64}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def country_shapes(path: Path, table: str):
    connection = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        blobs = (row[0] for row in connection.execute(f'SELECT geom FROM "{table}"'))
        result = []
        for blob in blobs:
            if blob[:2] != b"GP":
                raise ValueError(f"Invalid GeoPackage geometry in {path}")
            envelope = (blob[3] >> 1) & 7
            offset = 8 + GPKG_ENVELOPE_BYTES[envelope]
            result.append((mapping(wkb.loads(blob[offset:])), 1))
        return result
    finally:
        connection.close()


def aligned_window(reference, export) -> Window:
    if reference.crs != export.crs or reference.count != 1 or export.count != 2:
        raise ValueError("Unexpected CRS or band count")
    old = reference.transform
    new = export.transform
    if max(abs(old.a - new.a), abs(old.e - new.e), abs(new.b), abs(new.d)) > 1e-12:
        raise ValueError("Export resolution/rotation differs from archive")
    col_f = (new.c - old.c) / old.a
    row_f = (new.f - old.f) / old.e
    col, row = round(col_f), round(row_f)
    if max(abs(col_f - col), abs(row_f - row)) > 1e-5:
        raise ValueError("Export pixel origin is not aligned with archive")
    window = Window(col, row, export.width, export.height)
    if (
        col < 0
        or row < 0
        or col + export.width > reference.width
        or row + export.height > reference.height
    ):
        raise ValueError("Export extends outside archived raster")
    return window


def road_support_mask(connection, country: str, export) -> np.ndarray:
    mask = np.zeros(export.shape, dtype=bool)
    rows = connection.execute(
        "SELECT geom FROM unpaved_network WHERE country=?", (ROAD_LABELS[country],)
    )
    for (blob,) in rows:
        # The supplied point GeoPackage uses an 8-byte header and little-endian Point WKB.
        if (
            blob[:2] != b"GP"
            or ((blob[3] >> 1) & 7) != 0
            or blob[8:13] != b"\x01\x01\x00\x00\x00"
        ):
            raise ValueError("Unexpected road point encoding")
        lon, lat = struct.unpack_from("<dd", blob, 13)
        col = int(np.floor((lon - export.transform.c) / export.transform.a))
        row = int(np.floor((lat - export.transform.f) / export.transform.e))
        if 0 <= col < export.width and 0 <= row < export.height:
            mask[row, col] = True
    return mask


def preflight(
    original_dir: Path, export_dir: Path, boundary_dir: Path, road_gpkg: Path
):
    patches = []
    roads = sqlite3.connect(f"file:{road_gpkg}?mode=ro", uri=True)
    with (
        rasterio.open(original_dir / "africa_slope_1km.tif") as old_slope,
        rasterio.open(original_dir / "africa_elevation_1km.tif") as old_elevation,
    ):
        if (
            old_slope.shape != old_elevation.shape
            or old_slope.transform != old_elevation.transform
        ):
            raise ValueError("Original slope/elevation grids differ")
        for code in COUNTRIES:
            export_path = export_dir / f"terrain_gee_{code}_1km.tif"
            boundary_path = boundary_dir / code / f"gadm41_{code}_2.gpkg"
            if not export_path.is_file() or not boundary_path.is_file():
                raise FileNotFoundError(f"Missing {code} export or boundary")
            with rasterio.open(export_path) as export:
                window = aligned_window(old_slope, export)
                if export.descriptions != ("elevation_m", "slope_deg"):
                    raise ValueError(f"Unexpected band names in {export_path}")
                new_elevation = export.read(1)
                new_slope = export.read(2)
                boundary_mask = rasterize(
                    country_shapes(boundary_path, f"gadm41_{code}_2"),
                    out_shape=export.shape,
                    transform=export.transform,
                    fill=0,
                    dtype="uint8",
                    all_touched=True,
                ).astype(bool)
                roads_mask = road_support_mask(roads, code, export)
                country_mask = boundary_mask | roads_mask
                old_s = old_slope.read(1, window=window)
                old_e = old_elevation.read(1, window=window)
                new_e_valid = np.isfinite(new_elevation) & (
                    new_elevation != export.nodata
                )
                new_s_valid = (
                    np.isfinite(new_slope)
                    & (new_slope != export.nodata)
                    & (new_slope >= 0)
                    & (new_slope <= 90)
                )
                overlap_e = country_mask & (old_e != 0) & new_e_valid
                if not np.array_equal(old_e[overlap_e], new_elevation[overlap_e]):
                    raise ValueError(
                        f"New elevation differs from existing valid elevation in {code}"
                    )
                overlap_s = country_mask & np.isfinite(old_s) & new_s_valid
                slope_abs = np.abs(old_s[overlap_s] - new_slope[overlap_s])
                slope_mae = float(slope_abs.mean()) if slope_abs.size else None
                if slope_mae is None or slope_mae > 0.15:
                    raise ValueError(
                        f"Slope overlap quality gate failed in {code}: {slope_mae}"
                    )
                fill_slope = country_mask & np.isnan(old_s) & new_s_valid & new_e_valid
                fill_elevation = fill_slope & (old_e == 0)
                missing_without_source = country_mask & np.isnan(old_s) & ~fill_slope
                # Original Int16 output cannot represent fractional or out-of-range elevations.
                replacement_e = new_elevation[fill_elevation]
                if replacement_e.size and (
                    np.any(replacement_e != np.rint(replacement_e))
                    or np.any(replacement_e < np.iinfo(np.int16).min)
                    or np.any(replacement_e > np.iinfo(np.int16).max)
                ):
                    raise ValueError(f"Invalid replacement elevations in {code}")
                qc = {
                    "country": code,
                    "repair_scope_pixels": int(country_mask.sum()),
                    "gadm_boundary_touched_pixels": int(boundary_mask.sum()),
                    "road_pixels_outside_boundary_mask": int(
                        (roads_mask & ~boundary_mask).sum()
                    ),
                    "original_slope_nan_pixels": int(
                        (country_mask & np.isnan(old_s)).sum()
                    ),
                    "filled_slope_pixels": int(fill_slope.sum()),
                    "remaining_slope_nan_without_source": int(
                        missing_without_source.sum()
                    ),
                    "elevation_zero_pixels_replaced": int(fill_elevation.sum()),
                    "elevation_zero_to_nonzero_pixels": int(
                        (fill_elevation & (new_elevation != 0)).sum()
                    ),
                    "existing_elevation_exact_overlap_pixels": int(overlap_e.sum()),
                    "existing_slope_overlap_pixels": int(overlap_s.sum()),
                    "existing_slope_overlap_mae_deg": slope_mae,
                    "existing_slope_overlap_p95_abs_deg": float(
                        np.quantile(slope_abs, 0.95)
                    ),
                    "export_sha256": sha256(export_path),
                    "boundary_sha256": sha256(boundary_path),
                }
                patches.append(
                    (
                        code,
                        window,
                        old_s,
                        old_e,
                        new_slope,
                        new_elevation,
                        fill_slope,
                        fill_elevation,
                        qc,
                    )
                )
                print(json.dumps(qc, ensure_ascii=False), flush=True)
    roads.close()
    return patches


def apply_patches(original_dir: Path, output_dir: Path, patches):
    require_path(output_dir).mkdir(parents=True, exist_ok=True)
    originals = [
        original_dir / "africa_slope_1km.tif",
        original_dir / "africa_elevation_1km.tif",
    ]
    finals = [output_dir / path.name for path in originals]
    temps = [output_dir / (path.name + ".partial") for path in originals]
    if any(path.exists() for path in finals + temps):
        raise FileExistsError(
            "Output or partial TIFF already exists; refusing to overwrite"
        )
    for source, temporary in zip(originals, temps):
        shutil.copyfile(source, temporary)
    try:
        with (
            rasterio.open(temps[0], "r+") as repaired_slope,
            rasterio.open(temps[1], "r+") as repaired_elevation,
        ):
            for code, window, old_s, old_e, new_s, new_e, fill_s, fill_e, _ in patches:
                slope = old_s.copy()
                elevation = old_e.copy()
                slope[fill_s] = new_s[fill_s]
                elevation[fill_e] = new_e[fill_e].astype(np.int16)
                repaired_slope.write(slope, 1, window=window)
                repaired_elevation.write(elevation, 1, window=window)
                print(f"PATCHED {code}", flush=True)
        with (
            rasterio.open(temps[0]) as repaired_slope,
            rasterio.open(temps[1]) as repaired_elevation,
        ):
            for code, window, old_s, old_e, new_s, new_e, fill_s, fill_e, _ in patches:
                slope = repaired_slope.read(1, window=window)
                elevation = repaired_elevation.read(1, window=window)
                if not np.array_equal(slope[~fill_s], old_s[~fill_s], equal_nan=True):
                    raise ValueError(f"Existing slope values changed in {code}")
                if not np.array_equal(slope[fill_s], new_s[fill_s]):
                    raise ValueError(f"Replacement slope readback mismatch in {code}")
                if not np.array_equal(elevation[~fill_e], old_e[~fill_e]):
                    raise ValueError(f"Existing elevation values changed in {code}")
                if not np.array_equal(
                    elevation[fill_e], new_e[fill_e].astype(np.int16)
                ):
                    raise ValueError(
                        f"Replacement elevation readback mismatch in {code}"
                    )
        for temporary, final in zip(temps, finals):
            os.replace(temporary, final)
    except Exception:
        # Keep partial files for forensic inspection on failure.
        raise
    return originals, finals


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--original-dir", type=Path, required=True)
    parser.add_argument("--export-dir", type=Path, required=True)
    parser.add_argument("--boundary-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--road-gpkg", type=Path, required=True)
    parser.add_argument("--preflight-only", action="store_true")
    args = parser.parse_args()
    patches = preflight(
        args.original_dir, args.export_dir, args.boundary_dir, args.road_gpkg
    )
    if args.preflight_only:
        return
    originals, finals = apply_patches(args.original_dir, args.output_dir, patches)
    manifest = {
        "status": "PASS",
        "date": "2026-10-30",
        "method": "Replace slope NaNs and corresponding zero elevations within GADM all-touched country pixels or five-country road pixels, from grid-aligned GEE SRTM exports; preserve all existing values",
        "source_asset": "USGS/SRTMGL1_003",
        "source_slope_algorithm": "ee.Terrain.slope on 1km reprojected elevation; degrees",
        "country_boundaries": "GADM 4.1 level 2 union, all-touched inclusion plus supplied unpaved_network road-point pixels",
        "road_gpkg_sha256": sha256(args.road_gpkg),
        "countries": [patch[-1] for patch in patches],
        "originals": {path.name: sha256(path) for path in originals},
        "outputs": {path.name: sha256(path) for path in finals},
    }
    manifest_path = args.output_dir / "terrain_repair_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    raster_manifest = {
        "source_type": "USER_ATTESTED_ARCHIVE",
        "raster_name": "africa_slope_1km.tif",
        "raster_sha256": manifest["outputs"]["africa_slope_1km.tif"],
        "slope_unit": "degree",
        "attestation": "The archive owner identified the original slope file on 2026-10-28 and supplied five GEE exports for the 2026-10-30 TIFF repair.",
        "unit_evidence": "Google Earth Engine ee.Terrain.slope returns degrees; existing archive values were interpreted as degrees in the model. Repaired pixels come from ee.Terrain.slope on grid-aligned 1 km SRTM elevation.",
        "source_asset": "USGS/SRTMGL1_003",
        "source_band": "elevation",
        "slope_algorithm": "ee.Terrain.slope on reprojected 1 km elevation for repaired pixels",
        "original_raster_sha256": manifest["originals"]["africa_slope_1km.tif"],
        "repair_manifest_sha256": sha256(manifest_path),
        "hybrid_archive_and_gee_repair": True,
    }
    (args.output_dir / "raster_manifest.json").write_text(
        json.dumps(raster_manifest, indent=2) + "\n"
    )
    print(f"PASS manifest={manifest_path}", flush=True)


if __name__ == "__main__":
    main()
