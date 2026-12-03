# Five-country terrain raster repair — 2026-10-30

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

## Inputs and method

The user exported five two-band GeoTIFFs from Google Earth Engine using
`src/hpc/export_terrain_gee_five.js`: `USGS/SRTMGL1_003` elevation reprojected to
the exact archived 1 km EPSG:4326 grid, then `ee.Terrain.slope` in degrees.
The files are in iCloud `terrain_repair_gee/` as `terrain_gee_{TZA,CIV,COG,GMB,SWZ}_1km.tif`.

`src/hpc/repair_terrain_five.py` repaired only original slope NaNs in a mask made
from all-touched GADM 4.1 country pixels plus the assigned road-point pixels
from `unpaved_network.gpkg`. It replaced corresponding zero elevations when
the export contained a valid elevation. Existing finite slopes and nonzero
elevations were retained. `COG` means Republic of the Congo, not `CongoDR`.

## Validation

All five exports have the same CRS, pixel size and integer pixel offsets as the
archived TIFFs. At 18,097 existing nonzero elevation pixels inside the repair
scope, exported elevation matched the archive **exactly**. Existing slope
overlap mean absolute differences were 0.033° (TZA), 0.018° (CIV), 0.026°
(COG), 0.004° (GMB) and 0.082° (SWZ). These small slope differences mean the
old export's complete calculation settings are not proved identical, although
the new inputs and grid are documented.

| Country | Slope NaNs filled | Remaining NaNs in repair scope |
| --- | ---: | ---: |
| Tanzania | 952,322 | 0 |
| Côte d’Ivoire | 325,222 | 0 |
| Republic of the Congo | 340,599 | 0 |
| Gambia | 10,712 | 0 |
| Eswatini | 19,098 | 0 |
| **Total** | **1,647,953** | **0** |

A full-raster blockwise comparison showed exactly 1,647,953 slope changes,
all from NaN to finite, and 1,646,832 elevation changes, all from zero to
nonzero. No existing finite slope or nonzero elevation changed. New slope
values ranged from 0 to 34.206°; changed elevations ranged from -4 to 5,778 m.
All 141,423 road points assigned to the five countries now sample finite
slopes; 138,967 of these points had sampled NaN before repair. Original valid
road samples are unchanged.

## Installed files and provenance

The user authorized replacement of the original filenames after validation.
The repaired `africa_slope_1km.tif` and `africa_elevation_1km.tif` are now at
`africa pavement/01_sources/terrain/pending_provenance/`. Byte-identical
originals are retained in `terrain/original_backup_2026-10-30/`. A separate
repaired copy and detailed `terrain_repair_manifest.json` are in
`terrain/repaired_2026-10-30/`. `africa_sca_500m.tif` was not touched.

| File | Original SHA-256 | Repaired SHA-256 |
| --- | --- | --- |
| Slope | `bd2d839c2398dd4dd87980014a7d24028753c8588c0277ad0b7f1b6ae6f88242` | `6a6f27975fd6c26241110ea0387c6933387a790a30919def048ecc6514a20960` |
| Elevation | `b7924c4ca7e1d96db9efccf27bc18f17b753f969d2fc88d69b5cd66c1d8310cd` | `6da2cd7cbf7e307c4f9484c84530cd668917141b2c41a73a1cd695290efc9c74` |

For new terrain runs, use `docs/audit/terrain_slope_repaired_2026-10-30.json` or the
equivalent `raster_manifest.json` beside the active TIFF. The historical
`terrain_slope_archive_provenance_2026-10-28.json` describes the old hash and
must not be paired with the repaired TIFF. Existing derived tables and remote
copies were not recomputed or replaced by this raster repair.