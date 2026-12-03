import pandas as pd
import pytest

pytest.importorskip("igraph")
from hpc.physical_percolation import physical_bridges, run_percolation


def roads():
    return pd.DataFrame(
        dict(
            road_id=["a", "b", "c"],
            u=[0, 0, 1],
            v=[1, 1, 2],
            w0=[1.0, 1.0, 1.0],
            w1=[10.0, 5.0, 2.0],
            length_km=[1.0, 1.0, 1.0],
            p_block=[0.9, 0.8, 0.1],
            synthetic=False,
        )
    )


def test_parallel_physical_bridges():
    assert set(physical_bridges(roads()).road_id) == {"c"}


def test_removing_one_parallel_road_preserves_connectivity_and_efficiency():
    curve, meta, order, samples = run_percolation(roads(), steps=3, sample_size=3)
    assert list(order.road_id) == ["a", "b", "c"]
    assert curve.S.iloc[0] == curve.S.iloc[1] == 1
    assert curve.E.iloc[0] == pytest.approx(curve.E.iloc[1])
    assert curve.S.iloc[2] == pytest.approx(2 / 3)
    assert curve.E.iloc[-1] == 0
    assert curve.S.iloc[-1] == pytest.approx(1 / 3)
    assert meta["normalized_amplification_gap"] is None
    assert len(samples) == 3


def test_synthetic_never_in_removal_pool():
    r = roads()
    r.loc[r.road_id == "c", "synthetic"] = True
    curve, meta, order, _ = run_percolation(r, steps=2, sample_size=3)
    assert "c" not in set(order.road_id)
    assert meta["n_physical_removal_pool"] == 2
    assert curve.n_remaining_route_pairs.iloc[-1] == 1
    assert curve.E.iloc[-1] > 0


def test_input_order_invariant():
    first, _, _, _ = run_percolation(roads(), steps=3, sample_size=3)
    second, _, _, _ = run_percolation(roads().iloc[::-1], steps=3, sample_size=3)
    pd.testing.assert_frame_equal(first, second)
