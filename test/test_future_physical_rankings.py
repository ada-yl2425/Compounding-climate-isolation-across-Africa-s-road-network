import pandas as pd
import pytest
from hpc.future_physical_rankings import future_weights


def test_future_exact_id_join_and_neutral_paved_synthetic(tmp_path):
    pytest.importorskip("pyarrow")
    baseline = pd.DataFrame(
        dict(
            road_id=["a", "b", "c"],
            country=["Test", "Test", "border"],
            speed_source=[
                "terrain_climate_speed",
                "legacy_paved_climate_neutral_median",
                "synthetic",
            ],
            synthetic=[False, False, True],
            length_km=[10.0, 10.0, 0.0],
            w0=[1.0, 1.0, 0.0],
            w1=[2.0, 1.0, 0.0],
        )
    )
    path = tmp_path / "Archive" / "future"
    path.mkdir(parents=True)
    pd.DataFrame(dict(road_id=["a"], V_normal=[20.0], V_extreme=[5.0])).to_parquet(
        path / "speed.parquet"
    )
    registry = pd.DataFrame(dict(speed_country=["Test"], archive_country=["Archive"]))
    result, sources = future_weights(baseline, tmp_path, registry, "future")
    indexed = result.set_index("road_id")
    assert indexed.loc["a", "w0"] == 0.5
    assert indexed.loc["a", "w1"] == 2.0
    assert indexed.loc["b", "w0"] == 1.0
    assert indexed.loc["c", "w0"] == 0.0
    assert sources[0]["n_matched_baseline_roads"] == 1
    with pytest.raises(ValueError, match="cover every"):
        future_weights(baseline, tmp_path, registry.iloc[:0], "future")
