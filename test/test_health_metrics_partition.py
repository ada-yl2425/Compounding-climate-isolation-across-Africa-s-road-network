import numpy as np
from math import isclose

from hpc.run_health_metrics_partition import weighted_gini, weighted_quantile, summary


def test_fractional_population_quantile_and_gini_without_replication():
    assert weighted_quantile([1.0, 3.0], [0.25, 0.75], 0.5) == 3.0
    assert isclose(weighted_gini([1.0, 3.0], [1.0, 1.0]), 0.25)
    assert weighted_gini([0.0, 0.0], [0.2, 0.8]) == 0.0


def test_coverage_denominators_and_unreachable_population():
    result = summary(
        np.array([0.5, 2.0, np.inf]),
        np.array([1.0, 4.0, np.inf]),
        np.array([2.0, 3.0, 5.0]),
        20.0,
    )
    assert result["coverage_normal_1h_included"] == 0.2
    assert result["coverage_normal_1h_lower_bound_total"] == 0.1
    assert result["coverage_normal_1h_upper_bound_total"] == 0.6
    assert result["unreachable_population_normal"] == 5.0
    assert result["paired_reachable_population"] == 5.0
    assert result["tgr_delta_distribution_population_weighted"] == 1.0


def test_partition_preserves_parallel_min_and_population(tmp_path):
    from argparse import Namespace
    import pandas as pd
    from hpc.run_health_metrics_partition import run

    network = tmp_path / "network"
    network.mkdir()
    pd.DataFrame(
        {
            "node": [0, 1, 2],
            "lon": [0.0, 0.01, 5.0],
            "lat": [0.0, 0.0, 0.0],
            "in_lcc": [True, True, False],
        }
    ).to_parquet(network / "nodes.parquet")
    pd.DataFrame(
        {
            "road_id": ["a", "b"],
            "u": [0, 0],
            "v": [1, 1],
            "w0": [1.0, 2.0],
            "w1": [3.0, 2.0],
        }
    ).to_parquet(network / "physical_roads.parquet")
    pop = tmp_path / "pop.parquet"
    pd.DataFrame(
        {
            "pixel_id": [0, 1, 2],
            "lon": [0.0, 0.01, 5.0],
            "lat": [0.0, 0.0, 0.0],
            "population": [2.0, 3.0, 5.0],
            "inside_country": [True, True, True],
        }
    ).to_parquet(pop)
    facilities = tmp_path / "facilities.csv"
    pd.DataFrame({"country": ["Tiny"], "lon": [0.0], "lat": [0.0]}).to_csv(
        facilities, index=False
    )
    output = tmp_path / "output"
    run(
        Namespace(
            network=network,
            population=pop,
            facilities=facilities,
            output=output,
            country="Tiny",
        )
    )
    nodes = pd.read_parquet(output / "node_accessibility.parquet")
    assert nodes.loc[nodes.node == 1, "t_normal_50km_h"].iloc[0] == 1.0
    assert nodes.loc[nodes.node == 1, "t_extreme_50km_h"].iloc[0] == 2.0
    assert nodes.loc[nodes.node == 1, "t_fixed_baseline_route_50km_h"].iloc[0] == 3.0
    assert nodes.loc[nodes.node == 1, "baseline_next_road_id_50km"].iloc[0] == "a"
    reports = pd.read_csv(output / "health_summary.csv")
    assert (reports.included_population == 5.0).all()
    assignment = pd.read_parquet(output / "population_assignment.parquet")
    assert assignment.loc[
        assignment.pixel_id == 2, "nearest_full_graph_outside_lcc"
    ].iloc[0]


def test_finalizer_never_silently_drops_missing_countries(tmp_path):
    import csv
    from hpc.finalize_health_metrics import finalize

    registry = tmp_path / "registry.csv"
    with registry.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=["country_folder"])
        writer.writeheader()
        writer.writerows({"country_folder": f"Country{i}"} for i in range(49))
    result = finalize(registry, tmp_path / "missing")
    assert result["status"] == "FAIL"
    assert result["completed_countries"] == 0
    assert len(result["failures"]) == 49


if __name__ == "__main__":
    import tempfile
    from pathlib import Path

    test_fractional_population_quantile_and_gini_without_replication()
    test_coverage_denominators_and_unreachable_population()
    with tempfile.TemporaryDirectory() as folder:
        test_partition_preserves_parallel_min_and_population(Path(folder))
        test_finalizer_never_silently_drops_missing_countries(Path(folder))
    print("HEALTH_PARTITION_TEST_PASS cases=4")
