import numpy as np
import pytest
from hpc.run_speed_country import speed_vectors
from preprocessing.compute_road_speed import hdm4_unpaved_iri, iri_to_speed


@pytest.mark.parametrize("calendar", ["proleptic_gregorian", "365_day"])
def test_climate_h5_read_and_actual_120_month_calculation(tmp_path, calendar):
    import pandas as pd
    import xarray as xr
    from hpc.run_speed_country import calculate

    times = (
        pd.date_range("2011-01-01", periods=120, freq="MS")
        if calendar == "proleptic_gregorian"
        else xr.cftime_range("2011-01-01", periods=120, freq="MS", calendar=calendar)
    )
    coords = {
        "time": times,
        "rlat": [0.0, 1.0],
        "rlon": [0.0, 1.0],
        "lat": (("rlat", "rlon"), [[0.0, 0.0], [1.0, 1.0]]),
        "lon": (("rlat", "rlon"), [[0.0, 1.0], [0.0, 1.0]]),
    }
    rain = xr.Dataset(
        {"pr": (("time", "rlat", "rlon"), np.full((120, 2, 2), 1e-6))}, coords=coords
    )
    rain.pr.attrs["units"] = "kg m-2 s-1"
    soil = xr.Dataset(
        {
            "mrso": (
                ("time", "rlat", "rlon"),
                np.broadcast_to(np.arange(120)[:, None, None] + 1.0, (120, 2, 2)),
            )
        },
        coords=coords,
    )
    pr, mrso = tmp_path / "pr.nc", tmp_path / "mrso.nc"
    rain.to_netcdf(pr, engine="h5netcdf")
    soil.to_netcdf(mrso, engine="h5netcdf")
    terrain = pd.DataFrame(
        {
            "road_id": ["Demo_road_1"],
            "center_lon": [0.2],
            "center_lat": [0.2],
            "curvature_deg_km": [40.0],
            "slope_deg": [3.0],
        }
    )
    result = calculate(terrain, pr, mrso, 2011, 2020)
    assert result.road_id.tolist() == ["Demo_road_1"]
    assert 0 < result.V_extreme.iloc[0] < result.V_normal.iloc[0]


def test_vector_speed_matches_submitted_scalar_formula_with_terrain():
    rain = np.array([0.0, 0.1, 0.3])
    curve = np.array([0.0, 70.0, 240.0])
    slope = np.array([0.0, 5.0, 12.0])
    iri, velocity = speed_vectors(rain, curve, slope)
    expected = np.array(
        [
            hdm4_unpaved_iri(r, c, np.tan(np.radians(s)) * 100)
            for r, c, s in zip(rain, curve, slope)
        ]
    )
    np.testing.assert_allclose(iri, expected, rtol=0, atol=1e-12)
    np.testing.assert_allclose(velocity, [iri_to_speed(i) for i in expected])
