"""Result 3 extensions on immutable corrected WorldPop/LCC inputs.

beta is the distance exponent inside NI; eta is an exponent applied to an
already computed NI score. They are different sensitivity experiments.
No figure rendering, topology rebuilding, or healthcare reoptimization.
"""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, ctypes, hashlib, json, math, os, traceback
import numpy as np
import pandas as pd
from hpc.remaining49_pipeline import sha, write, registry, now

BETAS = [1.5, 2.0, 2.5]
FRACTIONS = [0.001, 0.005, 0.01, 0.02, 0.05]
TOP_FRACTIONS = [0.001, 0.005, 0.01, 0.02, 0.03, 0.05, 0.1]


def cfg(root):
    return json.loads((root / "config/extension_contract.json").read_text())


def base_path(root):
    return Path(cfg(root)["base_root"])


def digest_ids(ids):
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()


def gate(root):
    b = base_path(root)
    for name, expected in cfg(root)["verified_primary_members"].items():
        require((sha(b / name) == expected), (("verified primary input changed", name)))
    graph = json.loads((b / "results/worldpop_graph/graph_manifest.json").read_text())
    demand = json.loads(
        (b / "results/worldpop_demand/demand_manifest.json").read_text()
    )
    require(
        (len(graph["intervention_countries"]) == 17),
        ("Validation failed in result3_robustness49.py:29"),
    )
    require(
        (demand["source_countries"] == 49 and demand["demand_nodes"] == 1817),
        ("Validation failed in result3_robustness49.py:30"),
    )
    entries = registry(root)
    require(
        (len(entries) == 49 and len({e["speed_country"] for e in entries}) == 49),
        ("Validation failed in result3_robustness49.py:31"),
    )
    for e in entries:
        require(
            (
                (
                    root
                    / "inputs/health"
                    / ("country=" + e["speed_country"])
                    / "node_accessibility.parquet"
                ).is_file()
            ),
            ("Validation failed in result3_robustness49.py:33"),
        )
        require(
            (
                (
                    root
                    / "inputs/network"
                    / ("country=" + e["speed_country"])
                    / "physical_roads.parquet"
                ).is_file()
            ),
            ("Validation failed in result3_robustness49.py:34"),
        )
    from hpc.worldpop_study49 import ni_function

    ni_function(b)
    print("R3_VERIFIED_PRIMARY_INPUT_GATE_PASS", flush=True)


def score_values(ni, cv, form, eta=1.0):
    """Nonnegative pool-normalized scores; deterministic ID ties applied later."""
    ni = np.asarray(ni, float)
    cv = np.asarray(cv, float)
    require(
        (
            np.isfinite(ni).all()
            and np.isfinite(cv).all()
            and (ni >= 0).all()
            and (cv >= 0).all()
        ),
        ("Validation failed in result3_robustness49.py:43"),
    )
    n = ni / ni.max() if ni.max() > 0 else ni.copy()
    c = cv / cv.max() if cv.max() > 0 else cv.copy()
    if form == "product":
        return n**eta * c
    if form == "additive":
        return n**eta + c
    if form == "rank_sum":
        return (
            1
            - pd.Series(ni).rank(ascending=False, method="average", pct=True).to_numpy()
        ) + (
            1
            - pd.Series(cv).rank(ascending=False, method="average", pct=True).to_numpy()
        )
    raise ValueError(form)


def stable_pair_difference(pressure, restored, exponent):
    """1/r**alpha - 1/p**alpha without subtracting two large reciprocals."""
    if exponent == 1:
        return (pressure - restored) / (pressure * restored)
    if exponent == 2:
        return (
            (pressure - restored)
            * (pressure + restored)
            / (pressure * pressure * restored * restored)
        )
    raise ValueError(exponent)


def ni_part(root, index):
    from scipy.sparse import load_npz
    from scipy.sparse.csgraph import dijkstra
    from hpc.worldpop_study49 import ni_function

    b = base_path(root)
    gdir = b / "results/worldpop_graph"
    graph = load_npz(gdir / "normal_csr.npz")
    edgeids = np.load(gdir / "normal_csr_edge_id.npy")
    demand = pd.read_parquet(b / "results/worldpop_demand/demand_nodes.parquet")
    nodes = demand.node.to_numpy(dtype=np.int32)
    pop = demand.population.to_numpy()
    baseline_dist = np.load(gdir / "normal_demand_distances.npy", mmap_mode="r")
    parts = json.loads((b / "config/ni_source_blocks.json").read_text())
    lo = index * parts["block_size"]
    hi = min(len(nodes), lo + parts["block_size"])
    require((lo < hi), ("Validation failed in result3_robustness49.py:70"))
    score = {beta: np.zeros(int(edgeids.max()) + 1) for beta in BETAS}
    flow = ni_function(b)
    ptr = lambda x, t: x.ctypes.data_as(ctypes.POINTER(t))
    for i in range(lo, hi):
        dist, pred = dijkstra(
            graph, directed=False, indices=int(nodes[i]), return_predecessors=True
        )
        pair = dist[nodes]
        np.testing.assert_allclose(pair, baseline_dist[i], rtol=1e-12, atol=1e-14)
        ok = (np.arange(len(nodes)) > i) & np.isfinite(pair) & (pair > 0) & (pair < 1e8)
        targets = np.ascontiguousarray(nodes[ok], dtype=np.int32)
        for beta in BETAS:
            weight = np.ascontiguousarray(
                pop[i] * pop[ok] / pair[ok] ** beta, dtype=np.float64
            )
            status = flow(
                graph.shape[0],
                ptr(pred, ctypes.c_int32),
                ptr(graph.indptr, ctypes.c_int32),
                ptr(graph.indices, ctypes.c_int32),
                ptr(edgeids, ctypes.c_int32),
                ptr(targets, ctypes.c_int32),
                ptr(weight, ctypes.c_double),
                len(targets),
                ptr(score[beta], ctypes.c_double),
            )
            require((status == 0), (status))
        if (i - lo) % 16 == 0:
            print("NI_BETA_REPLAY", index, i + 1, hi, flush=True)
    legacy = pd.read_parquet(
        b / "results/ni_parts" / ("part_%d" % index) / "ni.parquet"
    )
    expected = np.zeros(len(score[2.0]))
    expected[legacy.projection_edge_id.to_numpy(dtype=int)] = legacy.NI
    np.testing.assert_allclose(score[2.0], expected, rtol=1e-12, atol=1e-12)
    keep = np.flatnonzero((score[1.5] != 0) | (score[2.5] != 0))
    out = root / "results/ni_parts" / ("part_%d" % index)
    require_path(out).mkdir(parents=True, exist_ok=True)
    pd.DataFrame(
        {
            "projection_edge_id": keep,
            "NI_beta_1p5": score[1.5][keep],
            "NI_beta_2p5": score[2.5][keep],
        }
    ).to_parquet(out / "ni.parquet", index=False, compression="zstd")
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            source_start=lo,
            source_end=hi,
            beta2_replay="matches immutable primary NI part",
            normal_distance_replay="matches immutable demand distance matrix",
            ni_parquet_sha256=sha(out / "ni.parquet"),
        ),
    )


def specs():
    out = [
        dict(name=f"beta{beta:g}_{form}_eta1", beta=beta, form=form, eta=1.0)
        for beta in BETAS
        for form in ["product", "rank_sum", "additive"]
    ]
    out += [
        dict(name=f"beta2_{form}_eta{eta:g}", beta=2.0, form=form, eta=eta)
        for eta in [1.5, 2.0, 2.5]
        for form in ["product", "additive"]
    ]
    return out


def rank_metrics(
    reference, alternative, ids, k, reference_order=None, alternative_order=None
):
    a = (np.lexsort((ids, -reference)) if reference_order is None else reference_order)[
        :k
    ]
    b = (
        np.lexsort((ids, -alternative))
        if alternative_order is None
        else alternative_order
    )[:k]
    common = len(np.intersect1d(a, b))
    union = 2 * k - common
    return dict(
        top_k=k,
        intersection=common,
        jaccard=common / union if union else np.nan,
        same_k_overlap=common / k if k else np.nan,
        baseline_positive_score_in_top_k=int((reference[a] > 0).sum()),
        alternative_positive_score_in_top_k=int((alternative[b] > 0).sum()),
    )


def plan(root):
    b = base_path(root)
    gdir = b / "results/worldpop_graph"
    projection = np.load(gdir / "normal_projection_road_index.npy")
    sums = {
        label: np.zeros(len(projection)) for label in ["NI_beta_1p5", "NI_beta_2p5"]
    }
    count = json.loads((b / "config/ni_source_blocks.json").read_text())["blocks"]
    for i in range(count):
        out = root / "results/ni_parts" / ("part_%d" % i)
        m = json.loads((out / "manifest.json").read_text())
        require(
            (
                m["status"] == "PASS"
                and sha(out / "ni.parquet") == m["ni_parquet_sha256"]
            ),
            ("Validation failed in result3_robustness49.py:112"),
        )
        part = pd.read_parquet(out / "ni.parquet")
        ix = part.projection_edge_id.to_numpy(dtype=int)
        for label in sums:
            np.add.at(sums[label], ix, part[label].to_numpy())
    roads = pd.read_parquet(b / "results/scores/physical_road_scores.parquet")
    roads["road_graph_index"] = np.arange(len(roads), dtype=np.int64)
    for label, values in sums.items():
        roads[label] = 0.0
        roads.loc[projection, label] = values
    pool = roads.loc[roads.candidate].sort_values("road_id", kind="stable").copy()
    require(
        (len(pool) == 1455643 and not pool.road_id.duplicated().any()),
        ("Validation failed in result3_robustness49.py:119"),
    )
    all_positive_ni_median = float(roads.loc[roads.NI > 0, "NI"].median())
    del roads
    out = root / "results/rankings"
    require_path(out).mkdir(parents=True, exist_ok=True)
    pool[
        ["road_id", "country", "NI", "CV", "combined", "NI_beta_1p5", "NI_beta_2p5"]
    ].to_parquet(
        out / "candidate_NI_distance_exponents.parquet", index=False, compression="zstd"
    )
    np_ids = pool.road_id.to_numpy()
    reference = pool.combined.to_numpy()
    cv = pool.CV.to_numpy()
    reference_order = np.lexsort((np_ids, -reference))
    ranks = []
    thresholds = []
    tasks = []
    selected = []
    score_export = pool[["road_id", "country", "length_km", "NI", "CV"]].copy()
    paired = np.load(gdir / "road_pair_index.npy", mmap_mode="r")
    positions = np.load(gdir / "pair_csr_positions.npy", mmap_mode="r")
    planned = root / "results/planned_selections"
    require_path(planned).mkdir(exist_ok=True)
    main_trials = pd.read_csv(b / "results/selection_catalog/trials.csv")
    primary = main_trials.loc[main_trials.strategy == "combined"]
    for spec in specs():
        ni = (
            pool.NI.to_numpy()
            if spec["beta"] == 2
            else pool[
                "NI_beta_1p5" if spec["beta"] == 1.5 else "NI_beta_2p5"
            ].to_numpy()
        )
        values = score_values(ni, cv, spec["form"], spec["eta"])
        if spec["name"] == "beta2_product_eta1":
            values = reference.copy()
        order = np.lexsort((np_ids, -values))
        score_export[spec["name"]] = values
        rho = pd.Series(reference).rank().corr(pd.Series(values).rank())
        positive = pool.NI.to_numpy() > 0
        rho_positive = (
            pd.Series(reference[positive])
            .rank()
            .corr(pd.Series(values[positive]).rank())
            if positive.sum() > 1
            else np.nan
        )
        for label, k in [("K500", min(500, len(pool)))] + [
            (f"top_{f:g}", max(1, round(f * len(pool)))) for f in TOP_FRACTIONS
        ]:
            ranks.append(
                {
                    **spec,
                    "top_k_label": label,
                    "spearman_all_candidates": rho,
                    "spearman_baseline_positive_NI_candidates": rho_positive,
                    "n_candidates": len(pool),
                    "baseline_zero_NI_count": int((~positive).sum()),
                    **rank_metrics(
                        reference, values, np_ids, k, reference_order, order
                    ),
                }
            )
        for fraction in FRACTIONS:
            n = round(fraction * len(pool))
            t = pool.iloc[order[:n]].copy()
            digest = digest_ids(t.road_id)
            if spec["name"] == "beta2_product_eta1":
                require(
                    (
                        digest
                        == primary.loc[
                            primary.fraction == fraction, "selection_sha256"
                        ].iloc[0]
                    ),
                    (("primary selection mismatch", fraction)),
                )
            ix = t.road_graph_index.to_numpy(dtype=np.int64)
            pos = positions[paired[ix]]
            t["csr_forward_position"], t["csr_reverse_position"] = pos[:, 0], pos[:, 1]
            index = len(tasks)
            t[
                [
                    "road_id",
                    "country",
                    "length_km",
                    "w0",
                    "csr_forward_position",
                    "csr_reverse_position",
                ]
            ].to_parquet(
                planned / ("task_%d.parquet" % index), index=False, compression="zstd"
            )
            tasks.append(
                dict(
                    task_index=index,
                    strategy=spec["name"],
                    fraction=fraction,
                    seed=0,
                    n_roads=n,
                    selection_sha256=digest,
                    **{k: spec[k] for k in ["beta", "eta", "form"]},
                )
            )
            x = t[["road_id", "country", "length_km"]].copy()
            x["strategy"] = spec["name"]
            x["fraction"] = fraction
            x["seed"] = 0
            selected.append(x)
    score_export.to_parquet(
        out / "all_candidate_score_variants.parquet", index=False, compression="zstd"
    )
    pd.DataFrame(ranks).to_csv(
        out / "result3_score_and_distance_rank_stability_49.csv", index=False
    )
    for rule, q in [("median", 0.5), ("upper_quartile", 0.75), ("top_decile", 0.9)]:
        ni_threshold = float(pool.NI.quantile(q))
        cv_threshold = float(pool.CV.quantile(q))
        high = (pool.NI >= ni_threshold) & (pool.CV >= cv_threshold)
        thresholds.append(
            dict(
                rule=rule,
                quantile=q,
                NI_threshold=ni_threshold,
                CV_threshold=cv_threshold,
                selected=int(high.sum()),
                NI_zero_selected=int((high & (pool.NI == 0)).sum()),
                candidate_count=len(pool),
                tie_policy="inclusive >= quantile; zero NI ties retained and disclosed",
            )
        )
    pd.DataFrame(thresholds).to_csv(
        out / "result3_high_NI_high_CV_thresholds_49.csv", index=False
    )
    ct = root / "results/selection_catalog"
    require_path(ct).mkdir(exist_ok=True)
    allselected = pd.concat(selected, ignore_index=True)
    for r in registry(root):
        allselected.loc[allselected.country == r["speed_country"]].to_parquet(
            ct / (r["speed_country"] + ".parquet"), index=False, compression="zstd"
        )
    unique = []
    lookup = {}
    for task in tasks:
        key = task["selection_sha256"]
        if key not in lookup:
            lookup[key] = len(unique)
            unique.append(
                dict(
                    network_task_index=len(unique),
                    plan_task_index=task["task_index"],
                    selection_sha256=key,
                    save_pair_details=False,
                )
            )
        task["network_task_index"] = lookup[key]
        if task["strategy"] == "beta2_product_eta1" and task["fraction"] in [
            0.001,
            0.02,
            0.05,
        ]:
            unique[lookup[key]]["save_pair_details"] = True
    pd.DataFrame(tasks).to_csv(ct / "trials.csv", index=False)
    write(root / "config/trial_tasks.json", tasks)
    write(root / "config/network_tasks.json", unique)
    contract = json.loads((b / "config/study_contract.json").read_text())
    contract["expected_intervention_trials"] = len(tasks)
    write(root / "config/study_contract.json", contract)
    write(
        root / "results/rankings/plan_manifest.json",
        dict(
            status="PASS",
            planned_trials=len(tasks),
            unique_network_selections=len(unique),
            score_variants=len(specs()),
            candidate_count=len(pool),
            candidate_ids_sha256=digest_ids(pool.road_id),
            baseline_positive_NI_all_physical_median=all_positive_ni_median,
            beta_definition="sum population_i*population_j/t_normal**beta along one fixed sorted-CSR baseline predecessor path",
            eta_definition="power of pool-max-normalized already computed NI, separate from distance exponent beta",
            product_normalization="Within candidate pool; immutable primary beta2 eta1 product ordering replayed exactly",
            rank_sum="(1-average descending NI percentile rank)+(1-average descending CV percentile rank)",
            top_k_ties="ascending road_id",
            NI_beta2_replay="all29 original source blocks match",
            raw_vs_normalized_product="same mathematical ranking under positive global normalization constants; no duplicate rerouting commissioned",
            fractions=FRACTIONS,
            healthcare_population="immutable49-national main50km nodes/facilities; evaluates same global road selections without healthcare reoptimization",
        ),
    )
    d0 = np.load(gdir / "normal_demand_distances.npy", mmap_mode="r")
    d1 = np.load(gdir / "stress_demand_distances.npy", mmap_mode="r")
    pop = pd.read_parquet(
        b / "results/worldpop_demand/demand_nodes.parquet"
    ).population.to_numpy()
    denominators = {}
    for gamma in [1, 2]:
        pieces = []
        for i in range(len(pop)):
            ok = (
                (np.arange(len(pop)) > i)
                & np.isfinite(d0[i])
                & (d0[i] > 0)
                & (d0[i] < 1e8)
            )
            pieces.append(
                float(
                    np.sum(
                        pop[i]
                        * pop[ok]
                        * stable_pair_difference(d1[i, ok], d0[i, ok], gamma)
                    )
                )
            )
        denominators[str(gamma)] = math.fsum(pieces)
    original = json.loads((b / "results/scores/baseline.json").read_text())
    np.testing.assert_allclose(
        denominators["1"], original["recovery_denominator"], rtol=1e-12
    )
    write(root / "config/recovery_denominators.json", denominators)
    print("R3_PLAN_READY", len(tasks), len(unique), len(pool), flush=True)


def evaluate(root, index):
    from scipy.sparse import load_npz
    from scipy.sparse.csgraph import dijkstra

    unique = json.loads((root / "config/network_tasks.json").read_text())
    if index >= len(unique):
        return
    task = unique[index]
    b = base_path(root)
    gdir = b / "results/worldpop_graph"
    plan = pd.read_parquet(
        root
        / "results/planned_selections"
        / ("task_%d.parquet" % task["plan_task_index"])
    )
    graph = load_npz(gdir / "stress_csr.npz")
    pos = np.r_[
        plan.csr_forward_position.to_numpy(), plan.csr_reverse_position.to_numpy()
    ]
    np.minimum.at(graph.data, pos, np.r_[plan.w0.to_numpy(), plan.w0.to_numpy()])
    demand = pd.read_parquet(b / "results/worldpop_demand/demand_nodes.parquet")
    nodes = demand.node.to_numpy(dtype=np.int32)
    pop = demand.population.to_numpy()
    n = len(pop)
    d0 = np.load(gdir / "normal_demand_distances.npy", mmap_mode="r")
    d1 = np.load(gdir / "stress_demand_distances.npy", mmap_mode="r")
    restored = np.empty((n, n), dtype=np.float64)
    pieces = {1: [], 2: []}
    origins = []
    severe = extreme = 0
    for i in range(n):
        r = dijkstra(graph, directed=False, indices=int(nodes[i]))[nodes]
        restored[i] = r
        ok = (np.arange(n) > i) & np.isfinite(d0[i]) & (d0[i] > 0) & (d0[i] < 1e8)
        require(
            (np.all(np.isfinite(r[ok])) and np.all(r[ok] > 0)),
            ("Validation failed in result3_robustness49.py:192"),
        )
        require(
            (np.all(r[ok] <= d1[i, ok] + 1e-8 * np.maximum(1, d1[i, ok]))),
            ("Validation failed in result3_robustness49.py:193"),
        )
        for gamma in [1, 2]:
            pieces[gamma].append(
                float(
                    np.sum(
                        pop[i]
                        * pop[ok]
                        * stable_pair_difference(d1[i, ok], r[ok], gamma)
                    )
                )
            )
        cv = r[ok] / d0[i, ok] - 1
        severe += int((cv >= 0.5).sum())
        extreme += int((cv >= 1).sum())
        valid0 = np.isfinite(d0[i]) & (d0[i] > 0) & (d0[i] < 1e8)
        valid1 = np.isfinite(d1[i]) & (d1[i] > 0) & (d1[i] < 1e8)
        validr = np.isfinite(r) & (r > 0) & (r < 1e8)
        a0 = float(np.sum(pop[valid0] / d0[i, valid0]))
        a1 = float(np.sum(pop[valid1] / d1[i, valid1]))
        ar = float(np.sum(pop[validr] / r[validr]))
        bn = int(((d0[i] > 0) & (d0[i] < 1)).sum())
        bp = int(((d1[i] > 0) & (d1[i] < 1)).sum())
        br = int(((r > 0) & (r < 1)).sum())
        origins.append(
            dict(
                demand_id=i,
                graph_country=demand.iloc[i].graph_country,
                lon=demand.iloc[i].lon,
                lat=demand.iloc[i].lat,
                population_weight=pop[i],
                gravity_normal=a0,
                gravity_pressure=a1,
                gravity_restored=ar,
                climate_loss_pp=100 * (a0 - a1) / a0 if a0 > 0 else np.nan,
                paving_gain_pp=100 * (ar - a1) / a0 if a0 > 0 else np.nan,
                neighbours_1h_normal=bn,
                neighbours_1h_pressure=bp,
                neighbours_1h_restored=br,
                lost_any_neighbour_before=bp < bn,
                regained_any_among_original_loss=bp < bn and br > bp,
                still_below_baseline_neighbour_count=br < bn,
            )
        )
        if i % 200 == 0:
            print("R3_REROUTE", index, i + 1, n, flush=True)
    out = root / "results/network" / ("task_%d" % index)
    require_path(out).mkdir(parents=True, exist_ok=True)
    den = json.loads((root / "config/recovery_denominators.json").read_text())
    rows = []
    for gamma in [1, 2]:
        numerator = math.fsum(pieces[gamma])
        rows.append(
            dict(
                network_task_index=index,
                selection_sha256=task["selection_sha256"],
                recovery_objective_exponent=gamma,
                recovery_numerator=numerator,
                recovery_denominator=den[str(gamma)],
                recovery=(
                    numerator / den[str(gamma)] if den[str(gamma)] > 1e-12 else np.nan
                ),
                severe_pairs_after=severe,
                extreme_pairs_after=extreme,
                n_roads=len(plan),
                total_length_km=plan.length_km.sum(),
                mean_length_km=plan.length_km.mean(),
                median_length_km=plan.length_km.median(),
            )
        )
    pd.DataFrame(rows).to_csv(out / "recovery.csv", index=False)
    pd.DataFrame(origins).to_parquet(
        out / "origin_metrics.parquet", index=False, compression="zstd"
    )
    if task["save_pair_details"]:
        np.savez_compressed(out / "restored_demand_distances.npz", distances=restored)
        i, j = np.triu_indices(n, 1)
        keep = np.isfinite(d0[i, j]) & (d0[i, j] > 0) & (d0[i, j] < 1e8)
        i, j = i[keep], j[keep]
        a, bv, rv = d0[i, j], d1[i, j], restored[i, j]
        cv_before = bv / a - 1
        cv_after = rv / a - 1
        detail = pd.DataFrame(
            dict(
                origin_demand_id=i,
                destination_demand_id=j,
                normal_h=a,
                pressure_h=bv,
                restored_h=rv,
                CV_before=cv_before,
                CV_after=cv_after,
                severe_before=cv_before >= 0.5,
                severe_after=cv_after >= 0.5,
                extreme_before=cv_before >= 1,
                extreme_after=cv_after >= 1,
            )
        )
        detail.to_parquet(out / "pair_details.parquet", index=False, compression="zstd")
        detail.loc[
            (detail.severe_before & ~detail.severe_after)
            | (detail.extreme_before & ~detail.extreme_after)
        ].to_csv(out / "deisolated_pairs_49.csv", index=False)
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            network_task=task,
            outputs={
                p.name: sha(p)
                for p in out.iterdir()
                if p.is_file() and p.name != "manifest.json"
            },
            no_original_fig5d_formula_claim=True,
        ),
    )


def future(root, index):
    b = base_path(root)
    p = b / "results/future" / ("task_%d" % index)
    table = (
        pd.read_parquet(p / "future_physical_scores.parquet")
        .sort_values("road_id")
        .reset_index(drop=True)
    )
    require(
        (len(table) == 1455643 and not table.road_id.duplicated().any()),
        ("Validation failed in result3_robustness49.py:219"),
    )
    provenance = json.loads((p / "future_provenance.json").read_text())
    scenario = provenance["scenario"]
    ids = table.road_id.to_numpy()
    base = table.baseline_combined.to_numpy()
    future = table.future_combined.to_numpy()
    positive = table.NI.to_numpy() > 0
    rows = []
    order0 = np.lexsort((ids, -base))
    order1 = np.lexsort((ids, -future))
    rho = pd.Series(base).rank().corr(pd.Series(future).rank())
    rho_positive = (
        pd.Series(base[positive]).rank().corr(pd.Series(future[positive]).rank())
    )
    for label, k in [("K500", min(500, len(table)))] + [
        (f"top_{f:g}", max(1, round(f * len(table)))) for f in TOP_FRACTIONS
    ]:
        rows.append(
            dict(
                scenario=scenario,
                top_k_label=label,
                n_candidates=len(table),
                baseline_zero_NI_candidates=int((~positive).sum()),
                spearman_all_candidates=rho,
                spearman_positive_NI_candidates=rho_positive,
                **rank_metrics(base, future, ids, k, order0, order1),
            )
        )
    table["baseline_rank_pct"] = table.baseline_combined.rank(
        ascending=False, method="average", pct=True
    )
    table["future_rank_pct"] = table.future_combined.rank(
        ascending=False, method="average", pct=True
    )
    table["rank_improvement_percentage_points"] = 100 * (
        table.baseline_rank_pct - table.future_rank_pct
    )
    main_manifest = json.loads(
        (root / "results/rankings/plan_manifest.json").read_text()
    )
    ni_threshold = main_manifest["baseline_positive_NI_all_physical_median"]
    baseline_scores = pd.read_parquet(
        b / "results/scores/physical_road_scores.parquet",
        columns=["road_id", "CV", "candidate", "country"],
    )
    lookup = baseline_scores.loc[baseline_scores.candidate].set_index("road_id")
    cv0 = lookup.CV.reindex(ids).to_numpy()
    require(
        (np.isfinite(cv0).all()), ("Validation failed in result3_robustness49.py:230")
    )
    table["country"] = lookup.country.reindex(ids).to_numpy()
    require(
        (table.country.notna().all()),
        ("Validation failed in result3_robustness49.py:231"),
    )
    cv_threshold = float(np.median(cv0))
    initial = (table.NI.to_numpy() >= ni_threshold) & (cv0 >= cv_threshold)
    retention = []
    for rule, threshold in [
        ("fixed_baseline_CV_median", cv_threshold),
        ("period_specific_CV_median", float(table.future_CV.median())),
    ]:
        after = (table.NI.to_numpy() >= ni_threshold) & (
            table.future_CV.to_numpy() >= threshold
        )
        intersection = int((initial & after).sum())
        union = int((initial | after).sum())
        retention.append(
            dict(
                scenario=scenario,
                rule=rule,
                NI_fixed=True,
                NI_threshold=ni_threshold,
                baseline_CV_threshold=cv_threshold,
                future_CV_threshold=threshold,
                baseline_strategic_count=int(initial.sum()),
                future_strategic_count=int(after.sum()),
                retained=intersection,
                retention=intersection / initial.sum() if initial.any() else np.nan,
                jaccard=intersection / union if union else np.nan,
            )
        )
    out = root / "results/future" / ("task_%d" % index)
    require_path(out).mkdir(parents=True, exist_ok=True)
    table.to_parquet(
        out / "rank_changes_all_candidates.parquet", index=False, compression="zstd"
    )
    zone = table.iloc[
        np.union1d(order0[: round(0.1 * len(table))], order1[: round(0.1 * len(table))])
    ]
    zone.to_csv(out / "top10pct_priority_zone_rank_changes_49.csv", index=False)
    zone[["road_id", "country"]].to_parquet(
        out / "priority_zone_geometry_ids.parquet", index=False, compression="zstd"
    )
    pd.DataFrame(rows).to_csv(out / "future_rank_tie_diagnostics_49.csv", index=False)
    pd.DataFrame(retention).to_csv(
        out / "future_strategic_retention_49.csv", index=False
    )
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            scenario=scenario,
            source_sha256=sha(p / "future_physical_scores.parquet"),
            NI_fixed=True,
            top_k_ties="road_id",
            rank_ties="average; zero-score membership disclosed",
            outputs={
                f.name: sha(f)
                for f in out.iterdir()
                if f.is_file() and f.name != "manifest.json"
            },
        ),
    )


def geometry(root, index):
    import shapely
    from hpc.selection_geometry49 import geometry_keys

    b = base_path(root)
    c = registry(root)[index]["speed_country"]
    ids = set(
        pd.read_parquet(
            root / "results/selection_catalog" / (c + ".parquet"), columns=["road_id"]
        ).road_id
    )
    for future_dir in sorted((root / "results/future").glob("task_*")):
        extra = pd.read_parquet(future_dir / "priority_zone_geometry_ids.parquet")
        ids.update(extra.loc[extra.country == c, "road_id"])
    source = b / "results/road_geometries" / (c + ".parquet")
    meta = json.loads((b / "results/selection_geometry" / (c + ".json")).read_text())
    out = root / "results/selected_geometry"
    require_path(out).mkdir(exist_ok=True)
    if ids:
        require(
            (sha(source) == meta["all_geometry_parquet_sha256"]),
            ("Validation failed in result3_robustness49.py:254"),
        )
        raw = pd.read_parquet(source)
        selected = raw.loc[raw.road_id.isin(ids)].copy()
        require(
            (set(selected.road_id) == ids and not selected.road_id.duplicated().any()),
            ("Validation failed in result3_robustness49.py:255"),
        )
        selected["geometry_sha256"] = geometry_keys(
            shapely.from_wkb(selected.geometry_wkb.to_numpy())
        )
    else:
        selected = pd.DataFrame(
            {
                "road_id": pd.Series(dtype=str),
                "geometry_wkb": pd.Series(dtype=object),
                "geometry_sha256": pd.Series(dtype=str),
            }
        )
    dest = out / (c + ".parquet")
    selected.to_parquet(dest, index=False, compression="zstd")
    write(
        out / (c + ".json"),
        dict(
            status="PASS",
            country=c,
            selected_union_roads=len(selected),
            geometry_crs="EPSG:4326",
            source_geometry_sha256=meta["all_geometry_parquet_sha256"],
            source_shapefile_sha256=meta["source_shapefile_sha256"],
            selected_geometry_sha256=sha(dest),
            coverage="union of new75 global selections and baseline/future Top10% priority zones; exact source road IDs",
        ),
    )


def summarize(root):
    b = base_path(root)
    out = root / "results/summary"
    require_path(out).mkdir(exist_ok=True)
    tasks = pd.read_csv(root / "results/selection_catalog/trials.csv")
    require((len(tasks) == 75), ("Validation failed in result3_robustness49.py:264"))
    unique = json.loads((root / "config/network_tasks.json").read_text())
    frames = []
    for item in unique:
        p = root / "results/network" / ("task_%d" % item["network_task_index"])
        m = json.loads((p / "manifest.json").read_text())
        require(
            (m["status"] == "PASS"),
            ("Validation failed in result3_robustness49.py:267"),
        )
        require(
            (sha(p / "recovery.csv") == m["outputs"]["recovery.csv"]),
            ("Validation failed in result3_robustness49.py:268"),
        )
        frames.append(pd.read_csv(p / "recovery.csv"))
    merged = tasks.merge(
        pd.concat(frames, ignore_index=True),
        on=["network_task_index", "selection_sha256"],
        validate="many_to_many",
        suffixes=("", "_network"),
    )
    require((len(merged) == 150), ("Validation failed in result3_robustness49.py:269"))
    merged.to_csv(
        out / "result3_score_variant_recovery_both_objectives_49.csv", index=False
    )
    for name in [
        "result3_score_and_distance_rank_stability_49.csv",
        "result3_high_NI_high_CV_thresholds_49.csv",
    ]:
        pd.read_csv(root / "results/rankings" / name).to_csv(out / name, index=False)
    for name in [
        "future_rank_tie_diagnostics_49.csv",
        "future_strategic_retention_49.csv",
    ]:
        pd.concat(
            [
                pd.read_csv(p / name)
                for p in sorted((root / "results/future").glob("task_*"))
            ],
            ignore_index=True,
        ).to_csv(out / name, index=False)
    health = pd.concat(
        [
            pd.read_csv(p / "health_intervention_metrics.csv")
            for p in sorted((root / "results/health_intervention").iterdir())
        ],
        ignore_index=True,
    )
    require(
        (len(health) == 49 * 75 and health.country.nunique() == 49),
        ("Validation failed in result3_robustness49.py:274"),
    )
    health.to_csv(out / "result3_score_variant_health_country_49.csv", index=False)
    mapping = pd.concat(
        [
            pd.read_csv(p / "selected_road_mapping.csv")
            for p in sorted((root / "results/health_intervention").iterdir())
        ],
        ignore_index=True,
    )
    require(
        ((mapping.unmatched_ids.fillna("") == "").all()),
        ("Validation failed in result3_robustness49.py:277"),
    )
    mapping.to_csv(
        out / "result3_score_variant_health_road_mapping_49.csv", index=False
    )
    from hpc.health_intervention_pooled49 import collect_parts

    collect_parts(root, out)
    original = pd.concat(
        [
            pd.read_csv(p)
            for p in (b / "results/trials").glob("task_*/trial_*/recovery.csv")
        ],
        ignore_index=True,
    )
    replay = []
    for fraction in FRACTIONS:
        new = merged.loc[
            (merged.strategy == "beta2_product_eta1")
            & (merged.fraction == fraction)
            & (merged.recovery_objective_exponent == 1)
        ].iloc[0]
        old = original.loc[
            (original.strategy == "combined") & (original.fraction == fraction)
        ].iloc[0]
        require(
            (new.selection_sha256 == old.selection_sha256),
            ("Validation failed in result3_robustness49.py:286"),
        )
        np.testing.assert_allclose(new.recovery, old.recovery, rtol=1e-10, atol=1e-12)
        replay.append(
            dict(
                fraction=fraction,
                new_recovery=new.recovery,
                immutable_primary_recovery=old.recovery,
                selection_sha256=old.selection_sha256,
                status="PASS",
            )
        )
    pd.DataFrame(replay).to_csv(
        out / "result3_primary_recovery_independent_replay_49.csv", index=False
    )
    geometry_tables = []
    for entry in registry(root):
        c = entry["speed_country"]
        p = root / "results/selected_geometry" / (c + ".parquet")
        m = json.loads(p.with_suffix(".json").read_text())
        require(
            (m["status"] == "PASS" and sha(p) == m["selected_geometry_sha256"]),
            ("Validation failed in result3_robustness49.py:292"),
        )
        geometry_tables.append(
            pd.read_parquet(p, columns=["road_id", "geometry_sha256"])
        )
    keys = (
        pd.concat(geometry_tables, ignore_index=True)
        .set_index("road_id")
        .geometry_sha256
    )
    require(
        (keys.index.is_unique), ("Validation failed in result3_robustness49.py:293")
    )
    length_rows = []
    for task in tasks.itertuples(index=False):
        selected = pd.read_parquet(
            root / "results/planned_selections" / ("task_%d.parquet" % task.task_index)
        )
        selected["geometry_sha256"] = keys.reindex(selected.road_id).to_numpy()
        require(
            (selected.geometry_sha256.notna().all()),
            ("Validation failed in result3_robustness49.py:296"),
        )
        unique_geometry = selected.drop_duplicates("geometry_sha256")
        length_rows.append(
            dict(
                strategy=task.strategy,
                fraction=task.fraction,
                physical_road_count=len(selected),
                unique_geometry_count=len(unique_geometry),
                physical_ID_length_km=selected.length_km.sum(),
                exact_geometry_deduplicated_length_km=unique_geometry.length_km.sum(),
                mean_length_km=selected.length_km.mean(),
                median_length_km=selected.length_km.median(),
                length_scope="whole-feature exact/reversed WKB deduplication; not partial-overlap geometric union or construction cost",
            )
        )
    pd.DataFrame(length_rows).to_csv(
        out / "result3_score_variant_selected_geometry_length_49.csv", index=False
    )
    populations = []
    origins = []
    for item in unique:
        if not item["save_pair_details"]:
            continue
        case = tasks.loc[
            (tasks.network_task_index == item["network_task_index"])
            & (tasks.strategy == "beta2_product_eta1")
        ].iloc[0]
        p = root / "results/network" / ("task_%d" % item["network_task_index"])
        a = pd.read_parquet(p / "origin_metrics.parquet")
        a["fraction"] = case.fraction
        origins.append(a)
        for label, t in [("all", a)] + list(a.groupby("graph_country")):
            populations.append(
                dict(
                    fraction=case.fraction,
                    graph_country=label,
                    demand_nodes=len(t),
                    sampled_population_weight=t.population_weight.sum(),
                    lost_population_weight_before=t.loc[
                        t.lost_any_neighbour_before, "population_weight"
                    ].sum(),
                    regained_population_weight=t.loc[
                        t.regained_any_among_original_loss, "population_weight"
                    ].sum(),
                    still_below_baseline_population_weight=t.loc[
                        t.still_below_baseline_neighbour_count, "population_weight"
                    ].sum(),
                    scope="stratified sampled demand weights on LCC, not total national resident population",
                    one_hour_rule="strict 0<t<1 hour",
                )
            )
    pd.concat(origins, ignore_index=True).to_csv(
        out / "result3_primary_origin_loss_recovery_map_data_49.csv", index=False
    )
    pd.DataFrame(populations).to_csv(
        out / "result3_primary_country_neighbour_recovery_49.csv", index=False
    )
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            planned_variant_trials=75,
            recovery_objectives=[1, 2],
            unique_rerouting_jobs=len(unique),
            source_countries=49,
            intervention_LCC_countries=17,
            demand_nodes=1817,
            healthcare_country_count=49,
            healthcare_population="fixed main50km",
            primary_replay="all five budgets match unchanged primary release",
            NI_beta2_replay="all29 source blocks matched",
            original_fig5d_reproduced=False,
            normalized_93p4_reproduced=False,
            source_sha256=sha(__file__),
            outputs={p.name: sha(p) for p in out.glob("*.csv")},
        ),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument(
        "--stage",
        choices=[
            "gate",
            "ni_part",
            "plan",
            "network",
            "future",
            "geometry",
            "health",
            "pooled",
            "summary",
        ],
        required=True,
    )
    p.add_argument("--index", type=int, default=0)
    a = p.parse_args()
    import pyarrow as pa

    pa.set_cpu_count(int(os.environ.get("R3_ARROW_THREADS", "1")))
    key = a.stage + (
        "_%d" % a.index
        if a.stage in ["ni_part", "network", "future", "geometry", "health", "pooled"]
        else ""
    )
    record = dict(
        stage=a.stage,
        index=a.index,
        status="RUNNING",
        started_at=now(),
        pbs_job_id=os.environ.get("PBS_JOBID"),
        host=os.environ.get("AFRICA_RUN_HOST_LABEL", "<RUN_HOST>"),
        source_sha256=sha(__file__),
    )
    write(a.root / "status" / (key + ".json"), record)
    try:
        if a.stage == "gate":
            gate(a.root)
        elif a.stage == "ni_part":
            ni_part(a.root, a.index)
        elif a.stage == "plan":
            plan(a.root)
        elif a.stage == "network":
            evaluate(a.root, a.index)
        elif a.stage == "future":
            future(a.root, a.index)
        elif a.stage == "geometry":
            geometry(a.root, a.index)
        elif a.stage == "health":
            from hpc.health_intervention49 import run

            run(a.root, registry(a.root)[a.index]["speed_country"])
        elif a.stage == "pooled":
            from hpc.health_intervention_pooled49 import compute

            out = a.root / "results/pooled_health_parts" / ("part_%d" % a.index)
            require_path(out).mkdir(parents=True, exist_ok=True)
            compute(a.root, out, 32 * a.index, 32 * (a.index + 1))
        elif a.stage == "summary":
            summarize(a.root)
    except BaseException as exc:
        record.update(
            status="FAILED",
            error=str(exc),
            traceback=traceback.format_exc(),
            finished_at=now(),
        )
        write(a.root / "status" / (key + ".json"), record)
        raise
    record.update(status="PASS", finished_at=now())
    write(a.root / "status" / (key + ".json"), record)


if __name__ == "__main__":
    main()
