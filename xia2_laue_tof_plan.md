# xia2.laue_tof — neutron Laue time-of-flight pipeline

## Status (2026-12-02)

Runs end to end: import → find_spots → index → refine → tof_integrate → combine
→ cosym → export → unmerged MTZ → dials.lambda_norm → dials.scale → lawless
`ONLYMERGE` (or lawless alone) → report. What is left is tuning,
tests and docs, not structure.

| file | what it is |
|---|---|
| `Modules/Laue_TOF/laue_tof.py` | `*Params` dataclasses, `setup_from_phil`, `run_xia2_laue_tof` |
| `Modules/Laue_TOF/laue_tof_phil.py` | the phil scope |
| `Modules/Laue_TOF/data_integration.py` | the step functions and `run_data_integration` |
| `Modules/Laue_TOF/laue_tof_mtz.py` | finishes dials.export's unmerged MTZ + `validate_unmerged_mtz` |
| `Modules/Laue_TOF/laue_tof_dials_scale.py` | the scale step, `scaling.program=dials` (default) |
| `Modules/Laue_TOF/laue_tof_lawless.py` | the scale step, `scaling.program=lawless` |
| `Modules/Laue_TOF/laue_tof_report.py` | the report step |
| `Modules/Laue_TOF/util.py` | `report_timing` (copied, never imported from SSX), `result_files` |
| `cli/laue_tof.py` | the command, registered in `setup.py` |

### Done

| commit | date | what |
|---|---|---|
| `6d4103bc` | 12-02 | scaling by `dials.lambda_norm` → `dials.scale`, merged by lawless `ONLYMERGE`; lawless alone is `scaling.program=lawless` |
| `d92ccddf` | 11-02 | `cosym` step and `reference_dataset`: one indexing convention across exposures |
| `efd855e9` | 10-09 | `d_min`/`d_max` redefined as a cut on integrated reflections |
| `48e54cc5` | 10-08 | whole run processed together; `joint_indexing=False`; refine at `hierarchical`/level 1 |
| `816b6d56` | 10-08 | `max_cell` always fixed; `max_cell_fallback` = 150 Å |
| `000554d0` | 09-26 | ISAW `.DetCal` calibration at import |
| `d62b2300` | 09-24 | integrate to the geometric limit; Lorentz hard-coded on |
| `94ad4a4b` `863a78db` `1e7cce04` | 09-21 | scaling tail, unmerged MTZ, report |

### Next, in order

1. **Rank indexing solutions on more than RMSD.** `data_integration.py` keeps the
   best accepted attempt by median RMSD; the study calls for the geometric mean of
   indexed count, fraction and RMSD. The 50-bin rubredoxin case is why: `fft1d`
   finds 1.57 px on ~1300 of 9102 spots and `min_indexed_fraction` (0.25) rejects
   it, the denominator being mostly junk. Probably means judging the fraction over
   a resolution range the data support.
2. **Extend the ladder past `indexing.method`** to the threshold algorithm and
   `min_spot_size`. A `min_spot_size` rung needs `dials.find_spots` re-run, which
   the ladder does not currently do.
3. **Warn when a cell is up against `max_cell`.** Fixing the default moved the
   failure rather than removing it: a cell longer than the fallback still
   truncates silently.
4. **Tests, then docs.** 3 tests, all gated on a MANDI file that may be absent; no
   SXD case, no `doc/sphinx` page. The multi-exposure
   `imageset_id` bookkeeping is tested only by hand.
5. **Re-add TOF binning** as a step that does not classify input on the pipeline's
   behalf.
6. **Metric symmetry from `dials.refine_bravais_settings`** when no `space_group`
   is given. Scaling takes the symmetry from whatever the experiments carry; nothing checks it any more.
7. **Rerun part of a finished run**, e.g. integration onward from its
   `refined.expt` with other settings, instead of starting from import.
   `workflow.steps` can only stop a run early: import always runs, and
   everything goes into one `processing/`, which a rerun would overwrite. Needs a
   layout first: where a rerun's files
   go, how it records which run and step it started from, and what its
   `results/` holds. Comparing integration and scaling settings on MANDI
   (2025B, 2026-11-11) took a full rerun each time, ~25 min.

### Testing convention

Pass the cell and symmetry; it is rare not to know them in a Laue-TOF experiment.
For the NMX rubredoxin simulations the truth is in the McStas input
`Rubredoxin_solvent.lau`: `P 21 21 21`, `34.375 35.183 43.994 90 90 90`. PPase is
`C 1 2 1 106.1 95.5 113.7 90 98.1 90`; MANDI CuZnSOD is
`P 65 2 2 65.73 65.73 151.88`. It matters: blind, the 50-bin rubredoxin data
returns a halved cell (a = 17.2 Å) at 8.42 px; with the cell given, the full
`34.70 35.56 44.42` at 1.57 px.

## Context

xia2 had no neutron Laue-TOF support: existing pipelines assume one scalar
wavelength per sweep and `load_imagesets` keeps only rotation sequences. Laue-TOF
is polychromatic — each reflection's wavelength comes from its arrival time, the
beam is a `PolychromaticBeam`, and intensities need normalising by an incident
spectrum (vanadium), background (empty run) and absorption.

**Experiment shape**: one crystal, several **stationary** exposures at different
settings. Each exposure is a full Laue-TOF measurement (a stack of TOF bins, one
`ImageSequence`) with the crystal still — the contrast with rotation
crystallography. The whole run goes through the DIALS steps together, then combine
→ dials.lambda_norm → dials.scale → LAWLESS merge, or unmerged MTZ (dials.export)
→ LAWLESS.
Instruments: ISIS SXD (the only public
`dials_data`), MaNDi, ESS NMX.

DIALS supplies the TOF toolchain, scaling included; this wires it into one command.
A locally built LAWLESS (the Laue branch of aimless) is the alternative scaler.

## Decisions

- Scaling defaults to `dials.lambda_norm` → `dials.scale`, merged by lawless
  `ONLYMERGE`, which also gives the merging statistics: `dials.merge` cannot read
  a `PolychromaticBeam`. `scaling.program=lawless` is the alternative.
- Vanadium and empty runs optional but recommended; corrections skipped if absent.
- SHELX HKLF2 of the unscaled combined data is a checkpoint; the scaled MTZ is the
  deliverable: `scaled.mtz` merged by lawless, beside `scaled_unmerged.mtz`
  (from dials.scale, or lawless).
- Indexing defaults come from the NMX study, not DIALS' own, and indexing is a
  **retry ladder with an acceptance test**, not one call.
- Formats: `FormatISISSXD`, `FormatMANDI`, `FormatESSNMX`. The `*Laue` variants are
  for TOF-flattened data and are out of scope.
- `refine_bravais_settings` stays a toggleable, informational step.
- Local lawless build — the path is phil-configurable.
- Input: `expand_images` turns `image=` wildcards, `template=` #s, `directory=`
  and bare filenames into one file per exposure, in numeric order, before import.
- Layout: every program runs in `processing/`; at exit, even after a failure,
  `result_files` copies the logs to `results/` as `01_…`, `02_…` in run order,
  beside the data files and the report. xia2's `LogFiles/`/`DataFiles/` are unused.
- No POINTLESS: dials.export's MTZ is already sorted and in the asymmetric unit, and
  lawless reads it directly. Symmetry is known in these experiments; when it is
  not, `dials.refine_bravais_settings` will supply it, not pointless.

## DIALS facts worth knowing

- `ExperimentList.all_tof()` / `all_laue()` identify this data. Assert `all_tof()`
  after import.
- **Avoid `FormatMANDILaue` / `FormatESSNMXLaue`**: they read the `laue_data` group,
  flattened in TOF, which is a different problem. Their `understand()` keys on
  `"laue_data" in …detector_panel_0`, so a file holding both groups can be claimed
  by the wrong one. `FormatESSNMX_McStas` is for the superseded McStas format;
  current McStas output is identical to real NMX data.
- `dials.find_spots` auto-selects `TOFSpotFinder`.
- `dials.tof_integrate` options live under `corrections{}`, not top level, and
  `corrections.lorentz` **defaults to False**.
- **`dials.export format=mtz` handles TOF from dials-dev `df7802f4e`**: one batch
  per experiment, `LAMBDA`, `PANEL`, `TOF`. `LDTYPE = 3` from
  `12f9cdc1d`. `PHIRANGE = 0`, so lawless drops `SECONDARY`, which neutron data do not need. Every batch carries
  the same `ALAMBD`; the report takes each band from `LAMBDA` instead.
- SHELX `composition` is `small_molecule.composition` since DIALS #3269.
- `dials.export format=shelx` takes the batch from `imageset_id`, which is 0 in
  every per-exposure file — the combine step renumbers it.
- `dials.tof_integrate` leaves **no record of the Lorentz correction**: it
  multiplies intensities in C++ and writes no column or flag, only a log line. So
  the integrate step stamps a `lorentz_applied` column, which survives combine and
  export.

## Gotchas found on real data

Each cost a session; none is visible from the code.

- **`joint_indexing` must be passed explicitly.** A TOF experiment has a goniometer
  and a scan over its bins, so `is_still()` is False; with >1 experiment
  `joint_indexing=Auto` takes the all-rotation branch and aborts. Hard-coded False.
- **`dials.index` output cannot be read positionally.** With `joint_indexing=False`
  it indexes in a process pool and extends the experiment list inside an
  `as_completed` loop, so order is completion order, and failures are dropped — the
  list is shorter than the input, in an arbitrary order. `imageset_id` is reliable
  (DIALS resets it to the original index); everything maps back through it.
- **A rung that solves nothing writes a column-less reflection table**, which raises
  `DXTBX_ASSERT(it != end())` when asked for a flag.
- **`dials.tof_integrate` assumes one detector shape and TOF binning** for the set,
  reading `image_size`/`tof_size` from `experiments[0]`. Two reductions of one run
  at 50 and 100 bins import together without complaint, so import rejects that.
- **`panels=hierarchical` is a no-op without a level.** The NMX hierarchy is flat
  (three panels on one root group), so level 0 is the whole detector as one body —
  16 parameters, identical residuals to `automatic`. Level 1 reaches the panels, 28
  parameters, per-panel RMSD 0.32 px.
- **Refinement fixes panels it cannot parameterise** (`auto_reduction.action=fix`).
  Level 1 on MaNDi is 40 panel groups × 6 parameters against ~100 spots per
  exposure; hCAII keeps 37 of 40 at their DetCal positions and refines to
  0.7–1.3 px.
- **Mixed panel pixel sizes need `separate_independent_sets=False`.** Each
  exposure has its own detector, so dials.refine runs one job per exposure and
  recombines them through a per-experiment RMSD table it leaves empty when panel
  pixel sizes differ: `IndexError` at `refine.py:510`. The refine step passes it
  whenever they differ — iBIX, and MaNDi with a DetCal. One job: 30 TIM
  exposures, 4470 parameters, 7 min.
- **A DetCal is more than panel positions.** WIDTH/HEIGHT give the pixel size
  (MANDI 2025B: 0.628 mm against dxtbx's 0.618) and the `7` record gives L1
  (30.074 m against 30.000). On a C2 protein, positions alone refined to
  1.3–2.5 px with 35–55 % indexed; all three gave 0.9–1.3 px and 66–80 %.
- **`max_strong` is per exposure**, since the predictor assertion it guards is
  reached per refinement job (`dials.refine` refines each exposure separately and
  recombines).
- **`spotfinding.d_min`/`d_max` cannot exist.** A DIALS resolution cut is a pixel
  mask built from a `ResolutionMaskGenerator`, which needs a fixed `s0` that a
  `PolychromaticBeam` lacks (`PolychromaticBeam has no fixed s0`, `beam.h(741)`),
  and a Laue-TOF pixel's resolution depends on the wavelength that arrived there.
  Top-level `d_min`/`d_max` therefore cut the **integrated reflections** in
  `combine`, by their own `d`, before export, MTZ and scaling. Deleting the names
  instead was worse: phil resolves an unambiguous suffix, so `d_min=1.8` silently
  became `integration.calculated_d_min=1.8`.
- **`max_cell` must never be left to DIALS.** On rubredoxin the nearest-neighbour
  estimate gave 23.3 Å for a 44.1 Å axis and returned a halved cell that passed
  every acceptance check — right space group, 0.59 px, 31 % indexed. It is always
  fixed now: `max_cell_multiplier` × the longest edge of a given cell, else
  `max_cell_fallback` = 150 Å. Verified at 150 on rubredoxin (34×35×44) and PPase
  (primitive 71.7×71.7×114.5, where the estimate happens to land at 149.4 Å).
- **MANDI's `c` is 151.88 Å**, longer than the fallback — it supplies a cell, so the
  derived rule covers it, but a MANDI-like run indexed blind would not be.
- **`FormatMANDI` hard-codes a 2.0–4.0 Å band** where the histogram gives 1.92–4.08,
  which alone moves its geometric `d_min` from 1.066 to 1.027 Å. So the wavelength
  range is derived from the scan, not from `beam.get_wavelength_range()`.
- **`min_spot_size` 15 is tuned for NMX and is too big for MANDI**, where it
  discards 59 % of 558 spots. On NMX it discards 99 % of 187 300 and leaves 2296,
  which is not a problem. The step reports the fraction and advises only when few
  spots survive.
- **TOF binning changes what indexes.** Blind, rubredoxin gives the full cell at 100
  bins and a halved one at 50 and 200 — `max_cell` does not rescue it, a known cell
  does. Binning is a parameter, not a default.
- **A calculated pass integrates the beamstop shadow.** The NMX McStas instruments
  put a 6LiF beamstop 5–15 mm behind the sample (r 3.5 mm), shadowing 2θ < ~35°.
  Spotfinding finds nothing there, but prediction does: on rubredoxin, I/I_true is
  0.001–0.06 below 30° and 0.44 at 30–35°, still at I/σ 5–22 because McStas
  weights give tiny variances. CC½ fell from 0.95 (observed) to 0.42 and the GPR
  length scale to 0.039 Å. `min_two_theta` cuts by each reflection's `s1` in
  `combine`, alongside `d_min`/`d_max`.
- **Identical `image=` values are deduplicated by phil**, and `resolve_paths`
  resolves symlinks, so two links to one file become one path but still two entries.
  Use real copies to fake a multi-exposure test.

### Two DIALS defects

1. **`known_symmetry.A_matrix` corrupts a centred cell.** The indexer expects a
   primitive-setting crystal; the conversion in `known_orientation.py` assigns to
   the loop variable and is discarded, while `_apply_symmetry_post_indexing`
   converts an already-centred cell again (`C 1 2 1 106.1 96.1 114.4 · 98.1` →
   `184.1 158.6 102.1 · 90`). Convert in the caller, which makes the missing
   conversion a no-op; the acceptance test's cell check would catch a fixed DIALS
   converting twice.
   ```python
   cb_op = crystal.get_space_group().info().change_of_basis_op_to_primitive_setting()
   A = crystal.change_basis(cb_op).get_A()
   ```
2. **TOF predictor assert on large spot lists** — around 40 000 reflections trips
   `DIALS_ASSERT(table.nrows() == h.size())` in `reflection_predictor.h` during
   refinement. Hence `max_strong`.
3. **`dials.cosym reference=` fails on a `PolychromaticBeam`**: `cosym.py:126`
   averages `expt.beam.get_wavelength()`, which raises "PolychromaticBeam has no
   fixed wavelength". Not fixed here; see [Indexing consistency](#indexing-consistency).

Also unfixed: the TOF profile fit runs in a `ThreadPool` worker that catches
nothing, so any throw kills the process rather than one reflection. That is what
the ellipse-mask defect (`compute_weighted_ellipsoid`, "Values must not all be
zero") rides on — use `mask=seed_skewness` on sparse data.

## Indexing consistency

Each exposure is indexed alone, so where the lattice allows an indexing ambiguity
(a ≈ b, or a symmetry lower than the lattice's), exposures can come out in different
conventions. Nothing downstream notices: lawless merges them and only the statistics
suffer.

Found on MANDI Rubisco (`C 2 2 21`, 157.0 157.2 201.3): batches 1, 401, 801 and 1101 of
12 were indexed a↔b relative to the rest. Pairwise batch CC on shared reflections was
0.63 as indexed against 0.15 swapped (201/301), and the reverse across the two groups.
Reindexing them (coarse profile, 11 batches):

| | mixed | consistent |
|---|---|---|
| Rpim | 0.27 | 0.22 |
| ⟨I/σ⟩ | 2.3 | 2.8 |
| CC½ (CC½ > 0.3 limit) | 0.55 (3.04 Å) | 0.60 (2.91 Å) |
| neutron R-free vs the 8RUC model | 0.400 | 0.360 |

**`dials.cosym combined.expt combined.refl space_group=<given>`** finds the same split
on polychromatic data (18 s, 96 % of the variance on the first component) and its output
goes through `dials.export` and lawless unchanged. `dials.symmetry` is not a substitute:
it scores one dataset, and with no 00l measured it picked `C 2 2 2` over `C 2 2 21`.

The `cosym` step (`make_indexing_consistent`, between `combine` and export):

- Skipped with one exposure, or when the lattice's Laue group is no larger than the
  space group's (`lattice_symmetry.group`, max delta 5° as cosym uses).
- Runs `dials.cosym space_group=<the integrated data's>` and hands
  `symmetrized.{expt,refl}` to export. cosym keeps every column, the identifiers and
  `imageset_id`, so batches are unchanged.
- Reports each exposure's change of indices in the data's own setting, from
  `A_after⁻¹·A_before`; cosym's log gives it in the reduced cell (`x,-y,-z` for `k,h,-l`).
- **`reference_dataset=`** (MTZ, PDB or mmCIF) is passed as cosym's `reference` only if
  its space group (same Hall symbol, so same setting) and cell (5 %, 5°) match the
  integrated data. Otherwise a warning, and cosym runs without it.
- **Without a reference the convention is arbitrary but consistent**: that of the
  exposures cosym left alone. On Rubisco it matched the X-ray data; the other choice
  gives neutron R-free 0.419 instead of 0.364, so for joint X/N refinement check it.
- **A matching reference still fails today** (DIALS defect 3). The step warns with
  cosym's error and reruns without the reference, so it starts working when DIALS is
  fixed.

## Indexing defaults (from the NMX study)

Source: `~/ppase_allconfigs/NMX_indexing_{recommendations,study}.html` (PPase,
`C 1 2 1`, 4172 trials over eleven simulated NMX layouts at two binnings, DIALS
3.30 + optuna), plus `~/ppase_allconfigs/cco` (CcO, `P 21 21 21`, 182 204 178).
Per-run recipes in `configN/opt_NNbins/best*/`; every trial in `results.jsonl`.
The search took datasets that autoindex from 4 of 22 to 15 of 22, and best RMSD
from 2.3 px to 0.59 px. **These numbers were measured on 3.30, not dials-dev.**

| parameter | DIALS default | here | why |
|---|---|---|---|
| `min_spot_size` | 6 | **15** | the largest single improvement: RMSD 2.3 → 0.6–0.8 px, at some cost in count |
| `threshold.algorithm` | `radial_profile` | **`dispersion_extended`** | wins on four of six near PPase layouts; `radial_profile` wins more often on CcO, so a default, not a rule |
| `indexing.method` | `fft3d` | **ladder** `fft3d` → `real_space_grid_search` → `fft1d` | `fft1d` was the finding: the only method that indexed the 1 m layouts, its 1-D projection not needing a populated 3-D grid |
| `max_cell` | Auto | **always fixed** (see Gotchas) | NN estimation is unreliable on sparse spot lists; every difficult-layout success used a fixed value |
| `outlier.algorithm` | `auto` | **`mcd`**, iqr 0.8, `separate_panels=True` | distant layouts carry a heavy residual tail (p99/p50 47.6 against 8.9) |
| `d_min_start` | Auto | **4.0** | helps the difficult layouts, immaterial for the near ones |

Consequences:

- **A ladder, not a recipe.** Near the boundary, success is a rare event rather than
  a property of the data: config8 landed 2 acceptable solutions in 212 trials,
  config11 4 in 190. One recipe will fail on indexable data.
- **Accept on more than "it indexed".** Maximising indexed fraction alone picks a
  small clean spot list (88.7 % of 909 beating 72.1 % of 2837), and an a↔b swap can
  index 1988 reflections on the wrong cell. Rank on count, fraction and RMSD
  together — **still outstanding**, Next 1.
- **Seed from a sibling.** Every exposure is the same crystal, and six NMX
  configurations indexed independently agreed on orientation to 0.04–0.09°. Seeding
  also rescues layouts that never autoindex: config7 and config9 gave nothing in
  480 and 330 de-novo trials but process normally when seeded. So "did not index"
  is a routine outcome — seed, log it, carry on.
- **Binning is a parameter.** PPase indexes better coarse (50) and integrates
  better fine (200); large-cell CcO prefers 200 for both (indexed fraction
  0.70–0.84 against 0.24–0.58). A layout that fails at one binning is worth
  retrying at the other.

## Resolution: observed, then calculated

`integration_type=observed` integrates only the indexed spots — a few hundred of
the tens of thousands the geometry reaches. `calculated` integrates every predicted
reflection out to a limit, defaulting to the geometric one: `d = λ / (2 sin θ)` at
the shortest wavelength and largest scattering angle any pixel sees, which nothing
can be recorded beyond.

| | wavelengths | 2θ max | geometric d_min | predicted | observed |
|---|---|---|---|---|---|
| NMX config1, 50 bins | 1.87–3.54 Å | 134.0° | **1.016 Å** | 93 304 | 1359 |
| MANDI CuZnSOD, 50 bins | 1.92–4.08 Å | 139.3° | **1.027 Å** | 82 630 | ~230 |

- **Both passes always run** under `calculated`: the observed pass chooses the
  method and mask at a hundredth of the cost of comparing them over 93 000
  shoeboxes, and its output stays on disk as a checkpoint.
- **Cost guard `max_predicted`** (250 000), counted with `TOFReflectionPredictor`
  before any shoebox is extracted, and a run over it stops with the d_min that
  would bring it under. Found by prediction, not from `d^-3`: a Laue-TOF experiment
  does not record a sphere, so the analytic estimate is optimistic (2.69 Å against
  a true 3.31 Å).
- **The wavelength band bounds the calculated pass only.** An observed reflection is
  inside it by construction; a predicted one outside it would be integrated as
  noise. This is what protects MANDI, whose stated band is not its measured one.
- **Profile fitting a calculated pass is not worth it on MANDI**: `profile_1d_ibix`
  fits 98.9–100 % of observed spots but 55–61 % of everything predicted, so the file
  mixes two populations (42 887 observations with no profile value) and summation
  wins on every statistic. `min_profile_fraction` does not catch it — 58 % passes.
  Use `method=summation` for calculated passes until the 1D profile parameters are
  tuned.
- Cut afterwards on CC½ at scaling. Re-merging costs nothing; re-integrating costs
  everything.

## Integration choices

- `dials.tof_integrate` always writes `intensity.sum.*`; a profile method adds
  `intensity.prf.*` beside it. So "fall back to summation" is only for an outright
  failure, and both intensities reach the MTZ (`I`/`SIGI` and `IPR`/`SIGIPR`), a
  failed fit getting the missing-number flag, never a zero.
- `profile_1d_ibix` used to abort the run on small intensities
  (`DIALS_ASSERT(A >= min_bounds[0] …)`: `A` is fixed at 1.0 in normalised units
  while `max_bounds[0]` is `1e4 · intensity_max` in raw units, so the data's *scale*
  decided). **Fixed by [#3281](https://github.com/dials/dials/pull/3281)**, which
  bounds `A` by phil and corrects an inverted FWHM guard — that second half lifted
  the fit fraction on config3 from 11 % to 62 %. The fix is in `dials-dev` only.
- A profile run finishing is not the method working: `profile_3d_gutmann` completed
  having fitted 13 of 1359 reflections. Hence `min_profile_fraction` (0.5), below
  which summation is used.
- **The two masks give different data, not different metrics of it** (summation, one
  NMX orientation): `ellipse` 7.0 s wall, mean I/σ 36.5, 71.6 foreground px;
  `seed_skewness` 26.5 s, 59.6, 322.2 px. CC between the intensities 0.95. Higher
  I/σ is not proof of better, so `mask=both` integrates each way and keeps the
  winner by `mask_metric`, and the run is integrated in one call so every batch is
  treated alike.
- `dials.export format=shelx` refuses its own `intensity=auto` when both columns are
  present, so the export step always passes an explicit `intensity=`.

## Lorentz: exactly once

Either `integration.lorentz` (default Auto: on unless the other is) or
`scaling.lorentz` (lawless `LORENTZ`, 0.1.0+, `program=lawless` only); both True
is an error, and the
`lorentz_applied` stamp catches a second application at scaling. Both take
`sin²θ` only: `dials.tof_integrate` always gets
`corrections.lorentz_wavelength_power=0` (DIALS branch `tof-integration-combined`;
older DIALS rejects the parameter), and `LORENTZ` has no power.

Measured on MANDI CuZnSOD. `L = sin²θ/λ⁴`, and the halves differ:

- `λ⁴` is **degenerate with the wavelength normalisation** — lawless says so in
  `mtz_unmerge_io.cpp` — so it makes no difference whether it is applied or absorbed
  by `w(λ)`. The MaNDi reduction leaves it in deliberately, which is why its
  normalisation curve rises where ours falls.
- `sin²θ` is **not** degenerate: it sets relative scale between resolution shells,
  and nothing downstream supplies it. Applying it wins 12 of 20 shells and the outer
  shell (CC½ 0.500 against 0.457). Overall CC½ looks worse (0.786 against 0.927)
  purely because the correction re-weights the shells.

Consequence: intensities land ~1e-3 of counts. That once made pointless fail
(`NormaliseInRuns::apply Unused run 1`); lawless takes them at raw scale. Should a
rescale be needed, do it to the reflection table in `combine`, not the MTZ. The scale is not quite
neutral under `SDCORRECTION REFINE` (the `SdB·I` term): hCAII rejects 1043 outliers
against 854.

## Scaling tail (DIALS)

The default, `scaling.program=dials`, step `scale`:

```
dials.lambda_norm <cosym output> intensity_choice=<sum|profile> output.json=lambda_norm.json
dials.scale lambda_norm.expt lambda_norm.refl intensity_choice=<same> output.unmerged_mtz=scaled_unmerged.mtz
lawless HKLIN scaled_unmerged.mtz HKLOUT scaled.mtz XMLOUT lawless.xml <<EOF
RUN 1 BATCH <first> TO <last>
PROBE NEUTRON
ONLYMERGE
ANOMALOUS OFF
OUTPUT MERGED
EOF
```

- DIALS #3319 (`dials.lambda_norm`, GP fit of `w(λ)` to leave-one-out ratios of
  equivalents) and #3345 (`dials.scale` model `tof`: a scale per exposure, decay,
  absorption and panel terms off by default). `dials.scale` refuses TOF data that
  `dials.lambda_norm` has not normalised.
- **No Lorentz in dials.scale**, so `scaling.lorentz=True` is an error unless
  `program=lawless`, and integration applies `sin²θ`.
- **One exposure stops after `dials.lambda_norm`**: `dials.scale` refuses a single
  TOF run, having nothing to refine its one scale against.
- **lawless merges**: `dials.merge` calls `beam.get_wavelength()` → "PolychromaticBeam
  has no fixed wavelength", and `dials.scale output.merged_mtz` is refused for TOF.
  `ONLYMERGE` implies `SDCORRECTION NOREFINE 1 0 0` and `REJECT NONE`, so lawless
  passes dials.scale's data through: on kumar, I and SIGI sums identical,
  `SCALEUSED` 1, all 140 830 observations kept. CCP4 aimless 0.8.2 takes the same
  keywords and gives the same numbers, so a lawless build is not needed here.
- **No lawless, or a failing one, is not fatal**: the run warns and ends with
  `scaled_unmerged.mtz`, logging dials.scale's merging summary instead.
- Statistics differ by program on the same file: kumar summation, CC½ 0.910 (lawless)
  against 0.907 (dials.scale), but overall Rmerge 0.846 against 0.686.
- The intensity is the one export picks (`output.intensity`, `min_profile_fraction`),
  for both programs; `dials.scale`'s own default would be `combine`.
- The report reads `scaled_unmerged.mtz`, draws `w(λ)` from `lambda_norm.json`
  with dials' own `lambda_norm_plots`, and carries the lawless tables.
  `xia2.laue_tof.log` repeats the `w(λ)` table and plot and lawless's summary.

MANDI kumar (`C 1 2 1`, 21 exposures, `profile_3d_ic` calculated to 2.5 Å, profile
intensities, same `combined.refl`); aimless and cctbx statistics, so indicative:

| | obs | CC½ | Rmeas | Rpim | ⟨I/σ⟩ | CC½ > 0.3 limit |
|---|---|---|---|---|---|---|
| lawless, Chebyshev 6, `REJECT 4` | 36757 | 0.851 | 0.317 | 0.163 | 2.4 | 2.77 Å |
| dials.lambda_norm + dials.scale | 36228 | 0.914 | 0.268 | 0.146 | 5.0 | 2.84 Å |

## Scaling tail (LAWLESS)

`scaling.program=lawless`.

Reference: `~/aimless/lawless.md`, `~/aimless/CLAUDE.md`.

`dials.tof_integrate` normalises by the measured incident spectrum, which leaves
per-orientation scale, relative B, absorption and any **residual wavelength
dependence**. Lawless fits those: aimless plus a wavelength normalisation `w(λ)`,
as a Chebyshev polynomial or a Gaussian process, with `PROBE NEUTRON` defaults.

### The unmerged MTZ

Written by `dials.export format=mtz intensity=profile+sum` (or `sum`); xia2 writes
no MTZ itself. Every requirement below has been observed to fail
**silently**, so `validate_unmerged_mtz` re-reads the file and fails loudly on each.

| item | requirement | failure if wrong |
|---|---|---|
| `LAMBDA` | per-observation wavelength from `wavelength_cal` | lawless stops when `LAUE` is given |
| `M/ISYM` | present and **non-zero** (dials.export reduces to the asymmetric unit) | the file reads as merged |
| batch records | one per exposure, `LDTYPE = 3`, a cell, `BSCALE = 1`, `UMAT` = lab-frame orientation including the goniometer setting | no records ⇒ one batch regardless of `BATCH`; no `UMAT` ⇒ `SECONDARY`/`ABSORPTION` refines flat with no warning |
| datasets | `HKL_base` as dataset 0, data in ≥ 1, batch `LBSETID` pointing at the data set | `Dataset::pxdname, setid not found` |
| `BATCH` | one per exposure, **1-based** (SHELX batches are 0-based); lawless is given `RUN 1 BATCH 1 TO <max>` | mis-scaled or merged-across-settings data |
| `ROT`, `PHIRANGE` | 0 | lawless drops `SECONDARY`/`ABSORPTION`, with a warning |

xia2's earlier gemmi writer put `crystal.get_U()` in `UMAT`, without the
goniometer setting, so every exposure carried nearly the same orientation (hCAII:
0–0.5° apart where the goniometer stepped 10°). dials.export's lab-frame `UMAT`
fixes that, and lawless now warns that batches in the run differ in orientation —
expected. `SECONDARY` is off regardless. It also drops summation-only (fallback) reflections under
`profile+sum` and reflections with non-positive variance, a few percent.

Measured old writer against dials.export (no rescale), same `combined.refl`, same
tail:

| data | obs | CC½ | outer CC½ | Rmeas |
|---|---|---|---|---|
| hCAII hc1 (hand-tuned lawless) | 64437 → 64222 | 0.826 → 0.827 | 0.086 → 0.062 | 0.942 → 0.939 |
| CuZnSOD proc30 (defaults) | 250152 → 249967 | 0.947 → 0.953 | 0.282 → 0.296 | 0.655 → 0.650 |

`w(λ)` agrees within 0.7% on hCAII; on CuZnSOD the GP length scale falls from 0.30
to 0.12 and the curve differs by up to 19% at the 2.0 Å edge, a few percent
elsewhere. Both rows went through pointless.

Dropping pointless changes only the cell lawless sees: pointless writes the mean of
the batch cells, dials.export the median of the experiments'. On hCAII, giving the
dials file pointless' cell reproduces the pointless result exactly. Without it:

| data | obs | CC½ | outer CC½ | Rmeas |
|---|---|---|---|---|
| hCAII hc1, pointless → none | 64222 → 63526 | 0.827 → 0.831 | 0.062 → 0.042 | 0.939 → 0.950 |
| CuZnSOD proc30, pointless → none | 249967 → 250002 | 0.953 → 0.952 | 0.296 → 0.197 | 0.650 → 0.641 |

hCAII's cell moves 0.2% in b, and outlier rejection goes from 1043 to 1739 under
`SDCORRECTION REFINE`. CuZnSOD's moves 0.003%, yet outer CC½ swings to 0.277 with
pointless' cell (0.296 through pointless): that shell is too noisy to rank the two.

### Lawless

```
lawless HKLIN unmerged.mtz HKLOUT scaled.mtz XMLOUT lawless.xml <<EOF
PROBE NEUTRON
RUN 1 BATCH 1 TO <nbatches>
SCALES BATCH BFACTOR ON SECONDARY 0
LAUE NORMGPR <lam_min> <lam_max>
LAUE NORMLAMREF <lam_ref>
SDCORRECTION REFINE
REJECT 4
OUTPUT MERGED UNMERGED
EOF
```

- `PROBE NEUTRON` switches off automatic `ANOMALOUS`, zeroes polarisation, makes
  `SCALES BATCH` the default (φ is not a scaling variable here) and reports
  rejections against 2θ.
- **`SDCORRECTION REFINE` is the default.** On the rubredoxin strategy sims
  (calculated, 2θ ≥ 35°) lawless finds SdFac 19.4; `NOREFINE` rejected 2709 of
  9918 observations (37–57 % by 2θ) for CC½ 0.976 and I/σ 43.5, `REFINE` 526
  (5 %, flat) for CC½ 0.965 and I/σ 11.4. Merged I against the McStas truth is
  equal (Pearson 0.948 vs 0.943); REFINE keeps 124 more unique, at 0.958.
- `NORMGPR` is the better default: it follows structure a low-order polynomial
  cannot and is **fixed after its pre-pass**, so it cannot trade against the other
  scale terms. `NORMCHEBYSHEV` is refined jointly. They are **mutually exclusive —
  giving both is fatal**. Band limits come from the `wavelength_cal` range.
- **lawless needs an absolute HKLIN path.** It runs in `processing/`, and a
  relative HKLIN resolves against the wrong place — reported, misleadingly, as *"LAUE requires a wavelength
  for every observation"*. A `Cannot open file` is now caught directly.
- **Lawless 0.0.1 writes invalid XML**: it opens `<LAWLESS>` and closes
  `</AIMLESS>`, left from the rename, so strict parsers refuse it. The reader
  repairs that one mismatch. Worth fixing in lawless.
- The fitted curve is in `WavelengthNormalisationGPR` or `…Chebyshev`.
- `xia2.laue_tof.log` repeats two blocks of `lawless.log`: the ASCII `w(λ)` plot
  (`w(lambda):` to `marks reference wavelength`) and the `SUMMARY_BEGIN`/`END` table.
- Copied to `results/`: `scaled.mtz`, the unmerged output, `lawless.xml`, the log, and
  **`LAMBDANORM`** (`LAMBDANORM.plt` in newer builds) — a self-contained gnuplot
  script of `w(λ)` (GP carries a 1σ band, Chebyshev does not).
- **One batch per exposure** means few parameters per batch, so with a handful of
  settings `SCALES BATCH BFACTOR ON SECONDARY 0` may be over-parameterised. Keep
  `scaling.lawless.scales` overridable and report the parameter/observation ratio.

## The report

`laue_tof_report.py` produces `xia2.laue_tof-report.{html,json}` — xia2's own report
page with one panel added, not a new kind of report. Built from
`Report.from_unmerged_mtz` on the scaled `scaled_unmerged.mtz` and rendered in
process, so a Laue user gets the tables and plots they already know.

The added panel holds what the standard page cannot know: the fitted `w(λ)` with its
1σ band and the binned observations behind it, read from `LAMBDANORM`'s inline
blocks; each exposure's wavelength band from `ALAMBD`/`DELAMB`; profile against
summation intensities from the **unscaled** MTZ, the only file carrying both; and
what lawless fitted, from the XML. A collapsed "lawless tables" panel carries
lawless's summary and every loggraph `$TABLE` from its log, as tables.

`templates/report.html` gained an empty `{% block extra_panels %}` for this — one
line upstream, no duplicated template, reusable by any pipeline. A failure writing
the report does not fail the run.

## TOF binning (removed, to be re-added)

`dials.import` needs a TOF-binned file; raw event data must be reduced first, by
**essnmx** (`~/ess/packages/essnmx`). The in-pipeline `bin` step was removed on
2026-09-23 because it tangled binning with reading and the MANDI route mutates the
user's raw files. The pipeline now only checks that dxtbx can read each input and
names any file it cannot. Old code is in the history.

```
essnmx-reduce   --input-file raw.h5             --nbins 50 --output-file binned50.h5
essmandi-reduce --input-file mandi_event.nxs.h5 --nbins 50 --output-file binned50.h5
```

When re-added it must not classify input on the pipeline's behalf. Note
`ess/nmx/nexus.py::_set_default_instrument` writes `entry/instrument/name = "NMX"`
unconditionally, so a MANDI reduction is claimed by `FormatESSNMX`, whose
`get_detector` then raises `KeyError: 2` — fix that in essnmx first.

MANDI is histogrammed in place by dxtbx (bin edges and counts written into the event
file, events kept). Two dxtbx problems worth fixing:
`generate_histogram_data_for_panel` builds a pool task per pixel, ~1 min per panel
and ~40 min for a 40-panel run, where the same histogram is a few seconds of
`np.bincount`; and `get_time_range_for_panel` returns
`event_time_zero + event_time_offset`, which for a 23 h run gives 14700–113000 µs
where every event arrives between 14739 and 31407.

## Environment

```
source .venv/bin/activate
export PATH=~/dials/dials-dev/conda_base/bin:$PATH
```

The second line matters: `.venv/bin` holds the `xia2.*` scripts but no DIALS
dispatchers, and every step resolves its program with `shutil.which`.

| what | where |
|---|---|
| DIALS (in use) | `~/dials/dials-dev` — branch `tof-profiling-all`, `816f22ae7`. Has #3281, the TOF profile library, TOF MTZ export, `corrections.lorentz_wavelength_power`, `dials.lambda_norm` (#3319) and TOF `dials.scale` (#3345) |
| DIALS 3.30 (**do not use**) | `~/dials/dials-v3-30-0` — clean at `main`, but its built extensions come from newer source, so `profile_1d_ibix` fails a Boost.Python signature check and integration silently falls back to summation. The build the NMX study used |
| essnmx / essreduce | `~/ess/packages/` (editable; scipp from PyPI, numpy pinned to the DIALS build's) |
| xia2 (this fork) | editable, so `xia2.*` runs this tree and not the DIALS tree's `modules/xia2` |
| lawless 0.1.3 | `~/aimless/build/lawless` (`aimless` is a symlink to it) |
| NMX indexing study | `~/ppase_allconfigs/` (+ `cco/`) |

Two venv pieces are hand-made and **will not survive recreating it**:
`.venv/share/cctbx`, a symlink to the DIALS `conda_base/share/cctbx` (without it
`libtbx.load_env` raises `FileNotFoundError`, because libtbx looks under
`sys.prefix`, which in a venv is the venv), and `.venv/bin/pytest`, a shim running
this venv's interpreter. `ruff` is not in the venv;
`~/miniforge3/envs/nmx_strategy/bin/ruff` is the one used.

To rebuild against another DIALS tree: create the venv from that tree's
`conda_base/bin/python` with `--system-site-packages`, remake those two, then
`pip install -e .` here and `-e` the two `ess/packages` — all under a
`numpy==<that build's version>` constraint, or pip moves numpy and the compiled
extensions stop loading. An editable `dxtbx` is unnecessary when the tree's
`conda_base` already resolves `dxtbx` to its own `modules/dxtbx/src`.

## Verification

1. **Smoke**: `xia2.laue_tof -h`; lawless reports 0.0.1.
2. **End to end on SXD** (N=1, the only public data):
   ```
   dials.data get isis_sxd_example_data
   xia2.laue_tof image=<…>/sxd_nacl_run.nxs \
       unit_cell=5.64,5.64,5.64,90,90,90 space_group=225 \
       vanadium_run=<…>/sxd_vanadium_run.nxs empty_run=<…>/sxd_empty_run.nxs
   ```
   Expect the chain to stop after `dials.lambda_norm` (one exposure; `scaled.mtz` +
   `LAMBDANORM` with `scaling.program=lawless`), `all_tof()` true on
   `imported.expt`, and `wavelength_cal` on the integrated reflections.
3. **MTZ**: `validate_unmerged_mtz` passes with one batch per exposure.
4. **Scaling**: `w(λ)` close to flat, vanadium normalisation having already been
   applied; with `program=dials`, `scaled_unmerged.mtz` carries `LAMBDA`.
   **Lawless**: no "no wavelength column" stop; `PROBE NEUTRON` block printed;
   `LAMBDANORM` close to flat, vanadium normalisation having already been applied.
5. **Indexing defaults**: on `~/ppase_allconfigs/configN/`, the default recipe
   reproduces the study's balanced pick to within noise, and the ladder recovers a
   layout only `fft1d` indexes. A seeded C-centred crystal comes back with the input
   cell, not a doubled one.
6. **Multi-exposure**: several `image=`; one batch per exposure through to the MTZ,
   and `RUN 1 BATCH 1 TO N` covering them all.
7. **Regression**: `pytest tests/regression/test_laue_tof.py`.
