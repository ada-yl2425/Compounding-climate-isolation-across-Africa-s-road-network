"""Evaluate global road selections on fixed national healthcare populations."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse
import numpy as np
import pandas as pd
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import dijkstra
from hpc.remaining49_pipeline import registry, write, sha
from hpc.run_health_metrics_partition import summary


def build_catalog(root):
    import hashlib

    scores = pd.read_parquet(
        root / "results/scores/physical_road_scores.parquet",
        columns=[
            "road_id",
            "country",
            "length_km",
            "candidate",
            "NI",
            "CV",
            "combined",
        ],
    )
    pool = scores.loc[scores.candidate].sort_values("road_id", kind="stable")
    ranked = {
        s: pool.sort_values(
            [col, "road_id"], ascending=[False, True], kind="stable"
        ).road_id.tolist()
        for s, col in [("combined", "combined"), ("NI", "NI"), ("CV", "CV")]
    }
    lookup = pool.set_index("road_id")
    frames = []
    trials = []
    for line in (root / "config/intervention_tasks.txt").read_text().splitlines():
        strategy, fraction, first, count = line.split()
        fraction = float(fraction)
        for seed in range(int(first), int(first) + int(count)):
            n = int(round(fraction * len(pool)))
            ids = (
                pool.iloc[
                    np.random.default_rng(seed).choice(len(pool), n, replace=False)
                ].road_id.tolist()
                if strategy == "random"
                else ranked[strategy][:n]
            )
            rec = {
                "strategy": strategy,
                "fraction": fraction,
                "seed": seed,
                "n_roads": n,
                "selection_sha256": hashlib.sha256(
                    "\n".join(sorted(ids)).encode()
                ).hexdigest(),
            }
            table = lookup.loc[ids].reset_index()
            table["strategy"] = strategy
            table["fraction"] = fraction
            table["seed"] = seed
            frames.append(table)
            trials.append(rec)
    require((len(trials) == 406), (len(trials)))
    catalog = pd.concat(frames, ignore_index=True)
    out = root / "results/selection_catalog"
    require_path(out).mkdir(exist_ok=True)
    for r in registry(root):
        c = r["speed_country"]
        catalog.loc[catalog.country == c].to_parquet(
            out / (c + ".parquet"), index=False, compression="zstd"
        )
    pd.DataFrame(trials).to_csv(out / "trials.csv", index=False)
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "trial_count": 406,
            "random_repetitions_per_fraction": 200,
            "selected_rows": len(catalog),
            "scores_sha256": sha(root / "results/scores/physical_road_scores.parquet"),
            "selection_only": "planned exact choices from fixed scores and seeds; network recovery is computed separately and selection hashes must match at finalization",
        },
    )


def adjacency(roads, ids, restored=()):
    e = roads.loc[roads.u.isin(ids) & roads.v.isin(ids)].copy()
    e["w"] = np.where(e.road_id.isin(restored), e.w0, e.w1)
    e["a"] = e.u.map(ids)
    e["b"] = e.v.map(ids)
    e = (
        pd.concat(
            [
                e[["a", "b", "w"]],
                e[["a", "b", "w"]].rename(columns={"a": "b", "b": "a"}),
            ]
        )
        .groupby(["a", "b"], as_index=False)
        .w.min()
    )
    return coo_matrix((e.w, (e.a, e.b)), shape=(len(ids), len(ids))).tocsr()


def run(root, c):
    import pyarrow as pa
    import pyarrow.parquet as pq

    source = root / "inputs/health" / ("country=" + c)
    node = pd.read_parquet(source / "node_accessibility.parquet")
    fac = pd.read_parquet(source / "facility_assignment.parquet")
    roads = pd.read_parquet(
        root / "inputs/network" / ("country=" + c) / "physical_roads.parquet"
    )
    catalog = pd.read_parquet(root / "results/selection_catalog" / (c + ".parquet"))
    trials = pd.read_csv(root / "results/selection_catalog/trials.csv")
    selection_groups = {
        (s, round(float(f), 12), int(seed)): idx
        for (s, f, seed), idx in catalog.groupby(
            ["strategy", "fraction", "seed"], sort=False
        ).indices.items()
    }
    total = float(
        pd.read_csv(source / "health_summary.csv").iloc[0].total_country_population
    )
    ids = {int(v): i for i, v in enumerate(node.node)}
    sources = np.array(
        [ids[int(v)] for v in np.unique(fac.loc[fac.snap_km <= 50, "lcc_node"])],
        dtype=int,
    )
    t0 = node.t_normal_50km_h.to_numpy()
    stress = node.t_extreme_50km_h.to_numpy()
    w = node.population_50km.to_numpy()
    basegraph = adjacency(roads, ids)
    base = (
        dijkstra(basegraph, directed=False, indices=sources, min_only=True)
        if len(sources)
        else np.full(len(node), np.inf)
    )
    np.testing.assert_allclose(base, stress, rtol=1e-9, atol=1e-9)
    # Fix the original baseline-time groups and buffering eligibility before intervention.
    fix = node.t_fixed_baseline_route_50km_h.to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        direct = fix - t0
        legacy = np.maximum(stress - t0, 0)
        buf = np.where(
            (direct > 0) & np.isfinite(legacy),
            np.clip(1 - legacy / direct, 0, 1),
            np.where(direct == 0, np.where(legacy == 0, 1.0, 0.0), np.nan),
        )
    good = np.flatnonzero((w > 0) & np.isfinite(t0) & (t0 < 1e6) & np.isfinite(buf))
    order = good[np.argsort(t0[good], kind="quicksort")]
    cdf = np.cumsum(w[order]) / w[order].sum() if len(order) else np.array([])
    groups = (
        {
            "baseline_P40_to_P60": order[(cdf >= 0.4) & (cdf <= 0.6)],
            "baseline_above_P80": order[cdf > 0.8],
        }
        if len(order) >= 20
        else {
            "baseline_P40_to_P60": np.array([], dtype=int),
            "baseline_above_P80": np.array([], dtype=int),
        }
    )
    before = summary(t0, stress, w, total)
    rows = []
    maps = []
    cache = {}
    out = root / "results/health_intervention" / c
    require_path(out).mkdir(parents=True, exist_ok=True)
    gain_writer = pq.ParquetWriter(
        out / "node_time_gain_by_trial.parquet",
        pa.schema(
            [
                ("trial_index", pa.int16()),
                ("node", pa.int64()),
                ("gain_h", pa.float64()),
            ]
        ),
        compression="zstd",
    )
    roadids = set(roads.road_id)
    lccroads = roads.loc[roads.u.isin(ids) & roads.v.isin(ids)]
    lccids = set(lccroads.road_id)
    for n, trial in enumerate(trials.itertuples(index=False)):
        sel = catalog.iloc[
            selection_groups.get(
                (trial.strategy, round(float(trial.fraction), 12), int(trial.seed)),
                np.array([], dtype=int),
            )
        ]
        selected = set(sel.road_id)
        matched = selected & roadids
        effective = matched & lccids
        maps.append(
            {
                "country": c,
                "strategy": trial.strategy,
                "fraction": trial.fraction,
                "seed": trial.seed,
                "global_selected_roads": trial.n_roads,
                "selected_in_country": len(selected),
                "matched_national_inventory": len(matched),
                "matched_main_lcc": len(effective),
                "selected_km_country": float(sel.length_km.sum()),
                "unmatched_ids": ";".join(sorted(selected - roadids)),
                "main_snap_km": 50,
            }
        )
        key = tuple(sorted(effective))
        if key not in cache:
            times = (
                dijkstra(
                    adjacency(roads, ids, effective),
                    directed=False,
                    indices=sources,
                    min_only=True,
                )
                if effective and len(sources)
                else stress.copy()
            )
            require(
                (
                    np.all(
                        times[np.isfinite(stress)] <= stress[np.isfinite(stress)] + 1e-8
                    )
                ),
                ("Validation failed in health_intervention49.py:68"),
            )
            metrics = summary(t0, times, w, total)
            gainmask = (w > 0) & np.isfinite(stress) & np.isfinite(times)
            metrics["population_weighted_time_gain_h"] = (
                float(
                    np.average(stress[gainmask] - times[gainmask], weights=w[gainmask])
                )
                if gainmask.any()
                else np.nan
            )
            for label, ind in groups.items():
                valid = ind[np.isfinite(stress[ind]) & np.isfinite(times[ind])]
                metrics[label + "_time_gain_h"] = (
                    float(np.average(stress[valid] - times[valid], weights=w[valid]))
                    if len(valid)
                    else np.nan
                )
                metrics[label + "_population"] = float(w[ind].sum())
            for h in [0.5, 1.0, 2.0, 4.0]:
                metrics[f"coverage_gain_{h:g}h_people"] = (
                    metrics[f"covered_population_extreme_{h:g}h"]
                    - before[f"covered_population_extreme_{h:g}h"]
                )
            a, b = before["gini_extreme_reachable"], metrics["gini_extreme_reachable"]
            metrics["gini_reduction_vs_stress"] = (
                a - b if a is not None and b is not None else np.nan
            )
            gains = stress[gainmask] - times[gainmask]
            changed = gains != 0
            cache[key] = (
                metrics,
                node.node.to_numpy()[gainmask][changed],
                gains[changed],
            )
        metrics, changed_nodes, gains = cache[key]
        gain_writer.write_table(
            pa.table(
                {
                    "trial_index": pa.array(np.full(len(gains), n, dtype=np.int16)),
                    "node": pa.array(changed_nodes, type=pa.int64()),
                    "gain_h": pa.array(gains, type=pa.float64()),
                }
            )
        )
        rows.append(
            {
                "country": c,
                "strategy": trial.strategy,
                "fraction": trial.fraction,
                "seed": trial.seed,
                "snap_km": 50,
                "sample": "own_fixed_baseline_population",
                "baseline_pressure_pwmtt_h": before["pwmtt_extreme_reachable_h"],
                "baseline_pressure_gini": before["gini_extreme_reachable"],
                **metrics,
            }
        )
        if n % 50 == 0:
            print(
                "HEALTH_INTERVENTION",
                c,
                n + 1,
                len(trials),
                "distinct_selections",
                len(cache),
                flush=True,
            )
    gain_writer.close()
    pd.DataFrame(rows).to_csv(out / "health_intervention_metrics.csv", index=False)
    pd.DataFrame(maps).to_csv(out / "selected_road_mapping.csv", index=False)
    write(
        out / "manifest.json",
        {
            "status": "PASS",
            "country": c,
            "evaluated_global_trials": len(rows),
            "snap_km": 50,
            "facilities": "same retained baseline sources; nearest facility allowed to change after full multi-source rerouting",
            "population": "same node populations and total denominator across strategies",
            "objective": "evaluate globally selected network strategies, not reoptimize healthcare objective",
            "node_time_gain_sha256": sha(out / "node_time_gain_by_trial.parquet"),
            "gain_reconstruction": "t_intervention=t_extreme_50km_h-gain_h; absent node/trial rows mean exactly unchanged stress time; positive-population paired finite nodes only; preserve signed floating-point differences",
            "unmatched_selection_policy": "report paved/outside-national-inventory and outside-LCC selections explicitly; never invent edges",
            "source_sha256": sha(__file__),
        },
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--country")
    p.add_argument("--build-catalog", action="store_true")
    a = p.parse_args()
    build_catalog(a.root) if a.build_catalog else run(a.root, a.country)


if __name__ == "__main__":
    main()
