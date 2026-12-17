from __future__ import annotations

import logging
import shutil
from pathlib import Path

import dxtbx
from dxtbx.serialize import load

from xia2.Modules.SSX.gpu_check import check_cuda

xia2_logger = logging.getLogger(__name__)


def find_executable(name: str) -> str | None:
    exe = shutil.which(name)
    if not exe:
        xia2_logger.info(f"Unable to find {name} executable")
    return exe


def find_gpu_executables() -> dict[str, str] | None:

    required = {
        "spotfinder": "spotfinder",
        "integrator": "ssx_integrate",
        "indexer": "ssx_index",
    }

    found = {}

    for key, executable in required.items():
        path = find_executable(executable)
        if path is None:
            return None
        found[key] = path

    return found


def get_fast_feedback_executables(imported_expts: Path) -> dict[str, str]:
    """
    Conditions that need to be met:

    - CUDA-capable GPU available
    - CUDA runtime available
    - NXmx format data
    - Bit depth can be determined
    - fast-feedback executables available
    """

    cuda_info = check_cuda()

    if not (cuda_info.driver_available and cuda_info.device_count > 0):
        xia2_logger.info(
            "Suitable GPU/CUDA configuration not detected. Cannot run fast-feedback gpu programs."
        )
        return {}

    if not cuda_info.runtime_available:
        xia2_logger.info(
            "CUDA runtime not available. Please load before running xia2.ssx."
        )
        return {}

    expts = load.experiment_list(imported_expts, check_format=False)

    NXmx_format = dxtbx.format.Registry.get_format_class_for("FormatNXmx")

    filename = expts[0].imageset.get_path(0)

    if not NXmx_format.understand(filename):
        xia2_logger.info(
            "Image file does not appear to be NXmx format, "
            "which is required for fast-feedback gpu processing."
        )
        return {}

    nxmx_obj = NXmx_format(filename)
    bit_depth = nxmx_obj._bit_depth_readout

    if bit_depth not in (16, 32):
        xia2_logger.info("Unable to determine bit depth from image file.")
        return {}

    executables = find_gpu_executables()

    if executables is None:
        xia2_logger.info(
            "Unable to find the fast-feedback executables.\n"
            "Has the fast-feedback-service code been built and sourced?"
        )
        return {}

    xia2_logger.info(
        f"Fast-feedback executables found. Data appears to be {bit_depth}-bit"
    )

    return executables
