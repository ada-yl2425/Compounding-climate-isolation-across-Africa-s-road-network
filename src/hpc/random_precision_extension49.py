"""Additional independent random seeds for the existing 0.1% WorldPop experiment.

The completed 506-trial network/health release remains immutable. This extension
only refines the random network-recovery distribution, with no new healthcare
claim. Original seeds 0..199 are reused from their verified recovery CSVs.
"""

from recalc.paths import require_path

from recalc.validation import require
import argparse
import hashlib
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from hpc.remaining49_pipeline import sha, write
from hpc.worldpop_study49 import trial


def prepare(root, base):
    for name in ["config", "results", "status", "logs", "archives"]:
        (require_path(root / name)).mkdir(parents=True, exist_ok=True)
    for name in ["worldpop_graph", "worldpop_demand", "scores"]:
        (root / "results" / name).symlink_to(
            base / "results" / name, target_is_directory=True
        )
    (root / "config/study_contract.json").symlink_to(
        base / "config/study_contract.json"
    )
    old = pd.read_csv(base / "results/selection_catalog/trials.csv")
    old = old.loc[(old.strategy == "random") & (old.fraction == 0.001)]
    require(
        (set(old.seed) == set(range(200)) and len(old) == 200),
        ("Validation failed in random_precision_extension49.py:28"),
    )
    roads = pd.read_parquet(base / "results/scores/physical_road_scores.parquet")
    roads["road_graph_index"] = np.arange(len(roads), dtype=np.int64)
    pool = roads.loc[roads.candidate].sort_values("road_id", kind="stable").copy()
    del roads
    n = round(0.001 * len(pool))
    require(
        (set(old.n_roads) == {n}),
        ("Validation failed in random_precision_extension49.py:34"),
    )
    for seed in [0, 199]:
        ids = pool.iloc[
            np.random.default_rng(seed).choice(len(pool), n, replace=False)
        ].road_id.tolist()
        digest = hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()
        require(
            (digest == old.loc[old.seed == seed, "selection_sha256"].iloc[0]),
            ("Validation failed in random_precision_extension49.py:38"),
        )
    pairid = np.load(base / "results/worldpop_graph/road_pair_index.npy", mmap_mode="r")
    positions = np.load(
        base / "results/worldpop_graph/pair_csr_positions.npy", mmap_mode="r"
    )
    planned = root / "results/planned_selections"
    require_path(planned).mkdir()
    tasks = []
    for index, seed in enumerate(range(200, 1500)):
        selected = pool.iloc[
            np.random.default_rng(seed).choice(len(pool), n, replace=False)
        ].copy()
        pos = positions[pairid[selected.road_graph_index.to_numpy(dtype=np.int64)]]
        selected["csr_forward_position"], selected["csr_reverse_position"] = (
            pos[:, 0],
            pos[:, 1],
        )
        selected[
            [
                "road_id",
                "w0",
                "length_km",
                "country",
                "csr_forward_position",
                "csr_reverse_position",
            ]
        ].to_parquet(
            planned / ("task_%d.parquet" % index), index=False, compression="zstd"
        )
        tasks.append(
            dict(
                task_index=index,
                strategy="random",
                fraction=0.001,
                seed=seed,
                n_roads=n,
                selection_sha256=hashlib.sha256(
                    "\n".join(sorted(selected.road_id)).encode()
                ).hexdigest(),
            )
        )
    write(root / "config/trial_tasks.json", tasks)
    write(
        root / "config/extension_contract.json",
        dict(
            base_root=str(base),
            additional_trials=1300,
            original_trials=200,
            total_trials=1500,
            fraction=0.001,
            scope="49 source countries; continental LCC 17 countries; original 1817 WorldPop demand nodes",
            reason="Existing 200-seed mean has relative Monte Carlo SE 0.1271447154541486. Evaluate actual precision after additional independent seeds; no convergence guarantee.",
            healthcare_extension=False,
            original_selection_replay_seeds=[0, 199],
            source_sha256=sha(__file__),
            trial_source_sha256=sha(Path(trial.__code__.co_filename)),
            base_catalog_sha256=sha(base / "results/selection_catalog/trials.csv"),
            demand_manifest_sha256=sha(
                base / "results/worldpop_demand/demand_manifest.json"
            ),
        ),
    )


def summarize(root):
    contract = json.loads((root / "config/extension_contract.json").read_text())
    base = Path(contract["base_root"])
    originals = []
    for p in (base / "results/trials").glob("task_*/trial_*/recovery.csv"):
        row = pd.read_csv(p)
        if row.iloc[0].strategy == "random" and row.iloc[0].fraction == 0.001:
            originals.append(row)
    require(
        (len(originals) == 200),
        ("Validation failed in random_precision_extension49.py:69"),
    )
    tasks = json.loads((root / "config/trial_tasks.json").read_text())
    additions = []
    for task in tasks:
        p = (
            root
            / "results/trials"
            / ("task_%d" % task["task_index"])
            / ("trial_%d" % task["seed"])
        )
        manifest = json.loads((p / "manifest.json").read_text())
        require(
            (
                manifest["status"] == "PASS"
                and manifest["selection_sha256"] == task["selection_sha256"]
            ),
            ("Validation failed in random_precision_extension49.py:75"),
        )
        require(
            (sha(p / "recovery.csv") == manifest["outputs"]["recovery.csv"]),
            ("Validation failed in random_precision_extension49.py:76"),
        )
        additions.append(pd.read_csv(p / "recovery.csv"))
    data = pd.concat(originals + additions, ignore_index=True).sort_values("seed")
    require(
        (len(data) == 1500 and set(data.seed) == set(range(1500))),
        ("Validation failed in random_precision_extension49.py:79"),
    )
    require(
        (np.isfinite(data.recovery).all() and data.selection_sha256.nunique() == 1500),
        ("Validation failed in random_precision_extension49.py:80"),
    )
    out = root / "results/summary"
    require_path(out).mkdir(exist_ok=True)
    data.to_csv(out / "random_0p1pct_all1500_trials_49.csv", index=False)
    rows = []
    for n in [200, 400, 600, 800, 1000, 1250, 1500]:
        x = data.loc[data.seed < n, "recovery"]
        se = x.std(ddof=1) / math.sqrt(n)
        rows.append(
            dict(
                n=n,
                mean_recovery=x.mean(),
                median_recovery=x.median(),
                sd_recovery=x.std(ddof=1),
                empirical_p025=x.quantile(0.025),
                empirical_p975=x.quantile(0.975),
                mean_mc_standard_error=se,
                mean_mc_standard_error_pp=100 * se,
                relative_mean_mc_standard_error=(
                    se / abs(x.mean()) if x.mean() else None
                ),
                zero_recovery_count=int((x == 0).sum()),
                mean_precision_within_5pct=bool(se <= 0.05 * abs(x.mean())),
            )
        )
    pd.DataFrame(rows).to_csv(
        out / "random_0p1pct_precision_progression_49.csv", index=False
    )
    deterministic = []
    for p in (base / "results/trials").glob("task_*/trial_*/recovery.csv"):
        d = pd.read_csv(p)
        if d.iloc[0].fraction == 0.001 and d.iloc[0].strategy != "random":
            deterministic.append(d)
    comp = pd.concat(deterministic, ignore_index=True)[
        ["strategy", "fraction", "recovery"]
    ]
    comp["random_mean_n1500"] = data.recovery.mean()
    comp["difference_vs_random_mean_pp"] = 100 * (comp.recovery - data.recovery.mean())
    comp.to_csv(out / "strategy_vs_random1500_0p1pct_49.csv", index=False)
    write(
        out / "manifest.json",
        dict(
            status="PASS",
            contract=contract,
            total_trials=len(data),
            actual_relative_mean_mc_se=rows[-1]["relative_mean_mc_standard_error"],
            healthcare_random_repetitions_unchanged=200,
            outputs={p.name: sha(p) for p in out.glob("*.csv")},
        ),
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--base", type=Path)
    p.add_argument("--stage", choices=["prepare", "summary"], required=True)
    a = p.parse_args()
    if a.stage == "prepare":
        prepare(a.root, a.base)
    else:
        summarize(a.root)


if __name__ == "__main__":
    main()
