# Reproduction instructions

## Environment

Install the project using the commands in the root README. Direct analysis
requirements and development tools are pinned separately; `requirements-lock.txt`
records their dependency closure tested on CPython 3.13/macOS arm64. Resolution
and small-fixture tests do not validate every operating system. CI uses Linux and
Python 3.13. Do not combine the modern lock with the archived Python 3.11 cluster
supplement in `src/hpc/cx3-pilot-requirements.txt`.

Additional tools are workflow-specific:

| Tool | Use | Configuration |
| --- | --- | --- |
| C++17 compiler | `weighted_tree_ni.cpp` shared library | compiler on PATH; record compiler/version with run |
| PBS `qsub`, `qstat` | batch submission/monitoring | scheduler on PATH; not required for local unit checks |
| `7z` | original FRST RAR archives | install separately and record version |
| OpenSSH / `rsync` | remote transfer | configured host/user, no embedded credentials |
| `rclone` | optional remote relay | separately configured remote; no account IDs committed |
| QGIS Python runtime | `figures.fig03_c` only | use a QGIS-supplied interpreter and record its version |
| Earth Engine JavaScript | terrain export | authenticated account; save export task metadata |
| macOS cloud client | optional archive synchronization | independent provider acknowledgement required |

Python wheels supply GDAL/PROJ for the tested rasterio/Fiona/pyogrio/pyproj stack.
A system GIS installation is a separate environment. Capture `gdal_version`,
`proj_version`, operating system, architecture, interpreter and compiler in each
release manifest; no exact historical system-tool versions have been established
for all older artifacts.

## Roots and local configuration

`config/paths.env.example` contains only placeholders. Set `AFRICA_PAVEMENT_BASE`
for local inputs/results, `AFRICA_HPC_ROOT` for cluster inputs/run directories,
`AFRICA_ARCHIVE_ROOT` for archival storage, and `AFRICA_CODE_ROOT` for the full
checkout. Figure inputs, outputs and basemaps have separate optional roots.
`PYTHON_BIN` selects the interpreter used by PBS jobs. Copies named
`config/local.*` are ignored. Command-line paths override module defaults where
provided. An output directory containing an unresolved `<...>` token is rejected.
Relative data filenames and package-resource paths are intentional, not personal
storage roots.

## Download and frozen inputs

There is no single public download that supplies all frozen paper inputs. Save
provider version, retrieval date, original URL, licence, filename, byte count and
SHA-256 for each input. Preserve the original files; extract to a separate work
area. A minimal concrete download manifest has this structure:

```json
{
  "schema_version": 1,
  "files": [
    {
      "path": "roads/<ORIGINAL_FILENAME>",
      "url": "https://<PROVIDER>/<VERSION>/<ORIGINAL_FILENAME>",
      "bytes": "<INTEGER_BYTE_COUNT>",
      "sha256": "<RECORDED_64_HEX_SHA256>"
    }
  ]
}
```

This is a schema illustration, deliberately invalid until all placeholders and
the integer byte count are replaced with provider-verified values. Do not invent
checksums. Validate/download with:

```bash
python -m hpc.download_inputs --manifest "$INPUT_MANIFEST" --root "$AFRICA_PAVEMENT_BASE" --check-only
python -m hpc.download_inputs --manifest "$INPUT_MANIFEST" --root "$AFRICA_PAVEMENT_BASE"
```

The downloader checks size/hash before placing a completed file, rejects escaping
paths and refuses to overwrite a different existing input. A failed `.partial`
file is not a verified input. `verify_manifest` and `verify_road_speed_transfer`
provide additional staging and member checks.

| Input | Required frozen record | Repository support / outstanding evidence |
| --- | --- | --- |
| FRST roads | Figshare article/version, RAR checksum, all shapefile sidecars | `FRST_FIGSHARE_VERIFICATION.csv`; registry and road-ID alignment checks |
| CORDEX | GCM, RCM, RCP, ensemble, variable, calendar, exact 120 months, source hash | `build_speed_climate_registry`, climate gate and archived hash table |
| Slope | SRTM asset, `ee.Terrain.slope`, export scale/CRS, mosaic procedure and hash | Earth Engine five-country export and terrain manifest validation; original continental export receipt incomplete |
| WorldPop | 2020 constrained UN-adjusted product version and per-country hashes | C05 registry hashes files; source versions/retrieval receipts need completion |
| GADM | v4.1, country, administrative level, source and repaired-output hashes | registry/extraction/finalizers; LSO and LBY use L1, others L2 |
| Facilities | frozen OSM extract, exact Overpass query/date/tags/duplicates policy | CSV/hash accepted; full retrieval query and snapshot not supplied |
| Urban nodes/basemaps | exact Natural Earth release, source archive and hash | preparation scripts present; paper release version/archive receipt incomplete |

## Execution order

Run `python -m MODULE --help` before a stage; required path arguments and registry
schemas are enforced by each module. The modern partitioned path is:

1. Verify raw archive receipts with `hpc.verify_manifest`; construct the 49-country
   road registry with `hpc.build_road_speed_alignment_registry`. Original row IDs
   must be assigned before filtering to preserve the road/speed join.
2. Prepare a verified degree-slope raster and manifest. Run
   `hpc.terrain_attributes`/`hpc.run_speed_country`; do not fill unknown terrain
   with zero. Road-speed eligibility is at least 50 m; routing usually uses at
   least 100 m. Keep the two denominators separate.
3. Build the eight-setting climate registry (baseline; two GCMs × three RCP4.5
   windows; MPI RCP8.5 2081–2090) using `hpc.build_speed_climate_registry`. Each
   variable must have exactly one observation for every month in its window.
   `run_speed_country` records terrain and climate input hashes as well as output
   hashes; changes to DBF attributes or climate content invalidate cached results.
4. Prepare urban layers with `preprocessing.prepare_country_layer`,
   `prepare_city_layer` and `prepare_africa_layer`. Build physical-road partitions
   using `hpc.network_batch` and `hpc.local_network_batch`; finalize using their
   corresponding finalizers. A reduced cohort requires an explicit scope file.
   Use `hpc.route_decomposition` for fixed baseline paths versus stressed reroutes.
5. Extract/verify GADM and WorldPop with the GADM and C05 registries and finalizers.
   `hpc.run_c05_input_country` records strict population pixel assignments.
   `hpc.run_health_metrics_partition` performs scenario-specific nearest-facility
   routing and computes coverage, weighted Gini and delta-distribution TGR.
   `hpc.audit_health_country` independently checks routing and 18 variants.
6. Intervention work uses `hpc.worldpop_study49`: graph, demand, source-block NI,
   reduction, selection catalog and trials. Preserve the run's
   `config/study_contract.json`, regional source manifest and all source-block
   receipts. `hpc.result3_robustness49` requires a separate
   `config/extension_contract.json`. Historical contracts are external inputs;
   they are not silently regenerated from guessed settings. The NI library is
   compiled from the source bundled in this repository.
7. Run the relevant sensitivity modules on the matching cohort/checkpoint.
   `hdm4_sensitivity` is synthetic road-speed screening; the climate and paved
   legacy screenings have the limitations in the methods audit. They do not
   replace complete national healthcare reruns.
8. Generate figure tables and maps from verified outputs, then use `figures.*`.
   `result2.facility_neighborhoods` now implements S11's ten-nearest-node metric
   from national node CSVs and corresponding facility CSVs. It preserves record
   multiplicity, zero-population arithmetic fallback and deterministic node-ID
   ties. It does not establish the provenance of the historical Fig. 4 table.

A shared NI library on Linux can be built at the path expected by the archived
run contract (the code snapshot must be the full checkout):

```bash
mkdir -p "$RUN_ROOT/code/build"
c++ -std=c++17 -O3 -shared -fPIC "$AFRICA_CODE_ROOT/src/hpc/weighted_tree_ni.cpp" -o "$RUN_ROOT/code/build/libweighted_tree_ni.so"
```

The loader uses the historical `.so` filename. On macOS a shared library can be
built with `-dynamiclib`; ABI/architecture must match Python. Compilation and the
small predecessor-tree tests do not validate a full continental NI run.

PBS templates require the complete checkout, interpreter and task-specific roots.
Legacy environment modules are loaded only if `AFRICA_LEGACY_MODULES=1` is
explicitly set. Archive-specific subdirectory names are retained to identify
historical inputs; use matching registries rather than renaming input files.

## Collection and integration

Collectors verify local sizes, SHA-256, member identities and inventories before
copying tables or archives. `collect_random_precision49` no longer depends on a
private upload helper. An optional `--sync-check` verifier must independently
acknowledge provider completion; without it the status is
`LOCAL_VERIFIED_UPLOAD_UNCHECKED`. A local cloud-folder copy alone is not proof
of remote durability. Source data are retained by default. The Fig. 2e collector
requires explicit `--cleanup-staging` before deleting verified staging parts.
No remote jobs, downloads of study inputs or cloud transfers were performed in
this review.

## Scope of verification

Unit tests and small fixtures cover the core equations, physical-road identity,
parallel edges, fixed routes, population denominators, terrain gaps, climate
calendars/windows, ranking, manifest failures and archive safety. They do not
prove the completeness of external historical contracts or reproduce Results.
See `METHODS_CODE_AUDIT.md` for remaining methodological discrepancies and
`CODE_REVIEW.md` for changes and checks.
