"""Independently audit archived speed vectors; no graph or global ranking work."""

from __future__ import annotations

from recalc.paths import require_path

from recalc.validation import require
import argparse, hashlib, json
from pathlib import Path
import numpy as np
import pandas as pd
import xarray as xr
from scipy.spatial import cKDTree
from hpc.analysis_scope import load_scope, validate_countries


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for b in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(b)
    return h.hexdigest()


def interval_seconds(ds):
    name = ds.time.attrs.get("bounds")
    if name:
        a = ds[name].values
        d = a[:, 1] - a[:, 0]
        seconds = (
            np.array([x.total_seconds() for x in d])
            if d.dtype == object
            else d / np.timedelta64(1, "s")
        )
    else:
        seconds = ds.time.dt.days_in_month.values * 86400
    seconds = np.asarray(seconds, dtype=float)
    if not np.all(np.isfinite(seconds) & (seconds > 0)):
        raise ValueError("invalid calendar intervals")
    return seconds


def closed_iri(rain_m, curvature, slope_deg, floor=12.0):
    target_raw = (
        21.4 + 0.97 * curvature - 7.64 * np.tan(np.deg2rad(slope_deg)) * 100 * rain_m
    )
    target = np.maximum(target_raw, floor)
    rate = 0.001 * (0.461 + 0.0174 * 42 + 0.0114 * 8 - 0.0287 * 50 * rain_m)
    # Closed solution for twelve updates at 1/12, independent of the production loop.
    iri = target + (6.0 - target) * np.exp(-rate)
    velocity = np.interp(
        np.clip(iri, 6, 20),
        [6, 8, 10, 12, 14, 16, 18, 20],
        [106, 80, 64, 53, 46, 40, 35, 32],
    )
    return iri, velocity, target_raw, target, rate


def grid(ds, var, scenario):
    da = ds[var].sel(
        time=ds.time.dt.year.isin(
            range(scenario["start_year"], scenario["end_year"] + 1)
        )
    )
    ym = list(zip(da.time.dt.year.values.tolist(), da.time.dt.month.values.tolist()))
    expected = [
        (y, m)
        for y in range(scenario["start_year"], scenario["end_year"] + 1)
        for m in range(1, 13)
    ]
    if ym != expected or len(ym) != 120:
        raise ValueError("not the declared complete 120-month window")
    lon, lat = da.lon.values, da.lat.values
    if lat.ndim == 1:
        lon, lat = np.meshgrid(lon, lat)
    return da, cKDTree(np.column_stack([lat.ravel(), lon.ravel()]))


def run(args):
    scope = load_scope(args.scope)
    registry = pd.read_csv(args.registry)
    validate_countries(registry.speed_country, scope)
    scenario = json.loads(args.climate_registry.read_text())["scenarios"][
        args.scenario_index
    ]
    hashes = {
        f["file"]: f["sha256"]
        for f in json.loads(args.climate_hashes.read_text())["files"]
    }
    for key in ["pr", "mrso"]:
        p = Path(scenario[key])
        require((sha(p) == hashes[p.name]), (p))
    with xr.open_dataset(scenario["pr"], engine="h5netcdf") as ds:
        require(
            (ds.pr.attrs["units"] == "kg m-2 s-1"),
            ("Validation failed in audit_speed_cohort.py:57"),
        )
        p, pt = grid(ds, "pr", scenario)
        seconds = interval_seconds(ds)
        require(
            (len(seconds) == len(p.time)),
            ("Validation failed in audit_speed_cohort.py:58"),
        )
        rain = p.values.reshape(120, -1) * seconds[:, None] / 1000
        mean_rain = rain.mean(axis=0)
        high_rain = np.percentile(rain, 95, axis=0)
        days = sorted(set((seconds / 86400).tolist()))
    with xr.open_dataset(scenario["mrso"], engine="h5netcdf") as ds:
        require(
            (ds.mrso.attrs["units"] == "kg m-2"),
            ("Validation failed in audit_speed_cohort.py:63"),
        )
        m, mt = grid(ds, "mrso", scenario)
        soil = m.values.reshape(120, -1)
        low = np.percentile(soil, 75, axis=0)
        high = np.percentile(soil, 95, axis=0)
        normal_pass = (soil <= low).mean(axis=0)
        ratio = np.where(high > low, low / np.maximum(high, 1e-6), 1.0)
        extreme_pass = normal_pass * ratio
    checks = []
    bounds = []
    samples = []
    for entry in registry.itertuples():
        path = (
            args.speed_root
            / entry.archive_country
            / scenario["label"]
            / "speed.parquet"
        )
        cols = [
            "road_id",
            "center_lon",
            "center_lat",
            "curvature_deg_km",
            "slope_deg",
            "length_km",
            "IRI_normal",
            "IRI_extreme",
            "V_normal",
            "V_extreme",
            "passable_rate_normal",
            "passable_rate_extreme",
        ]
        t = pd.read_parquet(path, columns=cols)
        require(
            (not t.road_id.duplicated().any()),
            ("Validation failed in audit_speed_cohort.py:70"),
        )
        xy = t[["center_lat", "center_lon"]].to_numpy()
        pi = pt.query(xy)[1]
        mi = mt.query(xy)[1]
        k = t.curvature_deg_km.to_numpy()
        s = t.slope_deg.to_numpy()
        idx = np.unique(
            np.r_[
                np.linspace(0, len(t) - 1, min(5, len(t)), dtype=int),
                np.argmax(k),
                np.argmax(s),
            ]
        )
        for phase, rain_m, passing in [
            ("normal", mean_rain[pi], normal_pass[mi]),
            ("extreme", high_rain[pi], extreme_pass[mi]),
        ]:
            iri, vel, raw, target, rate = closed_iri(rain_m, k, s)
            effective = vel * passing
            errors = {}
            for name, expected in [
                (f"IRI_{phase}", iri),
                (f"V_{phase}", effective),
                (f"passable_rate_{phase}", passing),
            ]:
                actual = t[name].to_numpy()
                require(
                    (np.allclose(actual, expected, rtol=1e-8, atol=1e-8)),
                    (
                        (
                            entry.speed_country,
                            scenario["label"],
                            name,
                            float(np.max(np.abs(actual - expected))),
                        )
                    ),
                )
                errors[name + "_max_abs_error"] = float(
                    np.max(np.abs(actual - expected))
                )
            checks.append(
                {
                    "country": entry.speed_country,
                    "scenario": scenario["label"],
                    "phase": phase,
                    "n_roads": len(t),
                    "status": "PASS",
                    **errors,
                    "IRI_below_6_count": int((iri < 6).sum()),
                    "IRI_below_12_count": int((iri < 12).sum()),
                    "IRI_above_20_count": int((iri > 20).sum()),
                    "pressure_speed_above_normal_count": int(
                        (t.V_extreme > t.V_normal + 1e-10).sum()
                    ),
                    "mean_effective_speed_kmh": float(effective.mean()),
                    "calendar_days": ";".join(map(str, days)),
                    "model_time_convention": "study_frozen_representative_month_repeated_12_times_at_1_over_12_year_not_chronological_120_month_evolution",
                    "scope": scope["scope_id"],
                }
            )
            for floor in [10.0, 12.0, 14.0]:
                ir, ve, _, _, _ = closed_iri(rain_m, k, s, floor)
                bounds.append(
                    {
                        "country": entry.speed_country,
                        "scenario": scenario["label"],
                        "phase": phase,
                        "target_floor": floor,
                        "n_roads": len(t),
                        "n_target_raised_to_floor": int((raw < floor).sum()),
                        "fraction_target_raised_to_floor": float((raw < floor).mean()),
                        "mean_final_IRI": float(ir.mean()),
                        "mean_effective_speed_kmh": float((ve * passing).mean()),
                        "difference_mean_effective_speed_vs_floor12_kmh": float(
                            ((ve - vel) * passing).mean()
                        ),
                        "interpretation": "target lower bound; not instantaneous IRI floor or maximum cap; sensitivity changes road attributes only, no downstream rerun claimed",
                        "scope": scope["scope_id"],
                    }
                )
            for i in idx:
                state = 6.0
                decay = float(np.exp(-rate[i] / 12))
                for step in range(1, 13):
                    state = float(target[i]) - decay * (float(target[i]) - state)
                    samples.append(
                        {
                            "country": entry.speed_country,
                            "scenario": scenario["label"],
                            "phase": phase,
                            "road_id": t.road_id.iloc[i],
                            "step": step,
                            "dt_year": 1 / 12,
                            "representative_precip_m_per_month": rain_m[i],
                            "slope_deg": s[i],
                            "slope_percent": np.tan(np.deg2rad(s[i])) * 100,
                            "curvature_deg_km": k[i],
                            "unconstrained_target_IRI": raw[i],
                            "target_IRI_floor12": target[i],
                            "IRI_after_step": state,
                            "passability": passing[i],
                            "final_expected_IRI": iri[i],
                            "final_archived_IRI": t[f"IRI_{phase}"].iloc[i],
                            "final_archived_effective_speed_kmh": t[f"V_{phase}"].iloc[
                                i
                            ],
                            "final_archived_edge_time_h": t.length_km.iloc[i]
                            / t[f"V_{phase}"].iloc[i],
                            "scope": scope["scope_id"],
                        }
                    )
                require(
                    (np.isclose(state, iri[i], rtol=1e-8, atol=1e-8)),
                    ("Validation failed in audit_speed_cohort.py:88"),
                )
        print("AUDIT_PASS", entry.speed_country, scenario["label"], len(t), flush=True)
    require_path(args.output).mkdir(parents=True, exist_ok=True)
    for name, rows in [
        ("speed_independent_checks", checks),
        ("iri_floor_sensitivity", bounds),
        ("road_12_step_samples", samples),
    ]:
        pd.DataFrame(rows).to_csv(args.output / (name + ".csv"), index=False)
    result = {
        "status": "PASS",
        "scenario": scenario["label"],
        "country_count": len(registry),
        "scope": scope,
        "code_sha256": sha(__file__),
        "climate_inputs": {key: sha(scenario[key]) for key in ["pr", "mrso"]},
        "outputs": {p.name: sha(p) for p in args.output.glob("*.csv")},
        "scientific_disclosure": "Computational reproduction only. MGD=0.5 is dimensionless assumed dust ratio, not measured gravel depth; the submitted model uses dt=1/12 year despite original empirical formula time-unit caveat. No new coefficient calibration is claimed.",
    }
    (args.output / "audit_manifest.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    print(
        json.dumps(
            {
                "status": "PASS",
                "scenario": scenario["label"],
                "countries": len(registry),
            }
        ),
        flush=True,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for name in [
        "scope",
        "registry",
        "climate-registry",
        "speed-root",
        "climate-hashes",
        "output",
    ]:
        p.add_argument("--" + name, type=Path, required=True)
    p.add_argument("--scenario-index", type=int, required=True)
    run(p.parse_args())
