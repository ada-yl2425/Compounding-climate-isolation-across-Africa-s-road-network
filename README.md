# Compounding climate isolation across Africa's road network

Research code for road-speed modelling, network routing, healthcare access,
physical-road prioritization and sensitivity analysis. Large inputs and computed
results are distributed separately under their providers' licences.

## Layout

```text
src/
  preprocessing/   # road, city, climate and population preparation
  result1/         # network efficiency and matched route comparisons
  result2/         # healthcare access, inequality and local facility metrics
  result3/         # bottleneck and paving analyses
  sensitivity/     # robustness checks and historical sensitivity workflows
  hpc/             # partitioned processing, validation, transfer and PBS jobs
  figures/         # plotting from prepared analysis tables
  recalc/          # physical-road identity, paths and validation helpers
test/              # unit tests and small-fixture integration checks
config/            # public configuration examples
docs/              # reproduction instructions and methods/code comparison
```

## Setup and checks

Use CPython 3.12 or 3.13. The reviewed environment uses CPython 3.13; the exact
Python dependency closure is in `requirements-lock.txt`.

```bash
python3.13 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-lock.txt -r requirements-dev.txt
python -m pip install --no-deps -e .
python -m black --check src test
python -m ruff check src test
python -m pytest -q
```

Replace the root placeholders in `config/paths.env.example` in a local copy,
then source that copy. Run modules from the installed environment, for example
`python -m hpc.run_speed_country --help`. Analysis scripts reject unresolved
output-root placeholders. Inputs must be supplied before a scientific run.

## Reproduction status

[Reproduction instructions](docs/REPRODUCIBILITY.md) describe the data registries,
execution order, system tools, transfer checks and missing source receipts.
[Methods/code comparison](docs/METHODS_CODE_AUDIT.md) covers the Methods in
`Manuscripts_clean.docm` and Supplementary Methods S1–S11 in
`supplementary_materials_road.docx`. It records substantive differences and
unverified provenance. This repository does not certify that every published
artifact can be regenerated from public downloads alone.

The `hpc` modules retain physical road identifiers and scenario-specific parallel
road projections. Several `sensitivity` and plotting scripts consume older
checkpoints or exported figure tables; their samples and definitions must be
matched explicitly. Dated records in `docs/audit/` document earlier runs and are
not the current execution specification.

## Data sources

- [Road-surface network, Liu et al.](https://doi.org/10.6084/m9.figshare.29424107)
- [CORDEX CMIP5 Africa simulations](https://cordex.org/data-access/cordex-cmip5-data/cordex-cmip5-simulations/)
- [SRTM elevation via Google Earth Engine](https://developers.google.com/earth-engine/datasets/catalog/USGS_SRTMGL1_003)
- [WorldPop population products](https://hub.worldpop.org/geodata/listing?id=78)
- [OpenStreetMap Overpass API](https://wiki.openstreetmap.org/wiki/Overpass_API)
- [GADM boundaries](https://gadm.org/download_world.html)
- [Natural Earth populated places](https://www.naturalearthdata.com/downloads/10m-cultural-vectors/10m-populated-places/)

Provider landing pages identify the sources; they do not replace the frozen-file
hashes and retrieval records required for exact reproduction.

## Licence

Code is released under the MIT License. Source data retain their original terms.
