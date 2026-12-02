"""
Wavelength normalisation with dials.lambda_norm, then dials.scale (scaling.program=dials).

dials.merge reads one wavelength per beam, which a PolychromaticBeam does not
have, so lawless merges the scaled data and reports the merging statistics.
"""

from __future__ import annotations

import logging
import os
import pathlib
import shutil

from dxtbx.serialize import load

from xia2.Handlers.Streams import banner
from xia2.Modules.Laue_TOF.data_integration import (
    _executable,
    _intensity_choice,
    _run_program,
)
from xia2.Modules.Laue_TOF.laue_tof import (
    DialsScaleParams,
    ExportParams,
    LambdaNormParams,
    ScalingParams,
)
from xia2.Modules.Laue_TOF.laue_tof_lawless import merge_with_lawless
from xia2.Modules.Laue_TOF.util import result_files

xia2_logger = logging.getLogger(__name__)

LAMBDA_NORM_JSON = "lambda_norm.json"
SCALED_UNMERGED_MTZ = "scaled_unmerged.mtz"


def lambda_norm_command(
    experiments: str,
    reflections: str,
    params: LambdaNormParams,
    intensity: str,
    anomalous: bool,
) -> list[str]:
    command = [
        _executable("dials.lambda_norm"),
        experiments,
        reflections,
        f"intensity_choice={intensity}",
        f"anomalous={anomalous}",
        f"output.json={LAMBDA_NORM_JSON}",
        "output.html=dials.lambda_norm.html",
    ]
    if params.phil:
        command.insert(1, os.fspath(params.phil))
    if params.wavelength_range:
        command.append("wavelength_range={},{}".format(*params.wavelength_range))
    if params.reference_wavelength:
        command.append(f"reference_wavelength={params.reference_wavelength}")
    if params.gpr_bins:
        command.append(f"gpr.nbins={params.gpr_bins}")
    return command


def dials_scale_command(params: DialsScaleParams, intensity: str) -> list[str]:
    command = [
        _executable("dials.scale"),
        "lambda_norm.expt",
        "lambda_norm.refl",
        f"intensity_choice={intensity}",
        f"anomalous={params.anomalous}",
        f"tof.decay_correction={params.decay_correction}",
        f"tof.absorption_correction={params.absorption_correction}",
        f"tof.panel_correction={params.panel_correction}",
        f"output.unmerged_mtz={SCALED_UNMERGED_MTZ}",
        "output.project_name=xia2.laue_tof",
    ]
    if params.phil:
        command.insert(1, os.fspath(params.phil))
    if params.resolution:
        command.append(f"cut_data.d_min={params.resolution}")
    return command


def log_section(logfile: pathlib.Path, first: str, last: str) -> list[str]:
    """The lines from the one containing first to the next containing last."""
    if not logfile.is_file():
        return []
    lines = logfile.read_text().splitlines()
    start = next((i for i, line in enumerate(lines) if first in line), None)
    if start is None:
        return []
    end = next((j for j in range(start, len(lines)) if last in lines[j]), None)
    return lines[start : end + 1] if end is not None else []


def scale_with_dials(
    working_directory: pathlib.Path,
    experiments: str,
    reflections: str,
    scaling: ScalingParams,
    export_params: ExportParams,
    unmerged_mtz: pathlib.Path | None,
    lorentz_applied: bool,
    steps: list[str],
) -> pathlib.Path | None:
    """
    Normalise and scale with DIALS, merge with lawless, report; return the last MTZ.

    lawless only merges (ONLYMERGE), as dials.merge cannot; without it the run
    ends with dials.scale's unmerged MTZ.
    """
    if not shutil.which("dials.lambda_norm"):
        xia2_logger.warning(
            "This DIALS has no dials.lambda_norm, so the run stops with the"
            f" unscaled data in {reflections}. Use a newer DIALS, or set"
            " scaling.program=lawless."
        )
        return None
    if not lorentz_applied:
        xia2_logger.warning(
            "These data do not carry the Lorentz correction and dials.scale"
            " cannot apply it. w(lambda) absorbs the wavelength part, but not"
            " sin^2(theta), so resolution shells will be mis-scaled."
            " Reintegrate with integration.lorentz=True."
        )
    intensity = _intensity_choice(working_directory / reflections, export_params)

    xia2_logger.notice(banner("Wavelength normalisation with dials.lambda_norm"))  # type: ignore
    _run_program(
        lambda_norm_command(
            experiments,
            reflections,
            scaling.lambda_norm,
            intensity,
            scaling.dials_scale.anomalous,
        ),
        working_directory,
        "dials.lambda_norm",
    )
    lambda_norm_log = working_directory / "dials.lambda_norm.log"
    result_files.record_log(lambda_norm_log)
    for name in (LAMBDA_NORM_JSON, "dials.lambda_norm.html"):
        result_files.record_data(working_directory / name)
    xia2_logger.info(
        "\n".join(
            log_section(
                lambda_norm_log, "Wavelength normalisation, w(", "marks the reference"
            )
        )
    )

    n_exposures = len(
        load.experiment_list(working_directory / experiments, check_format=False)
    )
    if n_exposures < 2:
        xia2_logger.warning(
            "dials.scale needs more than one exposure, so the run stops with the"
            " wavelength-normalised but unscaled lambda_norm.refl"
        )
        result_files.record_data(working_directory / "lambda_norm.refl")
        result_files.record_data(working_directory / "lambda_norm.expt")
        return None

    xia2_logger.notice(banner("Scaling with dials.scale"))  # type: ignore
    _run_program(
        dials_scale_command(scaling.dials_scale, intensity),
        working_directory,
        "dials.scale",
    )
    result_files.record_log(working_directory / "dials.scale.log")
    scaled = working_directory / SCALED_UNMERGED_MTZ
    if not scaled.is_file():
        raise ValueError(f"dials.scale did not write {scaled.name}")
    for name in ("scaled.expt", "scaled.refl", SCALED_UNMERGED_MTZ, "dials.scale.html"):
        result_files.record_data(working_directory / name)

    merged = merge_with_lawless(
        working_directory, scaled, scaling.lawless, scaling.dials_scale.anomalous
    )
    if not merged:
        xia2_logger.info(
            "\n".join(
                log_section(
                    working_directory / "dials.scale.log",
                    "Summary of merging statistics",
                    "Total unique",
                )
            )
        )

    if "report" in steps:
        from xia2.Modules.Laue_TOF.laue_tof_report import generate_report

        try:
            generate_report(
                working_directory,
                scaled,
                unmerged_mtz=unmerged_mtz,
                lawless_directory=working_directory if merged else None,
                lambda_norm_json=working_directory / LAMBDA_NORM_JSON,
            )
        except Exception as e:
            xia2_logger.warning(f"Unable to write the report: {e}")
    return merged or scaled
