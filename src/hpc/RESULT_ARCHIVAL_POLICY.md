# Production result archival and workbook handoff

Validated remote results are archived with their configuration, inputs and verification receipts. A locally verified file and an acknowledged cloud upload are recorded as separate states.

## Completion gate

- Scheduler success alone is insufficient: check the output manifest, expected
  countries/scenarios, identifiers, units, missing-data flags and file hashes.
- Distinguish completed pilots from a completed continental experiment.
- Keep failed/incomplete experiments out of the final-result column.

## Archive

Destination root:
`<ARCHIVE_ROOT>/`

- Preserve analysis-ready detail (Parquet; spatial geometry as GeoParquet/GPKG
  when required), compact summary CSVs, QC and provenance JSON, sample/seed IDs,
  and the code revision/configuration needed to reproduce each result.
- Transfer compressed batches rather than many small remote files. Preserve
  logical country/scenario partitions and a release manifest with checksums.
- Avoid retaining duplicate large CSV and Parquet copies when one canonical
  detail dataset plus small publication CSVs suffices.
- Verify transferred checksums before accepting the archive. A local iCloud
  path alone does not establish completion of cloud upload. Confirm upload
  before releasing local copies; prefer cloud-file eviction over deleting
  the synchronized file, which would delete the cloud copy too.
- Do not delete remote canonical results until the archive is verified.

## Workbook

Workbook: `<DOCUMENT_ROOT>/审稿意见回复_中文翻译与计算路线.xlsx`

Preserve existing rows, original reviewer text and unrelated formatting. Add
one new column named `重算结果与数据地址` to the relevant task table. Match rows
using reviewer/item/task identifiers, not row position alone. Record validated
numerical findings with definitions/units, completion date, iCloud relative
path, release manifest and any remaining limitation. Do not mark conditional
or unexecuted analyses complete. Inspect saved cell values without rendering.
