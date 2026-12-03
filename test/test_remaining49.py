import numpy as np
import pandas as pd
from scipy.sparse.csgraph import dijkstra
from hpc.health_intervention49 import adjacency
from hpc.physical_interventions import future_comparison


def test_health_restoration_keeps_untreated_parallel_road():
    roads = pd.DataFrame(
        {
            "road_id": ["slow", "fast", "next"],
            "u": [10, 10, 20],
            "v": [20, 20, 30],
            "w0": [2.0, 1.0, 1.0],
            "w1": [5.0, 3.0, 4.0],
        }
    )
    ids = {10: 0, 20: 1, 30: 2}
    a = dijkstra(adjacency(roads, ids), directed=False, indices=[0], min_only=True)
    b = dijkstra(
        adjacency(roads, ids, {"slow"}), directed=False, indices=[0], min_only=True
    )
    np.testing.assert_allclose(a, [0, 3, 7])
    np.testing.assert_allclose(b, [0, 2, 6])
    # Paving a slower normal road cannot replace a faster untreated stress road.
    roads.loc[0, "w0"] = 4
    np.testing.assert_allclose(
        dijkstra(
            adjacency(roads, ids, {"slow"}), directed=False, indices=[0], min_only=True
        ),
        a,
    )


def test_future_reports_jaccard_separately_from_overlap():
    base = pd.DataFrame(
        {
            "road_id": list("abcd"),
            "NI": [4.0, 3.0, 2.0, 1.0],
            "candidate": [True] * 4,
            "w0": [1.0] * 4,
            "w1": [1.1, 1.1, 1.1, 10.0],
            "CV": [0.1, 0.1, 0.1, 9.0],
        }
    )
    future = pd.DataFrame(
        {"road_id": list("abcd"), "w0": [1.0] * 4, "w1": [2.0, 2.0, 1.0, 1.0]}
    )
    out, _ = future_comparison(base, future, 0.5)
    assert out["baseline_vs_future_top_k_overlap_fraction"] == 0.5
    assert out["jaccard_baseline_vs_future_combined"] == 1 / 3
    assert out["jaccard_NI_vs_future_combined"] == 1


def test_exact_geometry_audit_recognizes_reversed_lines():
    from shapely.geometry import LineString
    from hpc.selection_geometry49 import geometry_keys

    keys = geometry_keys(
        [
            LineString([(0, 0), (1, 1)]),
            LineString([(1, 1), (0, 0)]),
            LineString([(0, 0), (2, 2)]),
        ]
    )
    assert keys[0] == keys[1] and keys[0] != keys[2]


def test_pooled_population_gini_uses_nodes_and_population_weights():
    from hpc.health_intervention_pooled49 import pooled_metrics

    x = np.array([1.0, 2.0, 100.0, 101.0])
    w = np.array([1.0, 3.0, 2.0, 4.0])
    got = pooled_metrics(x / 2, x, x, w, w.sum())
    expected = np.sum(np.abs(x[:, None] - x[None, :]) * w[:, None] * w[None, :]) / (
        2 * w.sum() * np.sum(w * x)
    )
    np.testing.assert_allclose(got["gini_extreme_reachable"], expected)


def test_health_sparse_gains_reconstruct_rerouting_and_keep_zero_tgr(tmp_path):
    from hpc.health_intervention49 import run

    r = tmp_path
    for p in [
        "inputs/health/country=Test",
        "inputs/network/country=Test",
        "results/selection_catalog",
    ]:
        (r / p).mkdir(parents=True)
    pd.DataFrame(
        {
            "node": [0, 1, 2],
            "population_50km": [1.0, 1.0, 1.0],
            "t_normal_50km_h": [0.0, 1.0, 2.0],
            "t_extreme_50km_h": [0.0, 2.0, 4.0],
            "t_fixed_baseline_route_50km_h": [0.0, 2.0, 4.0],
        }
    ).to_parquet(r / "inputs/health/country=Test/node_accessibility.parquet")
    pd.DataFrame({"lcc_node": [0], "snap_km": [0.0]}).to_parquet(
        r / "inputs/health/country=Test/facility_assignment.parquet"
    )
    pd.DataFrame({"total_country_population": [3.0]}).to_csv(
        r / "inputs/health/country=Test/health_summary.csv", index=False
    )
    pd.DataFrame(
        {
            "road_id": ["a", "b"],
            "u": [0, 1],
            "v": [1, 2],
            "w0": [1.0, 1.0],
            "w1": [2.0, 2.0],
        }
    ).to_parquet(r / "inputs/network/country=Test/physical_roads.parquet")
    pd.DataFrame(
        {
            "road_id": ["a"],
            "strategy": ["NI"],
            "fraction": [0.001],
            "seed": [0],
            "length_km": [1.0],
        }
    ).to_parquet(r / "results/selection_catalog/Test.parquet")
    pd.DataFrame(
        {
            "strategy": ["NI", "random"],
            "fraction": [0.001, 0.001],
            "seed": [0, 1],
            "n_roads": [1, 0],
        }
    ).to_csv(r / "results/selection_catalog/trials.csv", index=False)
    run(r, "Test")
    g = pd.read_parquet(
        r / "results/health_intervention/Test/node_time_gain_by_trial.parquet"
    )
    assert set(g.trial_index) == {0} and set(g.node) == {1, 2}
    np.testing.assert_allclose(g.gain_h, [1.0, 1.0])
    t = pd.read_csv(
        r / "results/health_intervention/Test/health_intervention_metrics.csv"
    )
    assert pd.isna(
        t.loc[t.strategy == "NI", "tgr_delta_distribution_population_weighted"].iloc[0]
    )


def test_disjoint_pooled_trial_parts_equal_joint_node_reconstruction(tmp_path):
    """Partition trials, never populations: exact pooled metrics must be unchanged."""
    import json
    import pandas as pd
    import numpy as np
    from hpc.health_intervention_pooled49 import compute, collect_parts
    from hpc.remaining49_pipeline import sha

    root = tmp_path
    (root / "config").mkdir()
    (root / "results/selection_catalog").mkdir(parents=True)
    pd.DataFrame({"speed_country": ["A", "B"]}).to_csv(
        root / "config/registry.csv", index=False
    )
    (root / "config/study_contract.json").write_text(
        json.dumps({"expected_intervention_trials": 2})
    )
    pd.DataFrame(
        {"strategy": ["combined", "random"], "fraction": [0.001, 0.001], "seed": [0, 0]}
    ).to_csv(root / "results/selection_catalog/trials.csv", index=False)
    for c, k in [("A", 0), ("B", 1)]:
        d = root / "inputs/health" / ("country=" + c)
        d.mkdir(parents=True)
        pd.DataFrame(
            {
                "node": [0, 1, 2],
                "t_normal_50km_h": [0.25, 1.0, 2.0],
                "t_extreme_50km_h": [0.5, 2.0, 3.0],
                "population_50km": [1.0 + k, 2.0, 4.0],
            }
        ).to_parquet(d / "node_accessibility.parquet", index=False)
        pd.DataFrame({"total_country_population": [10.0]}).to_csv(
            d / "health_summary.csv", index=False
        )
        out = root / "results/health_intervention" / c
        out.mkdir(parents=True)
        p = out / "node_time_gain_by_trial.parquet"
        pd.DataFrame(
            {
                "trial_index": np.array([0, 1], dtype=np.int16),
                "node": np.array([1, 2], dtype=np.int64),
                "gain_h": [0.3 + k * 0.1, 0.5],
            }
        ).to_parquet(p, index=False)
        (out / "manifest.json").write_text(
            json.dumps({"node_time_gain_sha256": sha(p)})
        )
    joint = root / "joint"
    joint.mkdir()
    compute(root, joint)
    for i in range(2):
        d = root / "results/pooled_health_parts" / ("part_" + str(i))
        d.mkdir(parents=True)
        compute(root, d, i, i + 1)
    merged = root / "merged"
    merged.mkdir()
    collect_parts(root, merged)
    a = (
        pd.read_csv(joint / "health_intervention_pooled_node_trials_49.csv")
        .sort_values("strategy")
        .reset_index(drop=True)
    )
    b = (
        pd.read_csv(merged / "health_intervention_pooled_node_trials_49.csv")
        .sort_values("strategy")
        .reset_index(drop=True)
    )
    pd.testing.assert_frame_equal(a, b)
