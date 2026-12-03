# Reviewer recalculation scope — 2026-10-30

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

The user explicitly deferred **all experiments, aggregates and new transfers** for
Congo (Republic), Gambia, IvoryCoast, Swaziland (Eswatini) and Tanzania. These five
will be reconsidered after the other 44 countries. **CongoDR remains included.**
Do not restart terrain recovery or transfer any of these five as part of this batch.

The explicit cohort is `scope44.json` in the new run directory. Preserve the
original 49-country registry as provenance; do not silently label 44-country
results as 49-country or continent-wide results. Original `CentralAfrian` archive
folders map to the `CentralAfrican` speed/network country label.

## Active locations

- cx3: `<HPC_ROOT>/scope44-20261030`
- iCloud summaries: `africa pavement/06_统计检验与结果数据/recalc_20261030_scope44/`
- iCloud health/network/district packages: `africa pavement/02_derived_checkpoints/reviewer_recalculation/20261030_scope44/archives/`
- iCloud speed packages: `africa pavement/02_derived_checkpoints/road_speed/terrain_speed_scope44_20261030/archives/`
- iCloud manifests: `africa pavement/05_manifests/scope44_20261030/`
- Temporary Drive relay: `gdrive:africa_pavement_scope44_20261030`

The 44-country regional graph is rebuilt from only these countries' partitions;
excluded countries are not transit paths. The archived OD source is checked against
the full original scope before explicitly removing the five countries and WestSahara.
The resulting input contains **76 cities, 2,850 unordered OD pairs**. Connected-pair
counts must come from the completed graph, not this input count.

## Jobs initially submitted

- `4502952.pbs-7`: scoped speed/hash preflight (44 countries × 8 scenarios; passed)
- `4502953.pbs-7`: regional graph and fixed/rerouted OD
- `4502954.pbs-7`: physical road NI/CV, after regional graph
- `4502955.pbs-7`: regional percolation, after regional graph (parallel with NI/CV)
- `4502956[].pbs-7`: seven future ranking tasks, after NI/CV, concurrency 3
- `4502957[].pbs-7`: 46 restoration tasks, after NI/CV, concurrency 8
- `4502959.pbs-7`: eight balanced speed packages and Drive upload
- `4502965.pbs-7`: combined network/district package and Drive upload

Restoration has two budgets (0.1%, 1%), combined/NI/CV strategies and 200 random
seeds per budget, grouped into ten seeds per task. Current states must be read
from PBS and `submitted_jobs.json`, not inferred from this initial submission list.

## Completed locally

44 country network tables, 132 route-summary rows, 6,080 district rows, 264 health
sensitivity rows, and pooled TGR from **639,987** node records. Country quantiles,
population denominators and archive member hashes were checked. Negative modeled
pressure-minus-normal time changes are preserved and separately diagnosed.
Unresolved figure normalization formulas remain undefined.

`hpc.analysis_scope` enforces an exact country list. Existing strict 49-country
behavior is retained unless an explicit scope is supplied. Targeted scope, OD,
network and health tests passed (13 tests).

The original workbook on Desktop was updated in its existing J column. Columns
A:I, their styles, row heights, merges and freeze panes were checked unchanged.
No spreadsheet rendering was performed. Do not update a separate checklist.

## Transfer and cleanup rules

Use compressed bulk packages. Verify archive SHA256 plus each member against the
inventory before declaring it locally archived. Confirm iCloud upload before
removing temporary Drive copies or remote originals. Keep remote speed inputs and
network inputs needed by outstanding dependent jobs. Do not delete a symlink's
source merely because its country's earlier task completed.

Old `completed48` / `terrain_speed_20261028` packages include four deferred countries
and are superseded for active analysis. Do not retransfer them or reuse their pooled
statistics; active statistics were recalculated from the 44-country cohort.

## Final scoped state and later separate five-country batch

All independent 44-country computations are complete: 352 speed products / 704
phase checks, 8,268 national OD pairs with matched-path exposure, 6,080 districts
and 310,080 percolation curve rows, 639,987 health nodes and 792 national medical
sensitivity rows (18 variants). Final results are 41 CSVs plus source/audit bundle.
Original XLSX J1:J33 uses the literal label “44国下”; no rendering was performed.

The recorded analysis scope deferred regional topology, international OD, global
NI/CV ranking, future global ranks, global restoration/random trials and medical
interventions requiring those global selections. Cheap descriptive pooled
statistics were recalculated from the 44-country cohort. Original normalized
percolation-gap provenance is still absent, so that field remains NA.

A separate user-authorized task subsequently started five-country recovery at
`five-repair-20261030` (PBS jobs beginning 4503285). Those jobs are independent;
do not cancel or modify them as part of 44-country cleanup, and do not include
their data in this fixed 44-country package. The source scope44.json records the
original cohort decision; current workflow policy is stored separately.

Health and network/district archives and the ~19 MB 41-CSV/source bundle have
confirmed iCloud uploads. All eight compressed speed packages reached the
approved temporary Drive relay; the local bulk download and full member-hash
verification process is running. Read its receipt before claiming completion.
The server's 44-country speed originals remain until iCloud confirms that batch.

44-country health expanded outputs were removed only after 220 member hashes and
iCloud confirmation. National/district cleanup uses a separate 1,056-member
receipt and retains Africa-layer partition inputs for eventual regional assembly.
Restore archived national health/network inputs before later full-cohort consumers.

Final transfer: all 10 raw packages are local in iCloud folders, 14,588,498,764 bytes, 2,508 member hashes PASS. Speed cloud upload is NOT confirmed: native iCloud reports NSCocoaErrorDomain 4355; remote speed originals and temporary Drive relay remain. No additional speed cleanup was performed.