# Repaired terrain and five-country integration, 30 October 2026

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

## Official iCloud terrain

At the final check, `africa pavement/01_sources/terrain/pending_provenance/` contains
the repaired slope and elevation TIFFs. Their SHA256 values match the passed
repair manifest: slope `6a6f27975fd6c26241110ea0387c6933387a790a30919def048ecc6514a20960`;
elevation `6da2cd7cbf7e307c4f9484c84530cd668917141b2c41a73a1cd695290efc9c74`.
The repair filled 1,647,953 slope pixels and changed no originally finite slope
pixel. Five GEE source TIFFs were copied into
`terrain/gee_source_exports_2026-10-30/`; each matches its source export hash in
`terrain/repaired_2026-10-30/terrain_repair_manifest.json`. The two active TIFFs
and five copied exports each returned `isUbiquitousItem=true`,
`ubiquitousItemIsUploaded=true`, `ubiquitousItemIsUploading=false` from macOS
Foundation resource values. The separate `terrain_repair_gee/` input folder is
therefore redundant for the repaired output and its retained reproducibility inputs.

## Current remote computation

The live `/opt/pbs/bin/qstat -u <HPC_USER>` returned no active jobs. The latest
five-country snapshot has 40 current job records, all `F` with exit status 0.
Both five-country archives and all 18 small source summary CSVs were verified,
and native iCloud checks acknowledged upload. The 44-country independent
calculations and transfers are also complete. The original workbook J1:J33 still
describes the 44-country stage and was not changed by this integration.

The old scope44 regional OD job `4502953.pbs-7` finished with exit 1 before
scientific output. Its dependent global jobs have ended without useful results.
No queued job remained to cancel or replace.

## Work executed now

The new `06_统计检验与结果数据/recalc_20261030_scope49_country_rows/` directory
contains 20 combined country/district/sample row CSVs and one recomputed
49-country health country-statistic aggregate CSV, 626,079 rows in total. All
21 output hashes and row counts match `merge_manifest_49.json`; macOS native
iCloud metadata reported uploaded for every CSV, README and manifest.

The 49-country health aggregate was gated by independently reproducing the
archived 44-country aggregate from the 44-country input summary, matching all
282 rows and each metric within numerical tolerance. Original 44- and 5-country
tables were left untouched. Some five-country metadata labels absent from the
original five-country CSVs remain blank; no terrain gate string was invented.

## Remaining

The 49-country pooled node TGR requires recomputation from node-level records;
the existing 44-country health archive is cloud-only locally (1.9 GB compressed)
and was not downloaded for this task. Its 44- and 5-country pooled values cannot
be combined algebraically. Regional topology and international OD, global NI/CV
ranking, future rank stability, and restoration/medical interventions that use
globally selected roads require a new 49-country regional computation. The old
44-country regional attempt is not a ready 49-country job.