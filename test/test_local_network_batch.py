import pytest

gpd = pytest.importorskip("geopandas")
from shapely.geometry import LineString, Polygon
from hpc.local_network_batch import assign_districts


def test_whole_source_line_keeps_source_id_and_nearest_fallback():
    boundaries = gpd.GeoDataFrame(
        {"GID_2": ["A", "B"]},
        geometry=[
            Polygon([(0, 0), (2, 0), (2, 2), (0, 2)]),
            Polygon([(3, 0), (5, 0), (5, 2), (3, 2)]),
        ],
        crs=4326,
    )
    roads = gpd.GeoDataFrame(
        {"road_id": ["X_road_10", "X_road_21"]},
        geometry=[LineString([(0.1, 1), (1.9, 1)]), LineString([(6, 1), (7, 1)])],
        crs=4326,
        index=[10, 21],
    )
    labels, fallback = assign_districts(roads, boundaries, "GID_2")
    assert labels.to_dict() == {10: "A", 21: "B"}
    assert fallback.to_dict() == {10: False, 21: True}
    assert roads.road_id.tolist() == ["X_road_10", "X_road_21"]
    assert roads.geometry.iloc[1].length == 1
