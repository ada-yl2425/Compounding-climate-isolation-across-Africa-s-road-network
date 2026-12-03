import pandas as pd
import pytest

from hpc.physical_interventions import (
    projection,
    select_roads,
    future_comparison,
    score,
    evaluate,
    prepare_evaluation,
    evaluate_cached,
)


def roads():
    return pd.DataFrame(
        dict(
            road_id=["a", "b", "c"],
            u=[0, 0, 1],
            v=[1, 1, 2],
            w0=[1.0, 2.0, 1.0],
            w1=[10.0, 3.0, 2.0],
            length_km=[1.0, 2.0, 1.0],
        )
    )


def test_projection_independent_and_order_invariant():
    r = roads()
    assert set(projection(r, "w0").road_id) == {"a", "c"}
    assert set(projection(r.iloc[::-1], "w1").road_id) == {"b", "c"}


def test_selection_reproducible_and_ties():
    r = roads().assign(candidate=True, NI=1.0, CV=1.0, combined=1.0)
    assert select_roads(r, "NI", 1 / 3) == ["a"]
    assert select_roads(r, "random", 2 / 3, 10) == select_roads(
        r.iloc[::-1], "random", 2 / 3, 10
    )


def test_fixed_ni_future_common_inventory():
    r = roads().assign(candidate=True, NI=[3.0, 2.0, 1.0])
    result, frame = future_comparison(r, r)
    assert result["NI_fixed"] is True
    assert len(frame) == 3
    with pytest.raises(ValueError, match="inventory"):
        future_comparison(r, r.iloc[:2])


def test_restoring_exact_parallel_road_and_recovery():
    pytest.importorskip("igraph")
    r = roads()
    cities = pd.DataFrame(dict(node=[0, 2], population=[2.0, 3.0]))
    scored, base = score(r, cities)
    assert base["A_normal"] == pytest.approx(3.0)
    assert base["A_extreme"] == pytest.approx(1.2)
    # Baseline NI belongs to a, not the faster extreme parallel road b.
    assert scored.set_index("road_id").loc["b", "NI"] == 0
    assert scored.set_index("road_id").loc["a", "NI"] == pytest.approx(1.5)
    rec, selected = evaluate(scored, cities, base, "NI", 1 / 3)
    assert selected == ["a"]
    assert rec["A_restored"] == pytest.approx(2.0)
    assert rec["recovery"] == pytest.approx((2 - 1.2) / (3 - 1.2))
    all_rec, _ = evaluate(scored, cities, base, "NI", 1.0)
    assert all_rec["recovery"] == pytest.approx(1.0)


def test_zero_length_synthetic_connector_excluded_from_candidate_and_cv():
    pytest.importorskip("igraph")
    r = roads().assign(synthetic=False)
    connector = pd.DataFrame(
        dict(
            road_id=["synthetic_border"],
            u=[2],
            v=[3],
            w0=[0.0],
            w1=[0.0],
            length_km=[0.0],
            synthetic=[True],
        )
    )
    cities = pd.DataFrame(dict(node=[0, 3], population=[2.0, 3.0]))
    scored, base = score(pd.concat([r, connector], ignore_index=True), cities)
    row = scored.set_index("road_id").loc["synthetic_border"]
    assert row.CV == 0
    assert not row.candidate
    assert base["A_normal"] == pytest.approx(3.0)
    record, selected = evaluate(scored, cities, base, "NI", 1.0)
    assert "synthetic_border" not in selected
    assert record["recovery"] == pytest.approx(1.0)


def test_city_populations_preserved_when_multiple_cities_share_a_node():
    pytest.importorskip("igraph")
    cities = pd.DataFrame(dict(node=[0, 2, 2], population=[2.0, 3.0, 5.0]))
    scored, base = score(roads(), cities)
    assert base["A_normal"] == pytest.approx(8.0)
    assert base["A_extreme"] == pytest.approx(3.2)
    assert base["n_valid_od"] == 2
    cached = prepare_evaluation(scored, cities)
    actual, _ = evaluate_cached(cached, cities, base, "NI", 1.0, 0)
    assert actual["recovery"] == pytest.approx(1.0)


def test_cached_pair_updates_exact_and_rollback_between_trials():
    pytest.importorskip("igraph")
    cities = pd.DataFrame(dict(node=[0, 2], population=[2.0, 3.0]))
    scored, base = score(roads(), cities)
    cached = prepare_evaluation(scored, cities)
    for strategy, fraction, seed in [
        ("NI", 1 / 3, 0),
        ("random", 2 / 3, 9),
        ("CV", 1.0, 0),
        ("random", 0.0, 1),
    ]:
        expected, expected_ids = evaluate(
            scored, cities, base, strategy, fraction, seed
        )
        actual, actual_ids = evaluate_cached(
            cached, cities, base, strategy, fraction, seed
        )
        assert actual_ids == expected_ids
        assert actual["A_restored"] == pytest.approx(expected["A_restored"])
        assert actual["recovery"] == pytest.approx(expected["recovery"])
