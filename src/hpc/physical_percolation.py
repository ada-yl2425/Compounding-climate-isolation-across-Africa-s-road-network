"""Multiplicity-aware physical-road bridges and 50-step climate percolation.

Synthetic cross-border connectors remain available and are excluded from the
physical removal denominator. Parallel roads disconnect their endpoint pair
only after the final physical road on that pair has been removed.
"""

from __future__ import annotations

from recalc.paths import require_path

import argparse
from collections import Counter
import json
from pathlib import Path

import numpy as np
import pandas as pd

from hpc.physical_interventions import file_sha256, read_table


def _prepare(roads):
    required = {"road_id", "u", "v", "w0", "w1", "length_km", "p_block"}
    if not required <= set(roads):
        raise ValueError(f"Missing percolation fields: {required-set(roads)}")
    if roads.road_id.isna().any() or roads.road_id.duplicated().any():
        raise ValueError("Physical IDs must be present and unique")
    r = roads.copy().reset_index(drop=True)
    if (r.u == r.v).any() or not np.isfinite(
        r[["w0", "w1", "length_km", "p_block"]].to_numpy(float)
    ).all():
        raise ValueError("Self-loop or nonfinite input")
    r["synthetic"] = (
        r["synthetic"].fillna(False).astype(bool) if "synthetic" in r else False
    )
    values = r[["w0", "w1", "length_km"]]
    if (
        (values.loc[~r.synthetic] <= 0).any().any()
        or (values.loc[r.synthetic] < 0).any().any()
        or not r.p_block.between(0, 1).all()
    ):
        raise ValueError(
            "Nonpositive physical/negative synthetic weight or invalid passability probability"
        )
    r["a"] = [min(u, v) for u, v in zip(r.u, r.v)]
    r["b"] = [max(u, v) for u, v in zip(r.u, r.v)]
    return r


def physical_bridges(roads):
    """igraph multigraph bridges correspond to actual physical edge IDs."""
    import igraph as ig

    r = _prepare(roads)
    nodes = sorted(set(r.u) | set(r.v))
    index = {node: i for i, node in enumerate(nodes)}
    g = ig.Graph(
        n=len(nodes),
        edges=[(index[u], index[v]) for u, v in zip(r.u, r.v)],
        directed=False,
    )
    bridge_indices = g.bridges()
    result = r.iloc[bridge_indices].copy()
    return result.loc[~result.synthetic, ["road_id", "u", "v", "length_km"]]


def sampled_efficiency(g, sources, chunk_size=8):
    """Fixed origins, all original destination nodes; no LCC/sample-induced graph.

    Unreachable and self distances contribute zero; normalization is k*(N-1).
    Unit is inverse hops, preserving the old unweighted efficiency intention.
    """
    n = g.vcount()
    if n < 2 or not sources:
        return 0.0
    total = 0.0
    for start in range(0, len(sources), chunk_size):
        d = np.asarray(
            g.distances(source=sources[start : start + chunk_size]), dtype=float
        )
        reciprocal = np.zeros_like(d)
        np.divide(1.0, d, out=reciprocal, where=np.isfinite(d) & (d > 0))
        total += float(reciprocal.sum())
    return total / (len(sources) * (n - 1))


def run_percolation(roads, steps=50, sample_size=200):
    import igraph as ig

    r = _prepare(roads)
    pool = r.loc[~r.synthetic].copy()
    if pool.empty:
        raise ValueError("No physical roads to remove")
    if "delta_V_pct" in pool:
        delta = pool.delta_V_pct.astype(float).abs()
        if not np.isfinite(delta).all():
            raise ValueError("Invalid speed reduction")
    else:
        delta = (100 * (pool.w0 / pool.w1 - 1)).abs()
    max_delta = float(delta.max())
    pool["stress_score"] = 0.6 * pool.p_block + 0.4 * delta / (
        max_delta if max_delta else 1.0
    )
    order = pool.sort_values(
        ["stress_score", "road_id"], ascending=[False, True], kind="stable"
    )
    nodes = sorted(set(r.u) | set(r.v))
    index = {node: i for i, node in enumerate(nodes)}
    counts = Counter(zip(r.a, r.b))
    pairs = sorted(counts)
    g = ig.Graph(
        n=len(nodes), edges=[(index[u], index[v]) for u, v in pairs], directed=False
    )
    sources = np.linspace(
        0, len(nodes) - 1, min(sample_size, len(nodes)), dtype=int
    ).tolist()
    samples = pd.DataFrame(
        {"node": [nodes[i] for i in sources], "igraph_index": sources}
    )
    removal_counts = np.floor(np.linspace(0, len(order), steps + 1)).astype(int)
    order_rows = list(order.itertuples(index=False))
    previous = 0
    records = []
    for step, removed in enumerate(removal_counts):
        deleted_pairs = []
        for row in order_rows[previous:removed]:
            pair = (row.a, row.b)
            counts[pair] -= 1
            if counts[pair] == 0:
                deleted_pairs.append((index[row.a], index[row.b]))
        if deleted_pairs:
            g.delete_edges(deleted_pairs)
        components = g.connected_components()
        giant = max(components.sizes(), default=0)
        records.append(
            {
                "step": step,
                "n_removed_physical_roads": int(removed),
                "q": float(removed / len(order)),
                "n_remaining_route_pairs": g.ecount(),
                "largest_component_nodes": giant,
                "S": giant / len(nodes),
                "E": sampled_efficiency(g, sources),
            }
        )
        previous = removed
        print(
            f"PERCOLATION step={step}/{steps} removed={removed} pairs={g.ecount()}",
            flush=True,
        )
    curve = pd.DataFrame(records)
    e0 = float(curve.E.iloc[0])
    curve["efficiency_loss_fraction"] = 1 - curve.E / e0 if e0 > 0 else np.nan
    curve["linear_road_loss_reference"] = curve.q
    curve["amplification_gap"] = curve.efficiency_loss_fraction - curve.q
    transition = int(np.argmin(np.diff(curve.S)))
    qc = float(curve.q.iloc[transition])
    drop = float(curve.efficiency_loss_fraction.iloc[transition]) if e0 else None
    meta = {
        "n_nodes_fixed": len(nodes),
        "n_physical_removal_pool": len(pool),
        "n_synthetic_protected": int(r.synthetic.sum()),
        "steps": steps,
        "n_efficiency_origins": len(sources),
        "efficiency_definition": "sum inverse full-graph hop distances / (fixed origin count * (original N-1)); self/unreachable=0",
        "source_selection": "equally spaced indices in sorted original node IDs, fixed across removal",
        "stress_order": "0.6*p_block + 0.4*abs(delta_V_pct)/max(abs(delta_V_pct)); descending then road_id",
        "q_definition": "removed physical roads / original non-synthetic physical road count",
        "q_c": qc,
        "q_c_definition": "left endpoint of largest discrete drop in S, as legacy",
        "S_at_qc": float(curve.S.iloc[transition]),
        "E_drop_at_qc": drop,
        "amplification_at_qc": drop / qc if qc > 0 and drop is not None else None,
        "normalized_amplification_gap": None,
        "gap_definition_status": "unresolved: no normalization/integral formula located in legacy code; no normalized gap computed",
        "legacy_correction": "physical multiplicity preserved; fixed sources with paths through all nodes instead of induced first-200 LCC subgraph; exact removal q and final removal all roads; isolates counted in S",
    }
    return (
        curve,
        meta,
        order[["road_id", "stress_score", "a", "b", "length_km"]],
        samples,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--roads", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--steps", type=int, default=50)
    parser.add_argument("--sample-size", type=int, default=200)
    parser.add_argument(
        "--scope",
        required=True,
        help="Explicit local/city network identity; do not substitute a continental graph for city analysis",
    )
    args = parser.parse_args()
    if args.steps < 1 or args.sample_size < 1:
        raise ValueError("Positive steps/sample-size required")
    roads = read_table(args.roads)
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    bridges = physical_bridges(roads)
    bridges.to_parquet(
        args.output / "physical_bridges.parquet", index=False, compression="zstd"
    )
    curve, meta, order, samples = run_percolation(roads, args.steps, args.sample_size)
    curve.to_csv(args.output / "physical_percolation_curve.csv", index=False)
    order.to_parquet(
        args.output / "physical_removal_order.parquet", index=False, compression="zstd"
    )
    samples.to_parquet(
        args.output / "fixed_efficiency_origins.parquet",
        index=False,
        compression="zstd",
    )
    meta["n_physical_bridges"] = len(bridges)
    meta["scope"] = args.scope
    meta["input_sha256"] = file_sha256(args.roads)
    meta["source_sha256"] = file_sha256(__file__)
    meta["output_sha256"] = {
        p.name: file_sha256(p)
        for p in args.output.iterdir()
        if p.is_file() and p.name != "percolation_summary.json"
    }
    (args.output / "percolation_summary.json").write_text(
        json.dumps(meta, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
