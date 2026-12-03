import math

import pandas as pd
import pytest

pytest.importorskip("igraph")
from hpc.network_batch import graph_partition, route_pairs, snap_cities, summarize_pairs


def test_multiedge_routes_hold_physical_identity_and_allow_zero_border():
    edges = pd.DataFrame(
        [
            ("a", 0, 1, 1.0, 10.0, 10.0, False),
            ("b", 0, 1, 2.0, 2.0, 10.0, False),
            ("border", 1, 2, 0.0, 0.0, 0.0, True),
            ("c", 2, 3, 1.0, 1.0, 10.0, False),
        ],
        columns=["road_id", "u", "v", "w0", "w1", "length_km", "synthetic"],
    )
    nodes = pd.DataFrame(
        {
            "node": [0, 1, 2, 3, 4],
            "lon": [0, 1, 1, 2, 20],
            "lat": [0] * 5,
            "in_lcc": [True] * 4 + [False],
        }
    )
    cities = pd.DataFrame(
        {
            "city_id": ["A", "B", "C"],
            "node": [0, 3, 4],
            "population": [2.0, 3.0, 1.0],
            "country_folder": ["X", "Y", "Z"],
        }
    )
    pairs = route_pairs(edges, nodes, cities)
    ab = pairs.iloc[0]
    assert ab.baseline_path_road_ids == ["a", "border", "c"]
    assert (
        ab.t_baseline_h == 2
        and ab.t_fixed_extreme_h == 11
        and ab.t_rerouted_extreme_h == 3
    )
    assert (pairs.status == "unreachable").sum() == 2
    summary = summarize_pairs(pairs)
    assert summary.iloc[0].n_pairs == 3
    assert summary.iloc[0].n_connected == 1
    assert math.isclose(summary.iloc[0].equal_net_increase_pct, 50)


def test_city_snap_uses_lcc_only_when_requested():
    nodes = pd.DataFrame(
        {"node": [0, 1], "lon": [0.0, 10.0], "lat": [0.0, 0.0], "in_lcc": [True, False]}
    )
    cities = pd.DataFrame({"city_id": ["A"], "lon": [10.0], "lat": [0.0]})
    assert snap_cities(cities, nodes, lcc_only=True).iloc[0].node == 0
    assert snap_cities(cities, nodes, lcc_only=False).iloc[0].node == 1


def test_distinct_cities_snapped_to_same_node_keep_separate_od_rows():
    edges = pd.DataFrame(
        [
            ("first", 0, 1, 1.0, 2.0, 1.0, False),
            ("second", 1, 2, 1.0, 3.0, 1.0, False),
        ],
        columns=["road_id", "u", "v", "w0", "w1", "length_km", "synthetic"],
    )
    nodes = pd.DataFrame(
        {
            "node": [0, 1, 2],
            "lon": [0.0, 1.0, 2.0],
            "lat": [0.0] * 3,
            "in_lcc": [True] * 3,
        }
    )
    cities = pd.DataFrame(
        {
            "city_id": ["A", "B", "C"],
            "node": [0, 2, 2],
            "population": [1.0, 1.0, 1.0],
            "country_folder": ["X"] * 3,
        }
    )
    pairs = route_pairs(edges, nodes, cities)
    assert len(pairs) == 3
    assert pairs.iloc[0].t_rerouted_extreme_h == 5.0
    assert pairs.iloc[1].t_rerouted_extreme_h == 5.0
    assert pairs.iloc[2].status == "same_snapped_node"


def test_paved_road_defaults_are_explicit_but_unpaved_missing_speed_fails():
    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import LineString

    roads = gpd.GeoDataFrame(
        {
            "road_id": ["X_road_0", "X_road_1", "X_road_2"],
            "Surface": ["unpaved", "paved", "unpaved"],
            "is_unpaved": [True, False, True],
            "length_km": [1.0, 1.0, 1.0],
            "geometry": [
                LineString([(0, 0), (0.02, 0)]),
                LineString([(0, 0), (0, 0.02)]),
                LineString([(0, 0), (0.02, 0)]),
            ],
        },
        crs=4326,
    )
    speeds = pd.DataFrame(
        {
            "road_id": ["X_road_0", "X_road_2"],
            "V_normal": [10.0, 20.0],
            "V_extreme": [5.0, 10.0],
            "passable_rate_extreme": [0.5, 0.5],
        }
    )
    edges, nodes = graph_partition(roads, speeds, "X", "africa")
    assert len(edges) == 3 and len(nodes) == 3
    paved = edges[edges.road_id == "X_road_1"].iloc[0]
    assert paved.w0 == paved.w1 and paved.p_block == 0
    assert edges.road_id.is_unique
    with pytest.raises(ValueError, match="Missing unpaved"):
        graph_partition(roads, speeds.iloc[:1], "X", "country")


def test_prepare_matches_speed_geometry_eligibility_without_renumbering(
    tmp_path, monkeypatch
):
    import argparse
    import json
    import zipfile
    from hpc.network_batch import prepare

    gpd = pytest.importorskip("geopandas")
    from shapely.geometry import LineString, Polygon

    roads = gpd.GeoDataFrame(
        {
            "Surface": ["unpaved"] * 3,
            "geometry": [
                LineString([(0, 0), (0.02, 0)]),
                Polygon([(0, 0), (0.02, 0), (0.02, 0.02), (0, 0)]),
                LineString([(0.02, 0), (0.04, 0)]),
            ],
        },
        crs=4326,
    )
    monkeypatch.setattr(gpd, "read_file", lambda _: roads.copy())
    registry = tmp_path / "registry.csv"
    pd.DataFrame([{"speed_country": "X", "archive_country": "X"}]).to_csv(
        registry, index=False
    )
    qc_dir = tmp_path / "qc/X"
    qc_dir.mkdir(parents=True)
    (qc_dir / "road_speed_alignment_qc.json").write_text(
        json.dumps({"source_shapefile": "unused.shp"})
    )
    speeds = tmp_path / "speed/X/baseline"
    speeds.mkdir(parents=True)
    pd.DataFrame(
        {
            "road_id": ["X_road_0", "X_road_2"],
            "V_normal": [10.0, 20.0],
            "V_extreme": [5.0, 10.0],
            "passable_rate_extreme": [0.5, 0.5],
        }
    ).to_csv(speeds / "X_road_speed.csv", index=False)
    city_zip = tmp_path / "cities.zip"
    with zipfile.ZipFile(city_zip, "w") as archive:
        archive.writestr(
            "country_layer/X_city_nodes.csv",
            "lon,lat,pop_max,country_folder\n0,0,10,X\n.04,0,20,X\n",
        )
    output = tmp_path / "partitions"
    prepare(
        argparse.Namespace(
            registry=registry,
            index=0,
            source_qc_root=tmp_path / "qc",
            speed_root=tmp_path / "speed",
            scenario="baseline",
            country_nodes_zip=city_zip,
            output_root=output,
            code_commit="geometry-regression-test",
        )
    )
    for layer in ["country", "africa"]:
        part = output / "country=X" / ("layer=" + layer)
        assert pd.read_parquet(part / "physical_roads.parquet").road_id.tolist() == [
            "X_road_0",
            "X_road_2",
        ]
        assert pd.read_csv(part / "invalid_source_geometry.csv").road_id.tolist() == [
            "X_road_1"
        ]
        assert (
            json.loads((part / "partition_manifest.json").read_text())[
                "n_invalid_source_geometry_exclusions"
            ]
            == 1
        )
