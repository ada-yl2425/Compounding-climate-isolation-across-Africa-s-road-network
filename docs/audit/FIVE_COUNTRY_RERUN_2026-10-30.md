# Five repaired countries: submitted run, 30 October 2026

> 历史审计记录：状态和代码定位以记录日期为准。本文不构成当前执行指令；当前方法与代码对应关系见 [方法核对](../METHODS_CODE_AUDIT.md)。

The current user request authorizes the five countries that were previously
deferred. Historical instructions in the pasted conversation are context. This
batch does not change the existing scope44 run or the workbook.

## Existing 44-country work

Live PBS inspection found one active 44-country job: `4503271.pbs-7`,
`s44_single_post`, transferring previously calculated archive packages. The speed
independent audit (`4503176[]`) and original-versus-new comparison (`4503215`)
completed with exit status zero. National network, district and healthcare
calculations had already completed. Regional graph/OD, global NI/CV rankings,
future ranking stability and restoration experiments remain explicitly deferred
by `scope44-20261030/crosscountry_deferred.json`. Older failed audit attempts were
superseded. A read-only live snapshot is saved with this run's iCloud manifests.

Update at approximately 10:35 Beijing time: `4503271.pbs-7` has now finished
with exit status zero. No scope44 job remains active. This confirms the transfer
job ended successfully; it is not a new scientific computation or a claim that
every iCloud upload acknowledgement has been checked by this run.

## Dependency order and isolation

Run root:
`<HPC_ROOT>/five-repair-20261030`

1. Input and environment preflight: `4503284.pbs-7`, PASS.
2. Each country's terrain and eight baseline/future speed products run in parallel.
3. Each country releases its own national network and district network after its
   speed job, independently of the other four countries.
4. Healthcare runs after that country's national network; population/facility
   inputs were already verified and are reused read only. The healthcare audit
   follows and verifies routing, population conservation, facility clustering,
   baseline groups, coverage units and the full 18-variant routing grid.
5. Eight independent scenario speed audits and matched old/new road comparisons
   follow the five speed jobs. The audits include 10/12/14 IRI target floors and
   twelve-step road examples.
6. Two bulk package jobs run as their own prerequisites finish. The transfer
   process verifies each complete archive and all members before reporting a
   local iCloud receipt.

All output directories, PBS names, status records, archives and iCloud paths are
separate from scope44. Existing FRST, C05 and climate inputs are never rewritten.
The cohort is explicitly five countries. It is not presented as a 49-country
aggregate. Cross-country topology, global rankings and intervention choices are
not submitted by this batch; they require the completed five and a subsequent
combined-cohort decision.

| Country label | Speed | National network | District network | Healthcare | Healthcare audit |
| --- | --- | --- | --- | --- | --- |
| Congo (Republic) | 4503286 | 4503287 | 4503288 | 4503289 | 4503290 |
| Gambia | 4503291 | 4503292 | 4503293 | 4503294 | 4503295 |
| IvoryCoast | 4503296 | 4503297 | 4503298 | 4503299 | 4503300 |
| Swaziland (Eswatini) | 4503301 | 4503302 | 4503303 | 4503304 | 4503305 |
| Tanzania | 4503306 | 4503307 | 4503308 | 4503309 | 4503310 |

All IDs above have suffix `.pbs-7`. Scenario speed audits are
`4503311`–`4503318`, original/new comparison is `4503319`, speed packaging is
`4503320`, analysis packaging is `4503321`. Total: 37 submitted jobs including
the preflight. Tanzania has 32 GB for speed and 64 GB for national/district
networks; the other speed jobs use 16 GB. The updated terrain algorithm batches
sampling and limits local gap searches. A broad terrain exclusion above 1% is
rejected rather than silently released.

## Input and code provenance

Repaired slope SHA256:
`6a6f27975fd6c26241110ea0387c6933387a790a30919def048ecc6514a20960`.
The remote run has its own copied TIFF and repaired-source manifest. It does not
read `terrain-pilot-v1/africa_slope_1km.tif`. Elevation is not used by the speed
production script; curvature is calculated from the original road geometry.

Final computational code snapshot SHA256:
`b1b7ab5e7e1bb065a793252a904e213b8e3a41614560c9f2d7bf6a8b9e48c6f4`.
`code_snapshot.json` inventories all 75 Python source files. The initial
preflight snapshot is separately retained in `preflight_code_snapshot.*` because
the status/collection utilities and finalization wiring were added afterwards.
`deployment.tar.gz` is the initial deployment record; `code_snapshot.*` is the
canonical computational source. No Git commit is claimed for local uncommitted
changes. The input inventory records SHA256 for source shapefile components,
country boundaries, population checkpoints, facilities, cities and all climate
files. The historic Tanzania identity QC had one invalid source geometry; the
new terrain eligibility rejects invalid source geometry explicitly.

## Traceable status and iCloud return

Under the run root:

- `submitted_jobs.json`: exact job IDs, prerequisites, resources and submission times.
- `config/job_plan.json`, `jobs/*.pbs`: the plan and submitted PBS scripts.
- `status/<stage>_<country>.json`: start, finish, host, PBS ID, status and error.
- `logs/<stage>_<country>.log`: the computation output.
- `input_inventory.json`, `code_snapshot.*`: reproducible inputs and code.
- `archives/{speed,analysis}5.*`: two compressed bulk packages and inventories.

Under iCloud `africa pavement/`:

- `05_manifests/five_repair_20261030/`: job list, current PBS/product snapshot,
  code snapshot, transfer state, transfer log and archive verification receipts.
- `02_derived_checkpoints/road_speed/terrain_speed_five_repaired_20261030/archives/`:
  compressed speed products and audits.
- `02_derived_checkpoints/reviewer_recalculation/20261030_five_repaired/archives/`:
  compressed national/district/health products and audits.
- `06_统计检验与结果数据/recalc_20261030_five_repaired/`: small verified summary CSVs.

`src/hpc/collect_five_country_run.py` is a finite background transfer process for this
submitted run. It uses the already authenticated SSH control socket and retries
temporary failures. Its PID and command are in `collector_process.json`. It stops
after both packages verify or after 48 hours. If the Mac sleeps or the SSH login
expires, jobs and archives remain on cx3 and collection can resume with the same
script and a valid control socket. A local iCloud receipt confirms local archive
and member integrity; cloud upload acknowledgement is kept as a separate state.
No remote results are deleted by this process.

Read-only live status command (while the existing login remains valid):

```sh
ssh -S /tmp/africa-pavement-cx3.DSRqnx/control cx3 \
  'python3 <HPC_ROOT>/five-repair-20261030/code/src/hpc/five_country_status.py --root <HPC_ROOT>/five-repair-20261030'
```

Submission does not imply completion. Current state is the timestamped
`job_status_snapshot.json`; archive completion is the verified receipt. The XLSX
and checklist were not updated in this request.

At the 10:35 status check, Congo and Gambia had generated all eight speed products
and their speed jobs finished normally. IvoryCoast and Swaziland speed jobs were
running; Tanzania speed was queued. Independent speed audits and downstream
network/health results were not yet complete. The local collector's actual script
hash is recorded in `collector_process.json`; its timeout/retry handling was
strengthened after the computational snapshot was frozen.

## Follow-up at 17:34 Beijing time

All five speed jobs and all eight independent speed audits completed normally:
40 speed products, 80 independent-check rows, 240 IRI-floor sensitivity rows and
6,720 twelve-step sample rows. The speed package is 857,066,727 bytes, SHA256
`437f3877be7c949bb817be043f38ba56d6eb2cc703f90bd8bfb0c6c18069c99f`.
The package and all 208 inventoried members were verified locally. Native iCloud
resource status confirmed `UPLOADED speed5.tar.gz` at approximately 17:29.
Five district jobs and four national network/health/audit chains also passed.

Tanzania's original national job `4503307` failed on the missing speed for
`Tanzania_road_27675`. This feature was rejected by terrain geometry eligibility,
but national graph preparation had omitted the same filter. National preparation
now excludes invalid, empty and non-line source geometry before the speed join,
retains all original pre-filter road IDs and records the exclusions in each
partition's `invalid_source_geometry.csv`. Five network regressions passed in
26.53 seconds under PBS job `4503997`.

Revision 2 code snapshot SHA256:
`6804ef1a09c9fcab381f105bfe319e6ec74eca07bc6bf952d8ee3b9cf222ba40`.
Original code and failed job/status/log records are retained in
`code_snapshot_v1.*` and `attempts/20261030_initial_tanzania_failure/`.
Only the Tanzania downstream chain is resubmitted: national network `4504007`,
health `4504008`, healthcare audit `4504009`, full analysis package `4504010`.
The completed speeds, districts and other four-country chains are retained.
The analysis relay job is `4504028` and depends on the completed analysis package.

Large SSH transfers stalled intermittently. Bulk Drive relay is used for the
archives, and SSH is used for small job/configuration records. The currently
verified receipts, transfer state and live PBS snapshot in iCloud supersede the
earlier submission-time status paragraphs. The workbook remains untouched.

## Completed return at approximately 17:53 Beijing time

All 40 current job records (37 original logical tasks, the added geometry
regression and two bulk relays, with four failed/unrun tasks replaced by retry
IDs) are finished with exit status zero. Tanzania national, healthcare and
healthcare audit jobs passed. Nine invalid source geometries were excluded in
the national graph; the full exclusion CSV and original IDs are preserved. The
national graph has 360,463 physical roads and no explicit terrain exclusions.

Both archives are locally verified and native iCloud metadata reports UPLOADED:

| Archive | Bytes | Verified data/record members, excluding inventory |
| --- | ---: | ---: |
| speed5.tar.gz | 857,066,727 | 208 |
| analysis5.tar.gz | 326,709,898 | 269 |
| Total | 1,183,776,625 | 477 |

Analysis archive SHA256:
`b35a7a79890522bbe60df5c1db75b3e660637b8b4fe6f64a8637bdd104ff531d`.
Both embedded inventories were also verified. Eighteen summary CSVs are expanded
in the existing five-country summary directory, including 351 district rows,
30 healthcare main/snap/sample rows and 90 fully routed healthcare sensitivity
rows. `RETURN_VERIFIED_20261030.json` records the exact paths, hashes, counts,
current job snapshot and cloud acknowledgements. Remote originals remain in
place, global topology/ranking experiments remain deferred, and no workbook was
edited by this run.