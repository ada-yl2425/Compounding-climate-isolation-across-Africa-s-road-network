"""Consolidate complete regional trials, uncertainty, selection and healthcare data."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, json, subprocess, tarfile
import numpy as np
import pandas as pd
from hpc.remaining49_pipeline import sha, write, now


def worldpop_exports(root, out):
    """State effective LCC scope and export explicitly defined origin quantities."""
    g = json.loads((root / "results/worldpop_graph/graph_manifest.json").read_text())
    d = json.loads((root / "results/worldpop_demand/demand_manifest.json").read_text())
    for source, name in [
        (
            "worldpop_graph/country_lcc_scope.csv",
            "intervention_country_lcc_scope_49.csv",
        ),
        (
            "worldpop_demand/country_demand_population_ledger.csv",
            "intervention_demand_population_ledger_49.csv",
        ),
        (
            "worldpop_demand/selected_grid_cell_snap_ledger.csv",
            "intervention_demand_snap_ledger_49.csv",
        ),
        (
            "scores/baseline_origin_metrics.csv",
            "intervention_baseline_origin_metrics_49.csv",
        ),
    ]:
        pd.read_csv(root / "results" / source).to_csv(out / name, index=False)
    pd.read_parquet(root / "results/worldpop_demand/demand_nodes.parquet").to_csv(
        out / "intervention_demand_nodes_49.csv", index=False
    )
    rows = []
    maps = []
    checks = []
    baseline = json.loads((root / "results/scores/baseline.json").read_text())
    for p in sorted((root / "results/trials").glob("task_*/trial_*/recovery.csv")):
        t = pd.read_csv(p).iloc[0]
        a = pd.read_parquet(p.parent / "demand_origin_metrics.parquet")
        w = a.population_weight
        a0 = 0.5 * float(np.dot(w, a.gravity_normal_people_per_h))
        ar = 0.5 * float(np.dot(w, a.gravity_restored_people_per_h))
        np.testing.assert_allclose(
            [a0, ar], [baseline["A_normal"], t.A_restored], rtol=1e-12
        )
        np.testing.assert_allclose(
            a.population_times_paving_gain_percentage_points,
            100 * a.population_times_paving_gain_fraction,
            rtol=1e-12,
            atol=1e-8,
        )
        require(
            (t.recovery >= -1e-8), ("Validation failed in remaining49_summary.py:21")
        )
        checks.append(
            {
                "strategy": t.strategy,
                "fraction": t.fraction,
                "seed": t.seed,
                "A_normal_from_half_population_weighted_origin_sum": a0,
                "A_normal_pairwise": baseline["A_normal"],
                "A_after_from_half_population_weighted_origin_sum": ar,
                "A_after_pairwise": t.A_restored,
                "factor100_population_percentage_point_check": "PASS",
                "monotone_gain_check": "PASS",
                "recovery_above_one": bool(t.recovery > 1),
                "upper_bound_policy": "No upper clamping: unchanged pressure-improved roads can produce A_after>A_normal after vulnerable roads are restored",
            }
        )
        row = {k: t[k] for k in ["strategy", "fraction", "seed"]}
        row.update(
            demand_nodes=len(a),
            population_weight=float(w.sum()),
            population_target=d["population_target"],
            one_hour_rule="strictly 0<t<1 hour; original demand population weights, not full national populations",
        )
        for key in [
            "lost_any_neighbour_before",
            "regained_any_among_original_loss",
            "fully_restored_neighbours_among_original_loss",
            "still_below_baseline_neighbour_count",
        ]:
            row[key + "_demand_nodes"] = int(a[key].sum())
            row[key + "_population_weight"] = float(w[a[key]].sum())
        for key in [
            "population_times_climate_loss_fraction",
            "population_times_climate_loss_percentage_points",
            "population_times_paving_gain_fraction",
            "population_times_paving_gain_percentage_points",
        ]:
            row[key] = float(a[key].sum())
        row["gravity_population_product_unit"] = (
            "people times fraction, or people times percentage points after factor100; not number of affected people"
        )
        rows.append(row)
        if t.strategy == "combined" and t.fraction in [0.001, 0.02, 0.05]:
            a = a.copy()
            a["strategy"] = t.strategy
            a["fraction"] = t.fraction
            a["seed"] = t.seed
            maps.append(a)
    pd.DataFrame(rows).to_csv(
        out / "intervention_origin_population_metrics_49.csv", index=False
    )
    pd.DataFrame(checks).to_csv(
        out / "intervention_objective_unit_crosschecks_49.csv", index=False
    )
    pd.concat(maps, ignore_index=True).to_csv(
        out / "figure5_explicit_gravity_origin_data_49.csv", index=False
    )
    write(
        out / "intervention_scope_and_units49.json",
        {
            "status": "PASS",
            "source_country_count": 49,
            "effective_lcc_country_count": len(g["intervention_countries"]),
            "effective_lcc_countries": g["intervention_countries"],
            "demand_nodes": d["demand_nodes"],
            "represented_population_weight": d["represented_population_weight"],
            "population_target": d["population_target"],
            "regional_city_OD_is_separate": True,
            "figure5_original_formula_reproduced": False,
            "figure5_replacement_definition": "Origin A=sum_j pop_j/t_ij; loss_pp=100*(A_normal-A_pressure)/A_normal; restored gain_pp=100*(A_after-A_pressure)/A_normal; population times pp is not affected population",
            "neighbour_count_population_definition": "Sum original sampled node weights satisfying recorded before/after neighbour-count predicates; 0<t<1h",
            "source_sha256": sha(__file__),
        },
    )


def summarize(root):
    out = root / "results/summary"
    require_path(out).mkdir(exist_ok=True)
    ct = (
        json.loads((root / "config/study_contract.json").read_text())
        if (root / "config/study_contract.json").exists()
        else {
            "expected_intervention_trials": 406,
            "expected_future_comparisons": 14,
            "primary_random_fractions": [0.001, 0.01],
            "random_repetitions_primary": 200,
            "random_repetitions_other": 200,
        }
    )
    expected = ct["expected_intervention_trials"]
    expected_future = ct["expected_future_comparisons"]

    def save(name, table):
        table.to_csv(out / (name + "_49.csv"), index=False)

    tasks = pd.concat(
        [
            pd.read_csv(p)
            for p in sorted(
                (root / "results/trials").glob("task_*/trial_*/recovery.csv")
            )
        ],
        ignore_index=True,
    )
    require(
        (
            len(tasks) == expected
            and not tasks.duplicated(["strategy", "fraction", "seed"]).any()
        ),
        ("Validation failed in remaining49_summary.py:42"),
    )
    planned = pd.read_csv(root / "results/selection_catalog/trials.csv")
    checked = tasks.merge(
        planned,
        on=["strategy", "fraction", "seed"],
        suffixes=("_network", "_health"),
        validate="one_to_one",
    )
    require(
        (
            len(checked) == expected
            and (
                checked.selection_sha256_network == checked.selection_sha256_health
            ).all()
        ),
        ("Validation failed in remaining49_summary.py:45"),
    )
    save("intervention_all_trials", tasks)
    random = tasks.loc[tasks.strategy == "random"]
    intervals = []
    stability = []
    for f, t in random.groupby("fraction"):
        n_expected = (
            1
            if f == 0
            else (
                ct["random_repetitions_primary"]
                if f in ct["primary_random_fractions"]
                else ct["random_repetitions_other"]
            )
        )
        require(
            (len(t) == n_expected and set(t.seed) == set(range(n_expected))),
            ("Validation failed in remaining49_summary.py:50"),
        )
        v = t.recovery.dropna()
        intervals.append(
            {
                "fraction": f,
                "n_repetitions": len(t),
                "n_defined": len(v),
                "mean": v.mean(),
                "median": v.median(),
                "sd": v.std(),
                "empirical_p025": v.quantile(0.025),
                "empirical_p975": v.quantile(0.975),
                "zero_count": int((t.recovery == 0).sum()),
                "interval_type": "empirical replicate distribution, not confidence interval of mean",
            }
        )
        for n in ([50, 100, 150, 200] if len(t) >= 200 else [len(t)]):
            x = t.loc[t.seed < n, "recovery"]
            stability.append(
                {
                    "fraction": f,
                    "first_n_seeds": n,
                    "mean": x.mean(),
                    "median": x.median(),
                    "p025": x.quantile(0.025),
                    "p975": x.quantile(0.975),
                }
            )
    save("random_recovery_distribution", pd.DataFrame(intervals))
    save("random_repetition_stability", pd.DataFrame(stability))
    differences = []
    for f, g in tasks.groupby("fraction"):
        d = g.loc[g.strategy != "random"].set_index("strategy")
        r = g.loc[g.strategy == "random"].recovery
        differences.append(
            {
                "fraction": f,
                "combined_recovery": d.loc["combined", "recovery"],
                "NI_recovery": d.loc["NI", "recovery"],
                "CV_recovery": d.loc["CV", "recovery"],
                "random_mean_recovery": r.mean(),
                "combined_minus_NI_percentage_points": 100
                * (d.loc["combined", "recovery"] - d.loc["NI", "recovery"]),
                "combined_minus_random_mean_percentage_points": 100
                * (d.loc["combined", "recovery"] - r.mean()),
                "ratio_to_random_mean": (
                    d.loc["combined", "recovery"] / r.mean() if r.mean() > 0 else np.nan
                ),
                "ratio_undefined_policy": "undefined for nonpositive random mean; zero random trials retained",
            }
        )
    save("strategy_recovery_comparison", pd.DataFrame(differences))
    scored = pd.read_parquet(root / "results/scores/physical_road_scores.parquet")
    pool = scored.loc[scored.candidate]
    save(
        "candidate_inventory_country",
        pool.groupby("country", as_index=False).agg(
            candidate_physical_roads=("road_id", "size"),
            candidate_length_km=("length_km", "sum"),
        ),
    )
    selected = {}
    lengths = []
    lookup = scored.set_index("road_id")
    for path in sorted((root / "results/trials").glob("task_*/trial_*/recovery.csv")):
        rec = pd.read_csv(path).iloc[0]
        ids = pd.read_parquet(path.parent / "selected_physical_roads.parquet").road_id
        if rec.strategy != "random":
            selected[(rec.strategy, float(rec.fraction))] = set(ids)
        sub = lookup.loc[ids].reset_index()
        for c, t in sub.groupby("country"):
            lengths.append(
                {
                    "strategy": rec.strategy,
                    "fraction": rec.fraction,
                    "seed": rec.seed,
                    "country": c,
                    "selected_physical_roads": len(t),
                    "selected_length_km": t.length_km.sum(),
                    "mean_length_km": t.length_km.mean(),
                    "median_length_km": t.length_km.median(),
                    "length_budget": "same physical-road count fraction, not equal-length or cost budget",
                }
            )
    save("selected_road_country_lengths", pd.DataFrame(lengths))
    overlaps = []
    diffroads = []
    geometry = pd.concat(
        [
            pd.read_parquet(p)
            for p in sorted((root / "results/selection_geometry").glob("*.parquet"))
        ],
        ignore_index=True,
    )
    require(
        (not geometry.road_id.duplicated().any()),
        ("Validation failed in remaining49_summary.py:71"),
    )
    geometry_index = geometry.set_index("road_id").geometry_sha256
    length_index = lookup.length_km
    geometric_lengths = []
    checked_lookup = False
    for path in sorted((root / "results/trials").glob("task_*/trial_*/recovery.csv")):
        rec = pd.read_csv(path).iloc[0]
        ids = pd.read_parquet(path.parent / "selected_physical_roads.parquet")
        x = ids.copy()
        x["geometry_sha256"] = geometry_index.reindex(ids.road_id).to_numpy()
        x["length_km"] = length_index.reindex(ids.road_id).to_numpy()
        require(
            (len(x) == len(ids)), ("Validation failed in remaining49_summary.py:79")
        )
        require(
            (not x[["geometry_sha256", "length_km"]].isna().any().any()),
            ("Validation failed in remaining49_summary.py:80"),
        )
        if len(x) and not checked_lookup:
            previous = ids.merge(geometry, on="road_id", validate="one_to_one").join(
                lookup[["length_km"]], on="road_id"
            )
            pd.testing.assert_frame_equal(x, previous)
            checked_lookup = True
        unique = x.drop_duplicates("geometry_sha256")
        geometric_lengths.append(
            {
                "strategy": rec.strategy,
                "fraction": rec.fraction,
                "seed": rec.seed,
                "selected_physical_road_ids": len(x),
                "exact_unique_geometries": len(unique),
                "duplicate_or_reversed_geometry_rows": len(x) - len(unique),
                "unique_id_length_km": x.length_km.sum(),
                "exact_geometry_deduplicated_length_km": unique.length_km.sum(),
                "length_definition": "Exact normalized 2D whole-feature geometry deduplication; not a union of partially overlapping segments or cost estimate",
            }
        )
    save("selected_road_geometry_length_audit", pd.DataFrame(geometric_lengths))
    for f in [0.001, 0.01]:
        a, b = selected[("combined", f)], selected[("NI", f)]
        overlaps.append(
            {
                "fraction": f,
                "combined_count": len(a),
                "NI_count": len(b),
                "intersection": len(a & b),
                "jaccard": len(a & b) / len(a | b) if a | b else np.nan,
                "same_K_overlap_fraction": len(a & b) / len(a) if a else np.nan,
            }
        )
        for label, ids in [("combined_only", a - b), ("NI_only", b - a)]:
            x = scored.loc[
                scored.road_id.isin(ids),
                ["road_id", "country", "length_km", "NI", "CV", "combined"],
            ].copy()
            x["fraction"] = f
            x["selection_difference"] = label
            diffroads.append(x)
    save("combined_vs_NI_selection_overlap", pd.DataFrame(overlaps))
    save("combined_vs_NI_difference_roads", pd.concat(diffroads, ignore_index=True))
    future = pd.concat(
        [
            pd.read_csv(p)
            for p in sorted(
                (root / "results/future").glob("task_*/future_rank_comparisons.csv")
            )
        ],
        ignore_index=True,
    )
    require(
        (len(future) == expected_future),
        ("Validation failed in remaining49_summary.py:93"),
    )
    save("future_ranking_comparisons", future)
    health = pd.concat(
        [
            pd.read_csv(p)
            for p in sorted(
                (root / "results/health_intervention").glob(
                    "*/health_intervention_metrics.csv"
                )
            )
        ],
        ignore_index=True,
    )
    mapping = pd.concat(
        [
            pd.read_csv(p)
            for p in sorted(
                (root / "results/health_intervention").glob(
                    "*/selected_road_mapping.csv"
                )
            )
        ],
        ignore_index=True,
    )
    require(
        (len(health) == 49 * expected and health.country.nunique() == 49),
        ("Validation failed in remaining49_summary.py:97"),
    )
    save("health_intervention_country_trials", health)
    save("health_intervention_selected_road_mapping", mapping)
    aggregates = []
    for keys, t in health.groupby(["strategy", "fraction", "seed"]):
        row = dict(zip(["strategy", "fraction", "seed"], keys))
        weights = t.included_population.to_numpy()
        row["country_count"] = len(t)
        row["included_population"] = weights.sum()
        for col in [
            "population_weighted_time_gain_h",
            "gini_reduction_vs_stress",
            "baseline_above_P80_time_gain_h",
            "baseline_P40_to_P60_time_gain_h",
            "tgr_delta_distribution_population_weighted",
        ]:
            x = t[col].to_numpy(float)
            ok = np.isfinite(x) & np.isfinite(weights) & (weights > 0)
            row[col + "_country_equal_mean"] = (
                float(x[np.isfinite(x)].mean()) if np.isfinite(x).any() else np.nan
            )
            row[col + "_country_population_weighted_mean"] = (
                float(np.average(x[ok], weights=weights[ok])) if ok.any() else np.nan
            )
            row[col + "_defined_countries"] = int(np.isfinite(x).sum())
        for label in ["baseline_above_P80", "baseline_P40_to_P60"]:
            x = t[label + "_time_gain_h"].to_numpy(float)
            g = t[label + "_population"].to_numpy(float)
            ok = np.isfinite(x) & (g > 0)
            row[label + "_pooled_group_time_gain_h"] = (
                np.average(x[ok], weights=g[ok]) if ok.any() else np.nan
            )
        for col in [
            "coverage_gain_0.5h_people",
            "coverage_gain_1h_people",
            "coverage_gain_2h_people",
            "coverage_gain_4h_people",
        ]:
            row[col] = t[col].sum()
        aggregates.append(row)
    agg = pd.DataFrame(aggregates)
    save("health_intervention_strategy_trials", agg)
    uncertainty = []
    for f, t in agg.loc[agg.strategy == "random"].groupby("fraction"):
        for metric in t.select_dtypes(include="number").columns:
            if metric in ["fraction", "seed"]:
                continue
            v = t[metric].dropna()
            uncertainty.append(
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
                }
            )
    save("health_intervention_random_distribution", pd.DataFrame(uncertainty))
    if (root / "results/pooled_health_parts").exists():
        from hpc.health_intervention_pooled49 import collect_parts

        collect_parts(root, out)
    else:
        from hpc.health_intervention_pooled49 import compute as pooled_health

        pooled_health(root, out)
    pairs = pd.read_parquet(root / "results/africa/route_decomposition.parquet")
    cities = pd.read_parquet(root / "results/africa/cities_snapped.parquet")
    metadata = cities.set_index("city_id")
    country_col = "country_folder" if "country_folder" in cities else "country"
    for side in ["origin", "destination"]:
        pairs[side + "_country"] = pairs[side + "_id"].map(metadata[country_col])
    pairs["international"] = pairs.origin_country != pairs.destination_country
    physical = pd.read_parquet(
        root / "results/africa/physical_roads.parquet",
        columns=["road_id", "length_km", "w0", "w1", "synthetic"],
    ).set_index("road_id")
    exposure = []
    for row in pairs.itertuples(index=False):
        p = physical.loc[list(row.baseline_path_road_ids)]
        real = p.loc[~p.synthetic]
        length = float(real.length_km.sum())
        speed_drop = (
            float(np.average(1 - real.w0 / real.w1, weights=real.length_km))
            if length
            else np.nan
        )
        exposure.append(
            {
                "matched_path_length_weighted_speed_reduction_fraction": speed_drop,
                "matched_path_uniform_time_increase_fraction": (
                    speed_drop / (1 - speed_drop)
                    if np.isfinite(speed_drop) and speed_drop < 1
                    else np.nan
                ),
                "fixed_direct_increase_h": (
                    row.t_fixed_extreme_h - row.t_baseline_h
                    if row.status == "connected"
                    else np.nan
                ),
                "net_increase_h": (
                    row.t_rerouted_extreme_h - row.t_baseline_h
                    if row.status == "connected"
                    else np.nan
                ),
                "baseline_synthetic_time_h": float(p.loc[p.synthetic, "w0"].sum()),
            }
        )
    pairs = pd.concat([pairs.reset_index(drop=True), pd.DataFrame(exposure)], axis=1)
    save("regional_OD_path_exposure_details", pairs)
    from hpc.network_batch import summarize_pairs

    save("regional_route_summary", summarize_pairs(pairs))
    matched = []
    for label, t in [
        ("all", pairs),
        ("international", pairs.loc[pairs.international]),
        ("domestic", pairs.loc[~pairs.international]),
    ]:
        t = t.loc[t.status == "connected"]
        for mode in ["equal", "population_product"]:
            w = np.ones(len(t)) if mode == "equal" else t.od_weight.to_numpy()
            if not len(t) or w.sum() <= 0:
                continue
            r = {
                "od_scope": label,
                "weighting": mode,
                "n_connected_od": len(t),
                "interpretation": "fixed path cost and rerouting relief decomposition; residual is not a causal topological amplification estimate",
            }
            for col in [
                "matched_path_length_weighted_speed_reduction_fraction",
                "matched_path_uniform_time_increase_fraction",
                "direct_increase_pct",
                "net_increase_pct",
                "rerouting_relief_h",
                "fixed_direct_increase_h",
                "net_increase_h",
                "baseline_synthetic_time_h",
            ]:
                x = t[col].to_numpy(float)
                ok = np.isfinite(x)
                r[col] = float(np.average(x[ok], weights=w[ok])) if ok.any() else np.nan
            speed = 100 * r["matched_path_length_weighted_speed_reduction_fraction"]
            r["net_time_AR_vs_same_path_speed"] = (
                r["net_increase_pct"] / speed if speed > 0 else np.nan
            )
            r["fixed_time_AR_vs_same_path_speed"] = (
                r["direct_increase_pct"] / speed if speed > 0 else np.nan
            )
            e0 = np.average(1 / t.t_baseline_h, weights=w)
            e1 = np.average(1 / t.t_rerouted_extreme_h, weights=w)
            r["OD_efficiency_loss_pct"] = 100 * (1 - e1 / e0)
            r["OD_efficiency_AR_vs_same_path_speed"] = (
                r["OD_efficiency_loss_pct"] / speed if speed > 0 else np.nan
            )
            matched.append(r)
    save("regional_matched_path_comparison", pd.DataFrame(matched))
    pd.DataFrame(
        [
            {
                **summarize_pairs(t).iloc[0].to_dict(),
                "od_scope": "international" if label else "domestic",
            }
            for label, t in pairs.groupby("international")
        ]
    ).to_csv(
        out / "regional_international_vs_domestic_route_summary_49.csv", index=False
    )
    is_worldpop = (root / "results/worldpop_demand/demand_manifest.json").exists()
    if is_worldpop:
        bundle = json.loads(
            (root / "results/selected_road_geometries/manifest.json").read_text()
        )
        require(
            (bundle["status"] == "PASS" and bundle["country_count"] == 49),
            ("Validation failed in remaining49_summary.py:156"),
        )
        for r in bundle["sources"]:
            require(
                (
                    sha(
                        root
                        / "results/selected_road_geometries"
                        / (r["country"] + ".parquet")
                    )
                    == r["selected_parquet_sha256"]
                ),
                ("Validation failed in remaining49_summary.py:157"),
            )
        worldpop_exports(root, out)
    intervention_scope = (
        json.loads((out / "intervention_scope_and_units49.json").read_text())
        if is_worldpop
        else {}
    )
    write(
        out / "result_register49.json",
        {
            "status": "COMPLETED_REGISTERED_COMPUTATIONS_WITH_DOCUMENTED_LIMITS",
            "country_count": 49,
            "regional_city_count": len(cities),
            "intervention_scope": intervention_scope,
            "random_repetitions_primary_budgets": ct["random_repetitions_primary"],
            "random_repetitions_other_budgets": ct["random_repetitions_other"],
            "intervention_trials": expected,
            "health_country_trial_rows": len(health),
            "future_comparisons": expected_future,
            "completed_at": now(),
            "source_snapshot_sha256": sha(root / "code_snapshot.tar.gz"),
            "finalization_source_snapshot_sha256": (
                sha(root / "final_code_snapshot.tar.gz")
                if (root / "final_code_snapshot.tar.gz").exists()
                else None
            ),
            "interpretation": [
                "terrain-corrected physical source-road budget with independently projected parallel roads",
                "synthetic border connections retain original 0.2 degree/40kmh assumption; no border controls or congestion",
                "original stratified WorldPop demand and baseline continental LCC for intervention; separate83city regional OD layer",
                "fixed road topology, WorldPop demand weights and baseline NI for future comparisons",
                "health effects evaluate global selections on49national graphs with fixed main50km population/facilities; no healthcare objective reoptimization or investment-cost inference",
            ],
            "normalized_percolation_gap": "NOT_COMPUTED: original normalization formula not recoverable; raw national/district curves and explicit unnormalized difference retained in local49summaries",
            "figure5_original_formula": "NOT_REPRODUCED: explicitly defined origin gravity loss/recovery arrays and units supplied; no invented reconstruction of old panel",
            "summary_sha256": {p.name: sha(p) for p in out.glob("*.csv")},
        },
    )
    files = [
        p
        for d in [root / "results", root / "status", root / "config", root / "jobs"]
        for p in d.rglob("*")
        if p.is_file() and not p.is_relative_to(root / "results/road_geometries")
    ]
    files += [
        root / "code_snapshot.tar.gz",
        root / "code_snapshot.json",
        root / "input_gate.json",
        root / "submitted_jobs.json",
        root / "job_plan.json",
    ]
    files += [p for p in root.glob("*code_snapshot*") if p.is_file()]
    inventory = {str(p.relative_to(root)): sha(p) for p in sorted(files)}
    write(
        root / "archives/remaining49_results.inventory.json",
        {
            "country_count": 49,
            "member_sha256": inventory,
            "excluded_duplicate_cache": "results/road_geometries/; every actual selected road geometry is retained in results/selected_road_geometries/; base shapefiles remain in previously verified raw input archive",
        },
    )
    archive = root / "archives/remaining49_results.tar.zst"
    temp = archive.with_suffix(".zst.partial")
    with temp.open("wb") as dest:
        proc = subprocess.Popen(
            ["zstd", "-T2", "-3"], stdin=subprocess.PIPE, stdout=dest
        )
        with tarfile.open(fileobj=proc.stdin, mode="w|") as t:
            for name in inventory:
                t.add(root / name, arcname=name, recursive=False)
            t.add(
                root / "archives/remaining49_results.inventory.json",
                arcname="archive_inventory.json",
            )
        proc.stdin.close()
        require((proc.wait() == 0), ("Validation failed in remaining49_summary.py:172"))
    temp.replace(archive)
    write(
        root / "archives/remaining49_results.manifest.json",
        {
            "status": "PASS",
            "country_count": 49,
            "bytes": archive.stat().st_size,
            "sha256": sha(archive),
            "archive": archive.name,
            "inventory_sha256": sha(
                root / "archives/remaining49_results.inventory.json"
            ),
            "verified_input_country_count": 49,
            "member_count": len(inventory),
        },
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    a = p.parse_args()
    summarize(a.root)
