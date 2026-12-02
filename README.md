# xia2.laue_tof

A fork of [xia2](https://github.com/xia2/xia2) adding **`xia2.laue_tof`**, a
pipeline for neutron Laue time-of-flight (TOF) diffraction data built on the
DIALS TOF tools. It takes a run of TOF-binned images to a scaled, merged MTZ in one
command.

The experiment it expects: one crystal, measured as several **stationary**
exposures at different orientations, each exposure a stack of TOF bins.
Instruments supported through dxtbx: ISIS SXD (`FormatISISSXD`), SNS MaNDi
(`FormatMANDI`) and ESS NMX (`FormatESSNMX`).

## Pipeline

All exposures are processed together:

```
dials.import → find_spots → index → refine → tof_integrate → combine → cosym
  → export (SHELX + unmerged MTZ) → dials.lambda_norm → dials.scale
  → lawless ONLYMERGE (merge + statistics) → HTML report
```

- **Indexing** is a retry ladder (`fft3d`, `real_space_grid_search`, `fft1d`)
  with an acceptance test on indexed count, indexed fraction and RMSD. Exposures
  that do not index on their own are seeded from the best solution.
- **Integration** uses `dials.tof_integrate`, profile fitting
  (`profile_1d_ibix`) by default with a fallback to summation. It applies the
  Lorentz correction and, if given, the vanadium/empty-run normalisation.
- **Scaling** (`scaling.program=dials`, the default) fits the wavelength
  normalisation w(λ) with `dials.lambda_norm`, scales with `dials.scale`, then
  merges with lawless `ONLYMERGE`, because `dials.merge` cannot yet read a
  polychromatic beam. `scaling.program=lawless` normalises, scales and merges
  in one lawless run instead.

## Requirements

- A DIALS build with the TOF toolchain: `dials.tof_integrate`,
  `dials.lambda_norm` ([dials#3319](https://github.com/dials/dials/pull/3319))
  and TOF `dials.scale` ([dials#3345](https://github.com/dials/dials/pull/3345)).
  The DIALS dispatchers must be on `$PATH`, as every step is run as a program.
- For merging: `lawless` (the Laue branch of aimless) or CCP4 `aimless` on
  `$PATH`, or set `scaling.lawless.executable`. Without either, the run ends
  with dials.scale's unmerged MTZ and its merging statistics.
  `scaling.program=lawless` needs lawless itself.

## Installation

Install this fork into the DIALS Python environment, in place of the xia2
shipped with DIALS:

```
git clone https://github.com/aaronfinke/xia2.laue_tof.git
cd xia2.laue_tof
<dials>/conda_base/bin/python -m pip install -e .
```

## Usage

The input must be data `dials.import` can read, i.e. already binned in TOF.
Give one file per exposure, by name, wildcard, template or directory. Giving
the unit cell and space group is strongly recommended:

```
xia2.laue_tof data/*.nxs unit_cell=34.375,35.183,43.994,90,90,90 space_group=P212121
xia2.laue_tof image=setting1.h5 image=setting2.h5 unit_cell=... space_group=...
xia2.laue_tof directory=data unit_cell=... space_group=...
```

Commonly used options (`xia2.laue_tof -c -e2 -a2` shows every parameter with its help;
`-h` shows usage):

| option | what it does |
|---|---|
| `vanadium_run=`, `empty_run=` | incident-spectrum normalisation and its background; optional but recommended |
| `detector_calibration=` | ISAW/Mantid `.DetCal` file applied at import |
| `mask=` | mask for spotfinding and integration |
| `reference_dataset=` | MTZ/PDB/mmCIF whose indexing convention the run follows |
| `d_min=`, `d_max=`, `min_two_theta=` | cuts applied to the integrated reflections |
| `integration.method=` | `dials.tof_integrate` method, e.g. `summation` |
| `integration.integration_type=calculated` | integrate every predicted reflection, not only the observed spots |
| `output.intensity=` | `auto`, `sum` or `profile` |
| `scaling.program=` | `dials` (default) or `lawless` |
| `scaling.dials_scale.resolution=` | high-resolution limit for dials.scale |
| `scaling.lawless.executable=` | path to lawless |
| `workflow.steps=` | run only some steps, e.g. `find_spots+index` |

A single exposure cannot be scaled with `dials.scale`, so its run stops after
`dials.lambda_norm`; use `scaling.program=lawless` for single-exposure data.

## Output

Every program runs in `processing/`. When the run ends, even after a failure,
the files worth keeping are copied to `results/`:

| file | what it is |
|---|---|
| `01_dials.import.log`, `02_…` | every program's log, numbered in run order |
| `integrated.{expt,refl}`, `combined.{expt,refl}` | integrated and combined data |
| `dials.hkl`, `dials.ins` | SHELX HKLF2 export of the unscaled data |
| `unmerged.mtz` | unscaled unmerged MTZ, one batch per exposure |
| `scaled.{expt,refl}`, `scaled_unmerged.mtz` | dials.scale output |
| `scaled.mtz` | merged MTZ from lawless |
| `lambda_norm.json`, `dials.lambda_norm.html`, `dials.scale.html` | DIALS scaling diagnostics |
| `xia2.laue_tof-report.html` | the xia2 report: Laue plots, w(λ), merging statistics |

`xia2.laue_tof.log` in the working directory is the run's own log.

## Status

Under active development; the design notes, decisions and open items are in
[`xia2_laue_tof_plan.md`](xia2_laue_tof_plan.md).

---

# xia2

![Code style: black](https://img.shields.io/badge/code%20style-black-000000.svg)
[![Language grade: Python](https://img.shields.io/lgtm/grade/python/g/xia2/xia2.svg?logo=lgtm&logoWidth=18)](https://lgtm.com/projects/g/xia2/xia2/context:python)
[![Total alerts](https://img.shields.io/lgtm/alerts/g/xia2/xia2.svg?logo=lgtm&logoWidth=18)](https://lgtm.com/projects/g/xia2/xia2/alerts/)
[![Coverage](https://codecov.io/gh/xia2/xia2/branch/master/graph/badge.svg)](https://codecov.io/gh/xia2/xia2)

xia2 is an expert system to perform X-ray diffraction data processing
on your behalf, using your software with little or no input from you.
It will correctly handle multi-pass, multi-wavelength data sets as described
later but it is not a data processing package. Specifically, if you
use xia2 in published work please include the references for the programs
it has used, which are printed at the end of the output.
The system was initially written to support remote access to synchrotron
facilities, however it may prove useful to anyone using MX, for example:

* assisting new or novice users,
* giving a second opinion to experts,
* assisting busy users to allow them to focus on problem cases, or
* providing reproducible processing.

The last of these may be most useful for users in a pharmaceutical setting,
or people wishing to test or benchmark equipment, for example beamline
scientists. In all cases however the usage of the program is the same.

Website: https://xia2.github.io
Source code: https://github.com/xia2/xia2
Support: xia2.support@gmail.com
