"""Regression checks for graph identity, population weighting and input transfer."""

import hashlib
import io
import json
from pathlib import Path
import tarfile

import geopandas as gpd
import networkx as nx
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString

from hpc import download_inputs
from hpc.collect_random_precision49 import collect
from hpc.run_speed_country import terrain_input_hashes, climate_input_hashes
from preprocessing.compute_health_accessibility import population_weighted_stats
from recalc.paths import require_path


def test_unreachable_fraction_uses_population():
    result = population_weighted_stats(
        np.array([1.0, np.inf]), np.array([99.0, 1.0]), "normal"
    )
    assert result["pct_unreachable_normal"] == pytest.approx(0.01)


@pytest.mark.parametrize(
    "module",
    [
        "preprocessing.compute_health_accessibility",
        "result2.network_buffering_decomposition",
    ],
)
def test_parallel_roads_keep_independent_weights_and_fixed_route_identity(
    monkeypatch, tmp_path, module
):
    import importlib

    implementation = importlib.import_module(module)
    roads = gpd.GeoDataFrame(
        {
            "road_id": ["fast", "robust"],
            "Surface": ["unpaved", "unpaved"],
            "length_km": [10.0, 10.0],
        },
        geometry=[LineString([(0, 0), (0.1, 0)])] * 2,
        crs="EPSG:4326",
    )
    monkeypatch.setattr(gpd, "read_file", lambda _: roads.copy())
    speed = tmp_path / "speed.csv"
    pd.DataFrame(
        {
            "road_id": ["fast", "robust"],
            "V_normal": [10.0, 5.0],
            "V_extreme": [1.0, 5.0],
        }
    ).to_csv(speed, index=False)
    normal, extreme, _ = implementation.build_graphs(tmp_path / "roads.shp", speed)
    assert nx.shortest_path_length(normal, 0, 1, weight="weight") == 1.0
    assert nx.shortest_path_length(extreme, 0, 1, weight="weight") == 2.0
    if module.startswith("result2"):
        fixed = implementation.compute_direct_degradation(normal, extreme, [0])
        assert fixed[1]["t_g1_forced_path"] == 10.0


def test_terrain_cache_changes_when_dbf_or_raster_changes(tmp_path):
    shp = tmp_path / "roads.shp"
    for ext in [".shp", ".dbf", ".shx", ".prj"]:
        shp.with_suffix(ext).write_bytes(ext.encode())
    raster, manifest = tmp_path / "slope.tif", tmp_path / "source.json"
    raster.write_bytes(b"raster")
    manifest.write_text("{}")
    original = terrain_input_hashes(shp, raster, manifest)
    shp.with_suffix(".dbf").write_bytes(b"changed surface attributes")
    assert terrain_input_hashes(shp, raster, manifest) != original
    original = terrain_input_hashes(shp, raster, manifest)
    raster.write_bytes(b"changed slope values")
    assert terrain_input_hashes(shp, raster, manifest) != original


def test_speed_cache_changes_when_climate_content_changes(tmp_path):
    files = [tmp_path / name for name in ["pr.nc", "mrso.nc", "terrain.parquet"]]
    for p in files:
        p.write_bytes(p.name.encode())
    scenario = dict(pr=str(files[0]), mrso=str(files[1]))
    original = climate_input_hashes(scenario, files[2])
    files[0].write_bytes(b"new climate content, unchanged filename")
    assert climate_input_hashes(scenario, files[2]) != original


def test_download_checks_bytes_and_preserves_existing_inputs(tmp_path, monkeypatch):
    data = b"verified input"
    manifest = {
        "schema_version": 1,
        "files": [
            dict(
                path="roads/source.rar",
                url="https://example.org/source.rar",
                bytes=len(data),
                sha256=hashlib.sha256(data).hexdigest(),
            )
        ],
    }
    monkeypatch.setattr(download_inputs, "urlopen", lambda *a, **kw: io.BytesIO(data))
    assert download_inputs.download(manifest, tmp_path)["status"] == "PASS"
    (tmp_path / "roads/source.rar").write_bytes(b"local edit")
    with pytest.raises(ValueError, match="Existing input differs"):
        download_inputs.download(manifest, tmp_path)


def test_download_rejects_escape_and_bad_payload(tmp_path, monkeypatch):
    manifest = {
        "schema_version": 1,
        "files": [
            dict(
                path="../outside",
                url="https://example.org/source",
                bytes=1,
                sha256="0" * 64,
            )
        ],
    }
    with pytest.raises(ValueError, match="Unsafe"):
        download_inputs.download(manifest, tmp_path)
    manifest["files"][0]["path"] = "source"
    monkeypatch.setattr(download_inputs, "urlopen", lambda *a, **kw: io.BytesIO(b"x"))
    with pytest.raises(ValueError, match="mismatch"):
        download_inputs.download(manifest, tmp_path)
    assert not (tmp_path / "source").exists()


def test_collector_rejects_duplicate_archive_members(tmp_path):
    data = b"x\n1\n"
    name = "results/summary/table.csv"
    archive = tmp_path / "result.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        for _ in range(2):
            member = tarfile.TarInfo(name)
            member.size = len(data)
            stream.addfile(member, io.BytesIO(data))
    manifest = tmp_path / "manifest.json"
    inventory = tmp_path / "inventory.json"
    manifest.write_text(
        json.dumps(
            dict(
                status="PASS",
                bytes=archive.stat().st_size,
                sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
                member_count=1,
            )
        )
    )
    inventory.write_text(
        json.dumps(
            [dict(path=name, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())]
        )
    )
    with pytest.raises(ValueError, match="count or uniqueness"):
        collect(
            archive, manifest, inventory, tmp_path / "archives", tmp_path / "tables"
        )


def test_unconfigured_output_root_is_rejected():
    with pytest.raises(ValueError, match="Configure"):
        require_path(Path("<DATA_ROOT>/outputs"))


def test_capital_precedence_does_not_depend_on_input_order():
    from preprocessing.prepare_africa_layer import extract_capitals

    places = pd.DataFrame(
        dict(
            ADM0NAME=["Benin", "Benin"],
            FEATURECLA=["Admin-0 capital alt", "Admin-0 capital"],
            NAME=["Alternative", "Primary"],
            LONGITUDE=[1.0, 2.0],
            LATITUDE=[1.0, 2.0],
            POP_MAX=[100, 200],
        )
    )
    assert extract_capitals(places).iloc[0]["name"] == "Primary"
    assert extract_capitals(places.iloc[::-1]).iloc[0]["name"] == "Primary"


def test_facility_neighborhoods_keep_weighted_and_zero_population_definitions():
    from result2.facility_neighborhoods import neighborhood_metrics

    nodes = pd.DataFrame(
        dict(
            node_id=["b", "a", "c"],
            lon=[1.0, -1.0, 5.0],
            lat=[0.0, 0.0, 0.0],
            population=[3.0, 1.0, 0.0],
            delta_t=[2.0, 0.0, 8.0],
        )
    )
    facilities = pd.DataFrame(dict(lon=[0.0, 5.0], lat=[0.0, 0.0]))
    result = neighborhood_metrics(nodes, facilities, k=2)
    assert result.loc[0, "pw_delta_t"] == pytest.approx(1.5)
    zero = neighborhood_metrics(nodes.iloc[[2]], facilities.iloc[[1]])
    assert zero.loc[0, "pw_delta_t"] == 8.0
    assert zero.loc[0, "zero_population_fallback"]
    # A tie at the cutoff is resolved by the stored node identifier.
    one = neighborhood_metrics(nodes, facilities.iloc[[0]], k=1)
    assert one.loc[0, "pw_delta_t"] == 0.0


def test_stability_plot_rejects_summary_only_future_curves(tmp_path):
    from figures.fig03_ab import prepare_panel_a

    source = tmp_path / "summary.csv"
    pd.DataFrame(
        dict(
            period=[2045, 2065, 2085],
            spearman=[0.9, 0.8, 0.7],
            cv_change=[1.0, 2.0, 3.0],
            jaccard=[0.9, 0.8, 0.7],
        )
    ).to_csv(source, index=False)
    with pytest.raises(ValueError, match="period-specific"):
        prepare_panel_a(source, {"n_total": 1000})


def test_rotated_climate_coordinates_are_not_used_as_longitude_latitude():
    import xarray as xr
    from preprocessing.compute_road_speed import build_kdtree

    array = xr.DataArray(
        np.ones((1, 2, 2)),
        dims=["time", "rlat", "rlon"],
        coords=dict(time=[0], rlat=[0, 1], rlon=[0, 1]),
    )
    with pytest.raises(ValueError, match="rotated"):
        build_kdtree(array)
