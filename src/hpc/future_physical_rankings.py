"""Join future speeds by exact source physical road ID, holding NI/topology fixed."""

from __future__ import annotations

from recalc.paths import require_path

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from hpc.physical_interventions import file_sha256, future_comparison


def future_weights(baseline, speed_root, registry, scenario):
    if not {"speed_source", "country", "synthetic", "length_km"} <= set(baseline):
        raise ValueError(
            "Baseline must retain speed_source, country, synthetic and length_km"
        )
    if baseline.road_id.duplicated().any():
        raise ValueError("Duplicate baseline physical road IDs")
    future = baseline[["road_id", "w0", "w1"]].set_index("road_id")
    sources = []
    for entry in registry.itertuples(index=False):
        rows = baseline.loc[
            (baseline.country == entry.speed_country)
            & (baseline.speed_source == "terrain_climate_speed")
            & ~baseline.synthetic
        ]
        if rows.empty:
            continue
        path = Path(speed_root) / entry.archive_country / scenario / "speed.parquet"
        speed = pd.read_parquet(path, columns=["road_id", "V_normal", "V_extreme"])
        if speed.road_id.duplicated().any():
            raise ValueError(f"Duplicate future IDs: {path}")
        matched = speed.set_index("road_id").reindex(rows.road_id)
        velocities = matched[["V_normal", "V_extreme"]].to_numpy(float)
        if not np.isfinite(velocities).all() or (velocities <= 0).any():
            raise ValueError(
                f"Missing/nonpositive future speed for baseline physical roads: {path}"
            )
        lengths = rows.length_km.to_numpy(float)
        future.loc[rows.road_id, "w0"] = lengths / velocities[:, 0]
        future.loc[rows.road_id, "w1"] = lengths / velocities[:, 1]
        sources.append(
            {
                "country": entry.speed_country,
                "scenario": scenario,
                "path": str(path),
                "sha256": file_sha256(path),
                "n_matched_baseline_roads": len(rows),
            }
        )
    expected = int(
        ((baseline.speed_source == "terrain_climate_speed") & ~baseline.synthetic).sum()
    )
    if sum(s["n_matched_baseline_roads"] for s in sources) != expected:
        raise ValueError(
            "Country registry did not cover every climate-modeled baseline physical road"
        )
    return future.reset_index(), sources


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--speed-root", type=Path, required=True)
    parser.add_argument("--registry", type=Path, required=True)
    parser.add_argument("--climate-registry", type=Path, required=True)
    parser.add_argument("--scenario-index", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--top-fractions", type=float, nargs="+", default=[0.001, 0.01])
    args = parser.parse_args()
    scenarios = [
        s["label"]
        for s in json.loads(args.climate_registry.read_text())["scenarios"]
        if s["label"] != "baseline"
    ]
    scenario = scenarios[args.scenario_index]
    baseline = pd.read_parquet(args.baseline)
    future, sources = future_weights(
        baseline, args.speed_root, pd.read_csv(args.registry), scenario
    )
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    stats = []
    for fraction in args.top_fractions:
        meta, scores = future_comparison(baseline, future, fraction)
        meta.update(scenario=scenario, top_fraction=fraction)
        stats.append(meta)
        if fraction == args.top_fractions[0]:
            scores.to_parquet(
                args.output / "future_physical_scores.parquet",
                index=False,
                compression="zstd",
            )
    pd.DataFrame(stats).to_csv(args.output / "future_rank_comparisons.csv", index=False)
    meta = {
        "scenario": scenario,
        "baseline_sha256": file_sha256(args.baseline),
        "source_sha256": file_sha256(__file__),
        "speed_inputs": sources,
        "paved_and_synthetic": "baseline weights held fixed",
        "NI": "baseline NI fixed; not independent evidence of NI stability",
        "outputs": {
            p.name: file_sha256(p)
            for p in args.output.iterdir()
            if p.is_file() and p.name != "future_provenance.json"
        },
    }
    (args.output / "future_provenance.json").write_text(
        json.dumps(meta, indent=2) + "\n"
    )


if __name__ == "__main__":
    main()
