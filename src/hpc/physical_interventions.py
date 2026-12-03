"""Physical-road C10--C13 computations; hours, km, population-weighted city OD.

CLI stages separate expensive baseline scoring from independent restoration runs.
Selected physical road IDs are persisted, including random replicates. Empirical
quantiles describe the replicate distribution, not confidence intervals of a mean.
"""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import pandas as pd


def read_table(path):
    path = Path(path)
    return pd.read_parquet(path) if path.suffix == ".parquet" else pd.read_csv(path)


def file_sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def validate(roads, cities):
    required = {"road_id", "u", "v", "w0", "w1", "length_km"}
    if not required <= set(roads):
        raise ValueError(f"Missing road fields: {required - set(roads)}")
    if roads.road_id.isna().any() or roads.road_id.duplicated().any():
        raise ValueError("Missing/duplicate physical road_id")
    if not np.isfinite(roads[["w0", "w1", "length_km"]].to_numpy(float)).all():
        raise ValueError("Nonfinite road weight/length")
    synthetic = (
        roads["synthetic"].fillna(False).astype(bool)
        if "synthetic" in roads
        else pd.Series(False, index=roads.index)
    )
    values = roads[["w0", "w1", "length_km"]]
    if (
        (values.loc[~synthetic] <= 0).any().any()
        or (values.loc[synthetic] < 0).any().any()
        or (roads.u == roads.v).any()
    ):
        raise ValueError(
            "Nonpositive physical road weight/length, negative synthetic weight/length or self-loop"
        )
    if not {"node", "population"} <= set(cities) or len(cities) < 2:
        raise ValueError("At least two city nodes/populations required")
    if (
        not np.isfinite(cities.population.to_numpy(float)).all()
        or (cities.population <= 0).any()
    ):
        raise ValueError("City populations must be finite positive")
    if not set(cities.node) <= (set(roads.u) | set(roads.v)):
        raise ValueError("City nodes absent from road inventory")


def projection(roads, weight):
    """Minimum weight per endpoint pair; deterministic physical ID tie break."""
    frame = roads.copy()
    # Graph node identifiers must use a consistent type in the input schema.
    frame["a"] = [min(u, v) for u, v in zip(frame.u, frame.v)]
    frame["b"] = [max(u, v) for u, v in zip(frame.u, frame.v)]
    return frame.sort_values([weight, "road_id"], kind="stable").drop_duplicates(
        ["a", "b"]
    )


def graph(roads, weight):
    import igraph as ig

    projected = projection(roads, weight)
    nodes = sorted(set(roads.u) | set(roads.v))
    index = {node: i for i, node in enumerate(nodes)}
    g = ig.Graph(
        n=len(nodes),
        edges=[(index[u], index[v]) for u, v in zip(projected.u, projected.v)],
        directed=False,
    )
    g.es["weight"] = projected[weight].astype(float).tolist()
    g.es["road_id"] = projected.road_id.tolist()
    return g, index


def accessibility(g, index, cities):
    city_nodes = [index[n] for n in cities.node]
    # Keep distinct city populations even when cities share a snapped node.
    unique_nodes = list(dict.fromkeys(city_nodes))
    position = {node: i for i, node in enumerate(unique_nodes)}
    order = [position[node] for node in city_nodes]
    unique_distances = np.asarray(
        g.distances(source=unique_nodes, target=unique_nodes, weights="weight")
    )
    distances = unique_distances[np.ix_(order, order)]
    i, j = np.triu_indices(len(cities), 1)
    times = distances[i, j]
    valid = np.isfinite(times) & (times > 0) & (times < 1e8)
    pops = cities.population.to_numpy(float)
    return (
        float(np.sum(pops[i[valid]] * pops[j[valid]] / times[valid])),
        distances,
        int(valid.sum()),
    )


def score(roads, cities):
    validate(roads, cities)
    g, index = graph(roads, "w0")
    a0, distances, n_od = accessibility(g, index, cities)
    g1, index1 = graph(roads, "w1")
    a1, _, _ = accessibility(g1, index1, cities)
    ni = dict.fromkeys(roads.road_id, 0.0)
    nodes = [index[n] for n in cities.node]
    populations = cities.population.to_numpy(float)
    for i, node in enumerate(nodes[:-1]):
        print(f"NI_SOURCE {i+1}/{len(nodes)-1}", flush=True)
        paths = g.get_shortest_paths(
            node, to=nodes[i + 1 :], weights="weight", output="epath"
        )
        for j, path in enumerate(paths, i + 1):
            t = distances[i, j]
            if not (np.isfinite(t) and 0 < t < 1e8):
                continue
            value = populations[i] * populations[j] / t**2
            for edge in path:
                ni[g.es[edge]["road_id"]] += value
    out = roads.copy()
    out["NI"] = out.road_id.map(ni)
    synthetic = (
        out["synthetic"].fillna(False).astype(bool)
        if "synthetic" in out
        else pd.Series(False, index=out.index)
    )
    ratio = np.divide(
        out.w1.to_numpy(float),
        out.w0.to_numpy(float),
        out=np.ones(len(out)),
        where=out.w0.to_numpy(float) > 0,
    )
    out["CV"] = np.where(synthetic, 0.0, np.maximum(ratio - 1, 0))
    out["combined"] = (out.NI / out.NI.max() if out.NI.max() > 0 else out.NI) * (
        out.CV / out.CV.max() if out.CV.max() > 0 else out.CV
    )
    out["candidate"] = (out.CV > 0.02) & ~synthetic
    return out, {
        "A_normal": a0,
        "A_extreme": a1,
        "recovery_denominator": a0 - a1,
        "n_valid_od": n_od,
        "candidate_definition": "physical-road CV > 0.02, historical climate-affected pool; synthetic links excluded",
        "NI_definition": "sum baseline city population products / baseline hours squared over one baseline shortest path; alpha=2 as original compute_gravity_bc",
        "accessibility_definition": "sum city population products / hours; alpha=1 as original compute_accessibility default",
        "tie_policy": "parallel minimum weight ties: ascending road_id; equal shortest routes: igraph deterministic graph order",
    }


def select_roads(scored, strategy, fraction, seed=0):
    pool = scored.loc[scored.candidate.astype(bool)].sort_values(
        "road_id", kind="stable"
    )
    n = int(round(float(fraction) * len(pool)))
    if not 0 <= fraction <= 1:
        raise ValueError("Fraction outside [0,1]")
    if strategy == "random":
        return pool.iloc[
            np.random.default_rng(seed).choice(len(pool), n, replace=False)
        ].road_id.tolist()
    column = {"combined": "combined", "NI": "NI", "CV": "CV"}[strategy]
    return (
        pool.sort_values([column, "road_id"], ascending=[False, True], kind="stable")
        .head(n)
        .road_id.tolist()
    )


def evaluate(scored, cities, baseline, strategy, fraction, seed=0):
    from hpc.intervention_gate import summarize_selected_road_lengths

    validate(scored, cities)
    selected = select_roads(scored, strategy, fraction, seed)
    changed = scored.copy()
    changed["restored"] = np.where(
        changed.road_id.isin(selected), changed.w0, changed.w1
    )
    g, index = graph(changed, "restored")
    value, _, n_valid = accessibility(g, index, cities)
    denom = baseline["recovery_denominator"]
    record = {
        "strategy": strategy,
        "fraction": fraction,
        "seed": seed,
        "A_restored": value,
        "A_normal": baseline["A_normal"],
        "A_extreme": baseline["A_extreme"],
        "recovery_numerator": value - baseline["A_extreme"],
        "recovery_denominator": denom,
        "recovery": (value - baseline["A_extreme"]) / denom if denom > 1e-12 else None,
        "n_valid_od": n_valid,
        "n_candidates": int(scored.candidate.sum()),
        **summarize_selected_road_lengths(scored, selected),
    }
    total = float(scored.loc[scored.candidate, "length_km"].sum())
    record["candidate_length_fraction"] = (
        record["total_length_km"] / total if total else None
    )
    record["selection_sha256"] = hashlib.sha256(
        "\n".join(sorted(selected)).encode()
    ).hexdigest()
    return record, selected


def prepare_evaluation(scored, cities):
    """Read/project once per batch; subsequent physical restorations touch few pairs."""
    validate(scored, cities)
    pool = scored.loc[scored.candidate.astype(bool)].sort_values(
        "road_id", kind="stable"
    )
    if (pool.w0 >= pool.w1).any():
        raise ValueError("Incremental restoration requires affected candidates w0 < w1")
    g, index = graph(scored, "w1")
    return {
        "pool": pool,
        "indexed_pool": pool.set_index("road_id"),
        "graph": g,
        "index": index,
        "ranked": {
            strategy: pool.sort_values(
                [column, "road_id"], ascending=[False, True], kind="stable"
            ).road_id.tolist()
            for strategy, column in (
                ("combined", "combined"),
                ("NI", "NI"),
                ("CV", "CV"),
            )
        },
    }


def evaluate_cached(cache, cities, baseline, strategy, fraction, seed=0):
    """Exact local weight updates: min(original pair stress, selected-road normal)."""
    if not 0 <= fraction <= 1:
        raise ValueError("Fraction outside [0,1]")
    pool, lookup, g, index = (
        cache["pool"],
        cache["indexed_pool"],
        cache["graph"],
        cache["index"],
    )
    n = int(round(fraction * len(pool)))
    selected = (
        pool.iloc[
            np.random.default_rng(seed).choice(len(pool), n, replace=False)
        ].road_id.tolist()
        if strategy == "random"
        else cache["ranked"][strategy][:n]
    )
    selected_rows = lookup.loc[selected]
    pair_restoration = {}
    for row in selected_rows.itertuples():
        a, b = sorted((index[row.u], index[row.v]))
        pair_restoration[(a, b)] = min(
            pair_restoration.get((a, b), float("inf")), float(row.w0)
        )
    pairs = list(pair_restoration)
    eids = g.get_eids(pairs=pairs, directed=False, error=True) if pairs else []
    original = g.es[eids]["weight"] if eids else []
    modified = [
        min(value, pair_restoration[pair]) for value, pair in zip(original, pairs)
    ]
    try:
        if eids:
            g.es[eids]["weight"] = modified
        value, _, n_valid = accessibility(g, index, cities)
    finally:
        if eids:
            g.es[eids]["weight"] = original
    lengths = selected_rows.length_km
    denom = baseline["recovery_denominator"]
    total = float(pool.length_km.sum())
    rec = {
        "strategy": strategy,
        "fraction": fraction,
        "seed": seed,
        "A_restored": value,
        "A_normal": baseline["A_normal"],
        "A_extreme": baseline["A_extreme"],
        "recovery_numerator": value - baseline["A_extreme"],
        "recovery_denominator": denom,
        "recovery": (value - baseline["A_extreme"]) / denom if denom > 1e-12 else None,
        "n_valid_od": n_valid,
        "n_candidates": len(pool),
        "n_roads": n,
        "total_length_km": float(lengths.sum()),
        "mean_length_km": float(lengths.mean()) if n else 0.0,
        "median_length_km": float(lengths.median()) if n else 0.0,
        "candidate_length_fraction": float(lengths.sum()) / total if total else None,
        "selection_sha256": hashlib.sha256(
            "\n".join(sorted(selected)).encode()
        ).hexdigest(),
    }
    return rec, selected


def future_comparison(baseline, future, top_fraction=0.001):
    """Fixed NI; exact common physical-road inventory; average ranks for ties."""
    if baseline.road_id.duplicated().any() or future.road_id.duplicated().any():
        raise ValueError("Duplicate future physical road IDs")
    if set(baseline.road_id) != set(future.road_id):
        raise ValueError("Future inventory differs from baseline")
    reference = baseline[["road_id", "NI", "candidate", "w0", "w1"]].copy()
    reference["baseline_combined"] = reference.NI * np.maximum(
        reference.w1 / reference.w0 - 1, 0
    )
    merged = reference.drop(columns=["w0", "w1"]).merge(
        future[["road_id", "w0", "w1"]], on="road_id", validate="one_to_one"
    )
    merged = merged.loc[merged.candidate].copy()
    merged["future_CV"] = np.maximum(merged.w1 / merged.w0 - 1, 0)
    merged["future_combined"] = merged.NI * merged.future_CV
    ni_rank = merged.NI.rank(method="average", ascending=False)
    future_rank = merged.future_combined.rank(method="average", ascending=False)
    k = max(1, int(round(len(merged) * top_fraction))) if len(merged) else 0
    first = set(
        merged.sort_values(["NI", "road_id"], ascending=[False, True]).head(k).road_id
    )
    second = set(
        merged.sort_values(["future_combined", "road_id"], ascending=[False, True])
        .head(k)
        .road_id
    )
    reference_top = set(
        merged.sort_values(["baseline_combined", "road_id"], ascending=[False, True])
        .head(k)
        .road_id
    )
    corr = ni_rank.corr(future_rank) if len(merged) > 1 else None
    persistence = (
        merged.baseline_combined.rank(method="average").corr(
            merged.future_combined.rank(method="average")
        )
        if len(merged) > 1
        else None
    )
    base_cv = (
        baseline.set_index("road_id").loc[merged.road_id, "CV"].to_numpy()
        if "CV" in baseline
        else None
    )
    cv_corr = (
        pd.Series(base_cv).rank().corr(merged.future_CV.reset_index(drop=True).rank())
        if base_cv is not None and len(merged) > 1
        else None
    )
    return {
        "n_common_candidates": len(merged),
        "top_k": k,
        "spearman_NI_vs_future_combined": None if pd.isna(corr) else float(corr),
        "top_k_overlap_fraction": len(first & second) / k if k else None,
        "jaccard_NI_vs_future_combined": (
            len(first & second) / len(first | second) if first | second else None
        ),
        "spearman_baseline_vs_future_combined": (
            None if pd.isna(persistence) else float(persistence)
        ),
        "baseline_vs_future_top_k_overlap_fraction": (
            len(reference_top & second) / k if k else None
        ),
        "jaccard_baseline_vs_future_combined": (
            len(reference_top & second) / len(reference_top | second)
            if reference_top | second
            else None
        ),
        "spearman_baseline_vs_future_CV": None if pd.isna(cv_corr) else float(cv_corr),
        "unmatched_candidate_count": 0,
        "NI_fixed": True,
        "correlation_ties": "average ranks",
        "top_k_ties": "ascending road_id",
    }, merged


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "stage",
        choices=["score", "evaluate", "evaluate-batch", "future", "summarize", "tasks"],
    )
    p.add_argument("--roads", type=Path)
    p.add_argument("--cities", type=Path)
    p.add_argument("--baseline", type=Path)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument(
        "--strategy", choices=["NI", "CV", "combined", "random"], default="combined"
    )
    p.add_argument("--fraction", type=float, default=0.001)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--records", type=Path, nargs="*")
    p.add_argument("--random-repetitions", type=int, default=100)
    p.add_argument("--task-table", type=Path)
    p.add_argument("--task-index", type=int)
    p.add_argument("--seeds-per-task", type=int, default=10)
    args = p.parse_args()
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    if args.stage == "tasks":
        if args.random_repetitions < 1:
            raise ValueError("Positive repetition count required")
        lines = []
        for fraction in (0.001, 0.01):
            lines.extend(
                f"{strategy} {fraction} 0 1" for strategy in ("combined", "NI", "CV")
            )
            lines.extend(
                f"random {fraction} {seed} {min(args.seeds_per_task, args.random_repetitions-seed)}"
                for seed in range(0, args.random_repetitions, args.seeds_per_task)
            )
        (args.output / "intervention_tasks.txt").write_text("\n".join(lines) + "\n")
        return
    if args.stage == "score":
        roads, meta = score(read_table(args.roads), read_table(args.cities))
        roads.to_parquet(
            args.output / "physical_road_scores.parquet",
            index=False,
            compression="zstd",
        )
        (args.output / "baseline.json").write_text(json.dumps(meta, indent=2) + "\n")
    elif args.stage == "evaluate":
        record, selected = evaluate(
            read_table(args.roads),
            read_table(args.cities),
            json.loads(args.baseline.read_text()),
            args.strategy,
            args.fraction,
            args.seed,
        )
        pd.DataFrame([record]).to_csv(args.output / "recovery.csv", index=False)
        pd.DataFrame({"road_id": selected}).to_parquet(
            args.output / "selected_physical_roads.parquet",
            index=False,
            compression="zstd",
        )
    elif args.stage == "evaluate-batch":
        strategy, fraction, first_seed, count = (
            args.task_table.read_text().splitlines()[args.task_index].split()
        )
        scored, cities = read_table(args.roads), read_table(args.cities)
        baseline = json.loads(args.baseline.read_text())
        cache = prepare_evaluation(scored, cities)
        for seed in range(int(first_seed), int(first_seed) + int(count)):
            record, selected = evaluate_cached(
                cache, cities, baseline, strategy, float(fraction), seed
            )
            folder = args.output / f"trial_{seed}"
            require_path(folder).mkdir(parents=True, exist_ok=True)
            pd.DataFrame([record]).to_csv(folder / "recovery.csv", index=False)
            pd.DataFrame({"road_id": selected}).to_parquet(
                folder / "selected_physical_roads.parquet",
                index=False,
                compression="zstd",
            )
    elif args.stage == "future":
        record, scores = future_comparison(
            read_table(args.baseline), read_table(args.roads), args.fraction
        )
        (args.output / "future_ranking.json").write_text(
            json.dumps(record, indent=2) + "\n"
        )
        scores.to_parquet(
            args.output / "future_ranking.parquet", index=False, compression="zstd"
        )
    else:
        records = pd.concat(
            [pd.read_csv(path) for path in args.records], ignore_index=True
        )
        records.to_csv(args.output / "all_recovery_trials.csv", index=False)
        random = records.loc[records.strategy == "random"]
        summary = random.groupby("fraction").recovery.agg(
            n="count",
            mean="mean",
            median="median",
            sd="std",
            empirical_p025=lambda x: x.quantile(0.025),
            empirical_p975=lambda x: x.quantile(0.975),
        )
        summary.to_csv(args.output / "random_empirical_distribution_not_mean_CI.csv")
    inputs = {
        name: {"path": str(path), "sha256": file_sha256(path)}
        for name, path in (
            ("roads", args.roads),
            ("cities", args.cities),
            ("baseline", args.baseline),
        )
        if path
    }
    outputs = {
        str(path.relative_to(args.output)): file_sha256(path)
        for path in args.output.rglob("*")
        if path.is_file() and path.name != "provenance.json"
    }
    (args.output / "provenance.json").write_text(
        json.dumps(
            {
                "stage": args.stage,
                "source_sha256": file_sha256(__file__),
                "inputs": inputs,
                "outputs": outputs,
                "length_definition": "sum of selected unique physical road_id segment lengths; no claim of geometric union or investment cost",
                "random_interval": "empirical replicate quantiles, not confidence interval of mean",
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
