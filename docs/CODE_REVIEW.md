# Code review and repository changes

Review date: 2026-12-03. Scope: the supplied working tree, including changes already
present before this review, plus the latest fetched `origin/main`. Scientific
verification was limited to source review and small fixtures; no complete data run
or Results-number audit was requested or performed.

## Code integrity

The code is now installed from `src`, with `result1`, `result2`, `result3`,
`sensitivity`, preprocessing, HPC, figures and shared utilities as importable
packages. Tests are under `test`. References in scripts, tests, PBS and current
documentation were migrated together; historical artifact names are retained.
A file inventory records the reviewed public source tree without absolute paths.

Corrections include:

- Protected endpoint snapping is shared by older graph builders. Normal and
  stressed graphs independently choose the fastest parallel physical road;
  fixed-baseline path costs retain the selected baseline road's stressed weight.
- Healthcare unreachable fractions use population rather than node counts.
  Weighted Gini no longer rounds and repeats population. Undefined TGR is retained
  as undefined rather than filled with a plausible-looking value.
- Terrain and climate caches include source hashes, shapefile attributes and
  processing code. Unknown slope/curvature no longer silently becomes zero.
  Rotated CORDEX coordinates are rejected if geographic latitude/longitude is
  absent. Ten-year windows and full ordered monthly coverage are checked.
- Production cohort finalizers require 49 unique countries unless an explicit
  reduced scope is provided. Capital classification has deterministic precedence;
  selected national layers must have a national-capital node.
- Legacy percolation now uses physical-road multiplicity, fixed original origins
  and node denominators. C++ predecessor traversal checks indices before access.
- Scientific validation remains active under optimized Python rather than relying
  on removable `assert` statements. Source assertions were converted to explicit
  validation; tests still use ordinary assertions.
- A missing ten-nearest-node facility-table builder was added for Supplementary
  Methods S11. It is separate from nearest-facility catchment allocation.
- A figure fallback that copied one prose-derived overlap table across future
  horizons was removed. Missing horizon-specific measurements now stop plotting.
  Missing external basemap-composition helpers were replaced by in-repository
  rendering/composition for the road map.
- PBS templates use explicit code/interpreter roots and module execution. Submit
  wrappers pass the required roots, and the speed wrapper no longer bypasses
  input-aware cache validation.

## Configuration, download and transfer

The project declares Python compatibility, pinned direct dependencies, development
tools, a tested dependency closure and a CI workflow using the same setup. Optional
system tools and the archived cluster environment are distinguished in
`REPRODUCIBILITY.md`. An editable package installation succeeded. Dependency
resolution from the lock succeeded without conflicts on the reviewed platform.

A manifest-driven HTTPS downloader checks concrete URLs, sizes, hashes and safe
relative paths. Collectors check archive members and copies, retain sources by
default and distinguish local verification from independent cloud acknowledgement.
Private upload helpers are no longer required. These paths were checked with
fixtures; live remote transfer and provider synchronization were not exercised.

## Paths, privacy and wording

Personal storage roots, local machine paths, cluster usernames/hosts, private
folder IDs and account-specific upload helpers were replaced by environment
configuration or visible placeholders. Runtime host labels default to `<RUN_HOST>`
instead of collecting a computer name. Public dataset identifiers, citations and
repository provenance are retained. Relative paths and system font/binary locations
are not personal data roots.

Current files were searched for personal path/account patterns, credentials,
unresolved implementation scaffolding and assistant/conversation-style language.
Comments were made technical and historical notes labelled as historical. Generic
placeholder roots in public examples are deliberate; missing scientific evidence
is documented rather than disguised with invented values. Wording cannot establish
whether a text was originally written with AI assistance.

Old branches and Git history are retained. Sanitizing the current tree does not
remove personal paths or author metadata from those older commits. Existing commit
subjects were checked for explicit assistant attribution; history was not rewritten.
Local manuscript-review directories from other work are ignored and left intact.
The two document deletions already present at the beginning were preserved; no
external manuscript files were deleted or changed.

## Checks

The final verification record is `review_checks.json`. It includes Python syntax,
formatting, configured Ruff checks, the fixture suite, shell syntax, structured
configuration parsing, local documentation links and public-tree privacy checks.
The configured Ruff scope detects syntax and unresolved-name classes; it is not a
proof of semantic correctness. Tests cover real failure modes, including parallel
road identity, cache invalidation, population denominators, unsafe downloads,
duplicate archive members, missing geographic coordinates and fabricated curve
fallback prevention.

Warnings from geographic-centroid compatibility and deliberately broad GeoPackage
metadata fixtures remain visible. The original terrain centroid convention was
preserved for reproducibility; it is not a new claim of geodesic centroid accuracy.
Publication figure layout, full 49-country execution and historical artifact
identity were not revalidated. Material Methods discrepancies are listed in
`METHODS_CODE_AUDIT.md`; this review does not grant an unconditional scientific
release approval.
