"""Compare matched original road IDs in current and archived speed CSVs."""

from recalc.paths import require_path

from recalc.validation import require
import argparse, json, zipfile, hashlib
from pathlib import Path
import numpy as np, pandas as pd
from hpc.analysis_scope import load_scope, validate_countries


def sha(p):
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def run(a):
    scope = load_scope(a.scope)
    registry = pd.read_csv(a.registry)
    validate_countries(registry.speed_country, scope)
    rows = []
    samples = []
    metrics = ["IRI_normal", "IRI_extreme", "V_normal", "V_extreme"]
    with zipfile.ZipFile(a.legacy_zip) as archive:
        for entry in registry.itertuples():
            new = pd.read_parquet(
                a.speed_root / entry.archive_country / "baseline/speed.parquet",
                columns=["road_id", "length_km"] + metrics,
            ).set_index("road_id")
            require(
                (new.index.is_unique),
                ("Validation failed in compare_speed_legacy_cohort.py:18"),
            )
            matched = []
            old_count = 0
            with archive.open(entry.speed_zip_member) as f:
                for old in pd.read_csv(
                    f, usecols=["road_id"] + metrics, chunksize=200000
                ):
                    old_count += len(old)
                    p = old.merge(
                        new.reset_index(),
                        on="road_id",
                        how="inner",
                        suffixes=("_old", "_new"),
                        validate="1:1",
                    )
                    matched.append(p)
            t = pd.concat(matched, ignore_index=True)
            require(
                (t.road_id.is_unique and len(t) == len(new)),
                ((entry.speed_country, len(t), len(new))),
            )
            for metric in metrics:
                x = t[metric + "_old"].to_numpy()
                y = t[metric + "_new"].to_numpy()
                delta = y - x
                relative = np.divide(
                    delta, x, out=np.full(len(x), np.nan), where=x != 0
                )
                rows.append(
                    {
                        "country": entry.speed_country,
                        "metric": metric,
                        "old_source_rows": old_count,
                        "new_eligible_rows": len(new),
                        "matched_rows": len(t),
                        "matching_rule": "exact stable pre-filter source road_id; same matched roads for old and new statistics",
                        "old_mean": float(x.mean()),
                        "new_mean": float(y.mean()),
                        "mean_new_minus_old": float(delta.mean()),
                        "median_new_minus_old": float(np.median(delta)),
                        "q10_new_minus_old": float(np.quantile(delta, 0.1)),
                        "q90_new_minus_old": float(np.quantile(delta, 0.9)),
                        "min_new_minus_old": float(delta.min()),
                        "max_new_minus_old": float(delta.max()),
                        "mean_relative_new_minus_old": float(np.nanmean(relative)),
                        "scope": scope["scope_id"],
                        "interpretation": "combined effects of terrain/calendar/implementation updates; not causal attribution to one change; old graph joins and double passability are not reproduced",
                    }
                )
            choose = np.unique(
                np.r_[
                    np.linspace(0, len(t) - 1, min(64, len(t)), dtype=int),
                    np.argmax(t.V_normal_new - t.V_normal_old),
                    np.argmin(t.V_normal_new - t.V_normal_old),
                ]
            )
            sample = t.iloc[choose].copy()
            sample.insert(0, "country", entry.speed_country)
            sample["scope"] = scope["scope_id"]
            samples.append(sample)
            print("MATCHED_OLD_NEW_PASS", entry.speed_country, len(t), flush=True)
    count = len(registry)
    require_path(a.output).mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_csv(
        a.output / f"matched_old_new_speed_summary_{count}.csv", index=False
    )
    pd.concat(samples, ignore_index=True).to_csv(
        a.output / f"matched_old_new_road_samples_{count}.csv", index=False
    )
    (a.output / f"legacy_speed_comparison_manifest{count}.json").write_text(
        json.dumps(
            {
                "status": "PASS",
                "country_count": count,
                "scope": scope,
                "legacy_zip_sha256": sha(a.legacy_zip),
                "code_sha256": sha(__file__),
                "outputs": {p.name: sha(p) for p in a.output.glob("*.csv")},
            },
            indent=2,
        )
    )
    print(f"OLD_NEW_{count}_COUNTRY_COMPARISON_PASS", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ["scope", "registry", "speed-root", "legacy-zip", "output"]:
        p.add_argument("--" + k, required=True, type=Path)
    run(p.parse_args())
