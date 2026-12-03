# Five-country terrain recovery check — 2026-10-30

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

## Finding

The three supplied GeoPackages cannot reconstruct the missing slope pixels. Each
contains one point-feature layer and no elevation, slope, raster tile, or gridded
coverage data:

| File | Feature layer | Terrain-relevant contents |
| --- | --- | --- |
| `unpaved_network.gpkg` | 2,179,633 points | `country` and point geometry only |
| `health_access_present.gpkg` | 817,378 points | `country`, travel-time/access and population fields; no terrain |
| `paving_accessibility_heatmap(1).gpkg` | 6,199 points | node, access and paving metrics; no terrain |

Country labels in the first two GeoPackages are `Tanzania`, `IvoryCoast`,
`Congo` (Republic), `Gambia`, and `Swaziland` (Eswatini). `CongoDR` is a separate
label.

## Raster check

The archived `africa_slope_1km.tif` and `africa_elevation_1km.tif` share an
EPSG:4326 grid of 40,076 × 20,038 pixels with pixel size about 0.00898315°.
The slope band is Float32 and the elevation band Int16; neither declares a
NoData value. The following samples used approximately 500 points per country,
evenly spaced through that country's `unpaved_network` rows, and read the two
rasters at the same coordinates:

| Country label | Points sampled | Slope NaN | Elevation 0 | Paired missing pattern |
| --- | ---: | ---: | ---: | ---: |
| Tanzania | 503 | 501 | 501 | 99.6% |
| IvoryCoast | 501 | 494 | 494 | 98.6% |
| Congo | 502 | 477 | 477 | 95.0% |
| Gambia | 523 | 496 | 496 | 94.8% |
| Swaziland | 505 | 490 | 490 | 97.0% |

These are road-point samples, not area-weighted country coverage estimates.
At every sampled location, slope NaN and elevation 0 coincide exactly. This is
consistent with a shared export/mask gap, but the cause cannot be proven from
the available files. A zero elevation can be genuine in coastal areas and must
not be globally relabeled as NoData.

## Recovery requirement

Repair requires a verified elevation source covering the five countries (ideally
the same SRTM source and processing method as the original slope product), or a
separately preserved source slope raster. Derive slope in degrees with a
documented algorithm, reproject/resample to the exact archived grid, and fill
only missing slope pixels inside the intended country boundaries. Keep the
original TIFF unchanged and produce a new raster, a provenance manifest, and
before/after validation. Neither access times nor paving outcomes can supply
terrain values through inverse modeling.