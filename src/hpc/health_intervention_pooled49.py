"""Reconstruct all-node intervention distributions; never average country Ginis."""

from recalc.validation import require
import numpy as np
import pandas as pd
from hpc.remaining49_pipeline import registry, sha, write
from hpc.run_health_metrics_partition import summary


def pooled_metrics(t0, tstress, times, w, total, before=None):
    before = summary(t0, tstress, w, total) if before is None else before
    metrics = summary(t0, times, w, total)
    valid = (w > 0) & np.isfinite(times) & np.isfinite(tstress)
    metrics["population_weighted_time_gain_h"] = (
        np.average(tstress[valid] - times[valid], weights=w[valid])
        if valid.any()
        else np.nan
    )
    a, b = before["gini_extreme_reachable"], metrics["gini_extreme_reachable"]
    metrics["gini_reduction_vs_stress"] = (
        a - b if a is not None and b is not None else np.nan
    )
    for h in [0.5, 1.0, 2.0, 4.0]:
        gain = (
            metrics[f"covered_population_extreme_{h:g}h"]
            - before[f"covered_population_extreme_{h:g}h"]
        )
        metrics[f"coverage_gain_{h:g}h_people"] = gain
        metrics[f"coverage_gain_{h:g}h_percentage_points"] = (
            100 * gain / w.sum() if w.sum() else np.nan
        )
    return metrics


def compute(root, out, start=0, end=None):
    planned = pd.read_csv(root / "results/selection_catalog/trials.csv")
    expected = (
        __import__("json").loads((root / "config/study_contract.json").read_text())[
            "expected_intervention_trials"
        ]
        if (root / "config/study_contract.json").exists()
        else 406
    )
    require(
        (len(planned) == expected),
        ("Validation failed in health_intervention_pooled49.py:19"),
    )
    end = expected if end is None else min(end, expected)
    require(
        (0 <= start < end <= expected),
        ("Validation failed in health_intervention_pooled49.py:21"),
    )
    pieces = {i: [] for i in range(start, end)}
    normal = []
    stress = []
    population = []
    offset = 0
    total = 0.0
    sources = {}
    for r in registry(root):
        c = r["speed_country"]
        source = root / "inputs/health" / ("country=" + c)
        n = pd.read_parquet(
            source / "node_accessibility.parquet",
            columns=["node", "t_normal_50km_h", "t_extreme_50km_h", "population_50km"],
        )
        normal.append(n.t_normal_50km_h.to_numpy())
        stress.append(n.t_extreme_50km_h.to_numpy())
        population.append(n.population_50km.to_numpy())
        total += float(
            pd.read_csv(source / "health_summary.csv").iloc[0].total_country_population
        )
        path = (
            root / "results/health_intervention" / c / "node_time_gain_by_trial.parquet"
        )
        g = pd.read_parquet(
            path, filters=[("trial_index", ">=", start), ("trial_index", "<", end)]
        )
        if len(g):
            positions = pd.Series(
                np.arange(len(n), dtype=np.int64), index=n.node.to_numpy()
            )
            g["global_index"] = g.node.map(positions) + offset
            require(
                (g.global_index.notna().all()),
                ("Validation failed in health_intervention_pooled49.py:30"),
            )
            require(
                (not g.duplicated(["trial_index", "node"]).any()),
                ("Validation failed in health_intervention_pooled49.py:31"),
            )
            for index, t in g.groupby("trial_index", sort=False):
                pieces[int(index)].append(
                    (t.global_index.to_numpy(dtype=np.int64), t.gain_h.to_numpy())
                )
        offset += len(n)
        sources[c] = __import__("json").loads(
            (path.parent / "manifest.json").read_text()
        )["node_time_gain_sha256"]
    t0 = np.concatenate(normal)
    tstress = np.concatenate(stress)
    w = np.concatenate(population)
    before = summary(t0, tstress, w, total)
    rows = []
    for i in range(start, end):
        t = planned.iloc[i]
        times = tstress.copy()
        for indices, gain in pieces[i]:
            times[indices] -= gain
        require(
            (
                np.all(
                    times[np.isfinite(tstress)] <= tstress[np.isfinite(tstress)] + 1e-8
                )
            ),
            ("Validation failed in health_intervention_pooled49.py:39"),
        )
        metrics = pooled_metrics(t0, tstress, times, w, total, before)
        rows.append(
            {
                "strategy": t.strategy,
                "fraction": t.fraction,
                "seed": t.seed,
                "scope": "pooled_49_country_main_50km_nodes",
                "country_count": 49,
                "positive_population_nodes": int((w > 0).sum()),
                "zero_or_nonpositive_tgr_denominator": not metrics[
                    "delta_p50_h_population_weighted"
                ]
                > 0,
                **metrics,
            }
        )
        if (i - start) % 10 == 0:
            print("POOLED_HEALTH", i + 1, expected, flush=True)
    table = pd.DataFrame(rows)
    table.to_csv(out / "health_intervention_pooled_node_trials_49.csv", index=False)
    records = []
    for f, t in table.loc[table.strategy == "random"].groupby("fraction"):
        for metric in [
            "population_weighted_time_gain_h",
            "gini_reduction_vs_stress",
            "gini_extreme_reachable",
            "tgr_delta_distribution_population_weighted",
            "coverage_gain_0.5h_people",
            "coverage_gain_1h_people",
            "coverage_gain_2h_people",
            "coverage_gain_4h_people",
        ]:
            v = t[metric].dropna()
            records.append(
                {
                    "fraction": f,
                    "metric": metric,
                    "n_repetitions": len(t),
                    "n_defined": len(v),
                    "mean": v.mean(),
                    "median": v.median(),
                    "sd": v.std(),
                    "empirical_p025": v.quantile(0.025),
                    "empirical_p975": v.quantile(0.975),
                    "interval": "empirical random replicate distribution, not confidence interval of mean",
                }
            )
    pd.DataFrame(records).to_csv(
        out / "health_intervention_pooled_random_distribution_49.csv", index=False
    )
    write(
        out / "health_intervention_pooled_manifest49.json",
        {
            "status": "PASS",
            "country_count": 49,
            "trials": len(rows),
            "total_planned_trials": expected,
            "trial_start": start,
            "trial_end": end,
            "source_sha256": sha(__file__),
            "node_gain_parquet_sha256": sources,
            "target": "weighted Gini, weighted delta quantiles and coverage computed on reconstructed individual nodes across all 49 countries; country averages remain separate",
            "pressure_baseline_metrics": before,
            "reconstruction": "immutable baseline pressure times minus saved signed float64 node gains; no gain row means identical time; same population/facility samples",
            "undefined_tgr": "nonpositive Q50 retained undefined; no epsilon denominator and no clamping signed time increments",
        },
    )


def collect_parts(root, out):
    """Merge disjoint exact node-distribution computations, not averaged Ginis."""
    import json

    expected = json.loads((root / "config/study_contract.json").read_text())[
        "expected_intervention_trials"
    ]
    parts = sorted((root / "results/pooled_health_parts").glob("part_*"))
    manifests = [
        json.loads((p / "health_intervention_pooled_manifest49.json").read_text())
        for p in parts
    ]
    require(
        (
            all(
                m["status"] == "PASS" and m["total_planned_trials"] == expected
                for m in manifests
            )
        ),
        ("Validation failed in health_intervention_pooled49.py:57"),
    )
    ranges = sorted((m["trial_start"], m["trial_end"]) for m in manifests)
    require(
        (
            ranges[0][0] == 0
            and ranges[-1][1] == expected
            and all(a[1] == b[0] for a, b in zip(ranges, ranges[1:]))
        ),
        ("Validation failed in health_intervention_pooled49.py:59"),
    )
    table = pd.concat(
        [
            pd.read_csv(p / "health_intervention_pooled_node_trials_49.csv")
            for p in parts
        ],
        ignore_index=True,
    )
    require(
        (
            len(table) == expected
            and not table.duplicated(["strategy", "fraction", "seed"]).any()
        ),
        ("Validation failed in health_intervention_pooled49.py:61"),
    )
    table.to_csv(out / "health_intervention_pooled_node_trials_49.csv", index=False)
    records = []
    for f, t in table.loc[table.strategy == "random"].groupby("fraction"):
        for metric in [
            "population_weighted_time_gain_h",
            "gini_reduction_vs_stress",
            "gini_extreme_reachable",
            "tgr_delta_distribution_population_weighted",
            "coverage_gain_0.5h_people",
            "coverage_gain_1h_people",
            "coverage_gain_2h_people",
            "coverage_gain_4h_people",
        ]:
            v = t[metric].dropna()
            records.append(
                {
                    "fraction": f,
                    "metric": metric,
                    "n_repetitions": len(t),
                    "n_defined": len(v),
                    "mean": v.mean(),
                    "median": v.median(),
                    "sd": v.std(),
                    "empirical_p025": v.quantile(0.025),
                    "empirical_p975": v.quantile(0.975),
                    "interval": "empirical replicate distribution, not confidence interval of mean",
                }
            )
    pd.DataFrame(records).to_csv(
        out / "health_intervention_pooled_random_distribution_49.csv", index=False
    )
    write(
        out / "health_intervention_pooled_manifest49.json",
        {
            **manifests[0],
            "trials": expected,
            "trial_start": 0,
            "trial_end": expected,
            "part_manifests": [
                sha(p / "health_intervention_pooled_manifest49.json") for p in parts
            ],
            "source_sha256": sha(__file__),
        },
    )
