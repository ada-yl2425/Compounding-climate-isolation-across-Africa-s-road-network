"""Small synthetic gates for the road-level terrain preparation step."""

import json

import geopandas as gpd
import numpy as np
import pandas as pd
import pytest
import rasterio
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import LineString, MultiLineString

from hpc.terrain_attributes import (
    build_attributes,
    curvature_deg_km,
    sample_slope_degrees,
    resolve_slope_gaps,
    sha256,
    validate_raster_manifest,
)


def raster_fixture(tmp_path):
    path = tmp_path / "slope.tif"
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=3,
        height=3,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(1, 3, 1, 1),
        nodata=-9999,
    ) as dst:
        dst.write(
            np.array([[0, 10, -9999], [5, 20, 30], [40, 50, 91]], dtype="float32"), 1
        )
    return path


def test_curvature_straight_and_right_angle():
    transformer = Transformer.from_crs("EPSG:4326", "ESRI:102022", always_xy=True)
    line = LineString([(2, 1), (2.01, 1), (2.02, 1)])
    turn = LineString([(2, 1), (2.01, 1), (2.01, 1.01)])
    assert curvature_deg_km(line, transformer) < 0.1
    assert curvature_deg_km(turn, transformer) > 20


def test_slope_sampling_mask_oob_and_range(tmp_path):
    path = raster_fixture(tmp_path)
    values, meta = sample_slope_degrees(
        path, np.array([1.5, 3.5, 9.0, 3.5]), np.array([2.5, 2.5, 2.5, 0.5])
    )
    assert values[0] == 0.0
    assert np.isnan(values[1])
    assert np.isnan(values[2])
    assert np.isnan(values[3])
    assert meta["outside_count"] == 1


def test_local_slope_gap_resolution_never_invents_zero(tmp_path):
    path = raster_fixture(tmp_path)
    geometries = [
        LineString([(2.5, 2.5), (3.8, 2.5)]),
        LineString([(3.4, 2.5), (3.6, 2.5)]),
        LineString([(8.9, 2.5), (9.1, 2.5)]),
    ]
    result, methods, distances = resolve_slope_gaps(
        path,
        geometries,
        np.array([3.15, 3.5, 9.0]),
        np.array([2.5, 2.5, 2.5]),
        np.full(3, np.nan),
    )
    assert result[0] == 10
    assert methods[0] == "same_road_valid_median"
    assert np.isfinite(result[1]) and result[1] > 0
    assert methods[1] == "nearest_valid_pixel_within_2_cells"
    assert distances[1] <= 2
    assert np.isnan(result[2]) and methods[2] == "unresolved_excluded"


def test_slope_gap_batches_preserve_road_medians_and_fallbacks(tmp_path):
    path = raster_fixture(tmp_path)
    geometries = [
        MultiLineString([[(2.5, 2.5), (3.8, 2.5)], [(1.5, 1.5), (2.5, 1.5)]]),
        LineString([(3.4, 2.5), (3.6, 2.5)]),
        LineString([(8.9, 2.5), (9.1, 2.5)]),
        LineString([(1.4, 2.5), (1.6, 2.5)]),
    ]
    lon, lat = np.array([3.15, 3.5, 9.0, 1.5]), np.full(4, 2.5)
    initial = np.array([np.nan, np.nan, np.nan, 0.0])
    expected = resolve_slope_gaps(
        path, geometries, lon, lat, initial, point_batch_size=10_000
    )
    actual = resolve_slope_gaps(path, geometries, lon, lat, initial, point_batch_size=1)
    np.testing.assert_allclose(actual[0], expected[0], equal_nan=True)
    np.testing.assert_array_equal(actual[1], expected[1])
    np.testing.assert_allclose(actual[2], expected[2], equal_nan=True)
    # Independent whole-road sample median, including every multipart segment.
    points = []
    for line in geometries[0].geoms:
        vertices = np.asarray(line.coords)
        points.extend(
            vertices[
                np.unique(
                    np.linspace(0, len(vertices) - 1, min(256, len(vertices))).astype(
                        int
                    )
                )
            ]
        )
        points.extend(
            [
                (p.x, p.y)
                for p in (
                    line.interpolate(float(t), normalized=True)
                    for t in np.linspace(0, 1, 21)
                )
            ]
        )
    points = np.asarray(points)
    values, _ = sample_slope_degrees(path, points[:, 0], points[:, 1])
    assert actual[0][0] == np.median(values[np.isfinite(values)])
    assert actual[1].tolist() == [
        "same_road_valid_median",
        "nearest_valid_pixel_within_2_cells",
        "unresolved_excluded",
        "centroid",
    ]
    assert actual[0][3] == 0


def test_provenance_gate_rejects_unverified(tmp_path):
    raster = raster_fixture(tmp_path)
    with pytest.raises(ValueError, match="raster-manifest"):
        validate_raster_manifest(None, raster, engineering=False)
    manifest = tmp_path / "source.json"
    manifest.write_text(
        json.dumps(
            {
                "source_type": "GEE_EXPORT",
                "source_asset": "USGS/SRTMGL1_003",
                "source_band": "elevation",
                "slope_algorithm": "ee.Terrain.slope",
                "slope_unit": "degree",
                "export_scale_m": 1000,
                "raster_sha256": sha256(raster),
            }
        )
    )
    assert (
        validate_raster_manifest(manifest, raster, engineering=False)["slope_unit"]
        == "degree"
    )
    wrong = json.loads(manifest.read_text())
    wrong["raster_sha256"] = "0" * 64
    manifest.write_text(json.dumps(wrong))
    with pytest.raises(ValueError, match="SHA-256"):
        validate_raster_manifest(manifest, raster, engineering=False)


def test_build_attributes_keeps_source_row_id_and_does_not_fill_nodata(tmp_path):
    raster = raster_fixture(tmp_path)
    shp = tmp_path / "Demo.shp"
    roads = gpd.GeoDataFrame(
        {
            "Surface": ["paved", "unpaved", "unpaved"],
            "geometry": [
                LineString([(1.2, 2.4), (1.3, 2.4)]),
                LineString([(1.2, 2.4), (1.3, 2.4), (1.3, 2.5)]),
                LineString([(3.2, 2.4), (3.3, 2.4)]),
            ],
        },
        crs="EPSG:4326",
    )
    roads.to_file(shp)
    parquet = tmp_path / "terrain.parquet"
    qc_path = tmp_path / "terrain_qc.json"
    qc = build_attributes(
        shp, "Demo", raster, parquet, qc_path, manifest_path=None, engineering=True
    )
    table = pd.read_parquet(parquet)
    assert table.road_id.tolist() == ["Demo_road_1", "Demo_road_2"]
    assert qc["status"] == "ENGINEERING_ONLY"
    assert qc["slope_missing"] == 1
    assert table.loc[0, "curvature_deg_km"] > 0
    assert pd.isna(table.loc[1, "slope_deg"])
    assert qc["output_sha256"] == sha256(parquet)
