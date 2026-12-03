"""Compute the located legacy positive-excess integral, without inventing a normalization."""

from recalc.paths import require_path

from recalc.validation import require
from pathlib import Path
import argparse, json, hashlib
import numpy as np
import pandas as pd


def integrals(q, loss_fraction):
    q = np.asarray(q, float)
    loss = np.asarray(loss_fraction, float)
    require(
        (len(q) >= 2 and np.isfinite(q).all() and np.isfinite(loss).all()),
        ("Validation failed in recompute_percolation_integrals49.py:10"),
    )
    require(
        (q[0] == 0 and np.isclose(q[-1], 1) and np.all(np.diff(q) > 0)),
        ("Validation failed in recompute_percolation_integrals49.py:11"),
    )
    require(
        (np.all((loss >= -1e-9) & (loss <= 1 + 1e-9))),
        ("Validation failed in recompute_percolation_integrals49.py:12"),
    )
    excess_pp = 100 * (loss - q)
    nonzero = q > 0
    return dict(
        positive_excess_integral_full_0_1_pp=float(
            np.trapezoid(np.maximum(excess_pp, 0), q)
        ),
        signed_excess_integral_full_0_1_pp=float(np.trapezoid(excess_pp, q)),
        legacy_positive_excess_integral_q_gt_0_pp=(
            float(np.trapezoid(np.maximum(excess_pp[nonzero], 0), q[nonzero]))
            if nonzero.sum() >= 2
            else np.nan
        ),
        integration_unit="percentage points times physical road removal fraction",
        normalization_denominator="not present in original repository; no normalized percentage computed",
    )


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--source", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    a = p.parse_args()
    require_path(a.output).mkdir(parents=True, exist_ok=True)
    raw = pd.read_csv(a.source, low_memory=False)
    rows = []
    skipped = []
    grids = []
    grid = np.linspace(0, 1, 51)
    for (country, district), t in raw.groupby(["country", "district_gid"], sort=True):
        t = t.sort_values("q", kind="stable")
        if not len(t) or not np.isfinite(t.E.iloc[0]) or t.E.iloc[0] <= 0:
            skipped.append(
                dict(
                    country=country,
                    district_gid=district,
                    reason="nonpositive initial efficiency",
                )
            )
            continue
        if not np.isfinite(t.efficiency_loss_fraction).all():
            skipped.append(
                dict(
                    country=country,
                    district_gid=district,
                    reason="nonfinite efficiency loss",
                )
            )
            continue
        np.testing.assert_allclose(
            t.efficiency_loss_fraction, 1 - t.E / t.E.iloc[0], rtol=1e-9, atol=1e-12
        )
        for q, duplicates in t.groupby("q"):
            np.testing.assert_allclose(
                duplicates.efficiency_loss_fraction,
                duplicates.efficiency_loss_fraction.iloc[0],
                atol=1e-12,
            )
        t = t.drop_duplicates("q")
        q = t.q.to_numpy()
        loss = t.efficiency_loss_fraction.to_numpy()
        if len(t) < 2 or q[0] != 0 or not np.isclose(q[-1], 1):
            skipped.append(
                dict(
                    country=country,
                    district_gid=district,
                    reason="full0-1 curve unavailable; no endpoint extrapolation",
                )
            )
            continue
        rows.append(
            dict(
                country=country,
                district_gid=district,
                unique_removal_fractions=len(t),
                first_positive_q=float(q[q > 0][0]),
                **integrals(q, loss),
            )
        )
        for x, y in zip(grid, np.interp(grid, q, loss)):
            grids.append(
                dict(
                    country=country,
                    district_gid=district,
                    q=x,
                    efficiency_loss_fraction=y,
                )
            )
    per_district = pd.DataFrame(rows)
    per_district.to_csv(
        a.output / "district_positive_excess_integrals_49.csv", index=False
    )
    interpolated = pd.DataFrame(grids)
    curves = []
    summary = []
    groups = [("Africa_equal_district", interpolated)] + list(
        interpolated.groupby("country", sort=True)
    )
    for label, t in groups:
        mean = t.groupby("q", as_index=False).agg(
            mean_efficiency_loss_fraction=("efficiency_loss_fraction", "mean"),
            n_districts=("district_gid", "size"),
        )
        mean["country_or_scope"] = label
        mean["mean_loss_percentage_points"] = 100 * mean.mean_efficiency_loss_fraction
        mean["linear_reference_percentage_points"] = 100 * mean.q
        mean["excess_percentage_points"] = 100 * (
            mean.mean_efficiency_loss_fraction - mean.q
        )
        curves.append(mean)
        summary.append(
            dict(
                country_or_scope=label,
                n_districts=int(mean.n_districts.iloc[0]),
                aggregation="equal district mean on common q=0:.02:1; integral of mean curve, not mean positive integrals",
                **integrals(mean.q, mean.mean_efficiency_loss_fraction),
            )
        )
    pd.concat(curves, ignore_index=True).to_csv(
        a.output / "percolation_equal_district_mean_curves_49.csv", index=False
    )
    pd.DataFrame(summary).to_csv(
        a.output / "percolation_positive_excess_summary_49.csv", index=False
    )
    pd.DataFrame(skipped, columns=["country", "district_gid", "reason"]).to_csv(
        a.output / "percolation_integral_exclusions_49.csv", index=False
    )
    manifest = dict(
        status="PASS",
        source_sha256=hashlib.sha256(a.source.read_bytes()).hexdigest(),
        source_countries=raw.country.nunique(),
        districts_with_defined_full_curve=len(rows),
        excluded_districts=len(skipped),
        original_repository_commit="4023205bc7d1716e5b47736dc9b94cf21acd070b",
        original_repository_path="utility/visualize_percolation.py:231",
        original_formula="trapz(max(100*(1-E/E0)-100*q,0),q) on q>0; no normalization denominator",
        full_interval_variant="same discrete positive-excess integrand including q=0; separately named",
        input_efficiency="corrected fixed-origin/full-original-node hop efficiency; not legacy induced-first200-subgraph efficiency",
        original_93p4_reproduced=False,
        figure5d_original_formula_found=False,
        no_rendering=True,
    )
    (a.output / "percolation_integral_manifest49.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    )
    print(json.dumps(manifest, ensure_ascii=False))
    print(pd.DataFrame(summary).head(1).to_csv(index=False))


if __name__ == "__main__":
    main()
