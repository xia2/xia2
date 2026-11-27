from __future__ import annotations

import logging
import shutil

import dxtbx
from dxtbx.serialize import load

from xia2.Modules.SSX.gpu_check import check_cuda

xia2_logger = logging.getLogger(__name__)


def find_executable(name: str) -> str | None:
    exe = shutil.which(name)
    if not exe:
        print(f"Unable to find {name} executable")
    return exe


def find_gpu_executables(bit_depth: int) -> dict[str, str] | None:
    if bit_depth == 32:
        required = {
            "spotfinder": "spotfinder32",
            "integrator": "ssx_integrate32",
            "indexer": "ssx_index",
        }
    elif bit_depth == 16:
        required = {
            "spotfinder": "spotfinder",
            "integrator": "ssx_integrate",
            "indexer": "ssx_index",
        }
    else:
        return None

    found = {}

    for key, executable in required.items():
        path = find_executable(executable)
        if path is None:
            return None
        found[key] = path

    return found


def check_gpu_compatibility(imported_expts) -> dict[str, str]:
    """
    Conditions that need to be met:

    - CUDA-capable GPU available
    - CUDA runtime available
    - NXmx format data
    - Bit depth can be determined
    - GPU executables available
    """

    cuda_info = check_cuda()

    if not (cuda_info.driver_available and cuda_info.device_count > 0):
        print("Suitable GPU/CUDA configuration not detected. Cannot run gpu programs.")
        return {}

    if not cuda_info.runtime_available:
        print("CUDA runtime not available. Please load before running xia2.ssx.")
        return {}

    expts = load.experiment_list(imported_expts, check_format=False)

    NXmx_format = dxtbx.format.Registry.get_format_class_for("FormatNXmx")

    filename = expts[0].imageset.get_path(0)

    if not NXmx_format.understand(filename):
        print(
            "Image file does not appear to be NXmx format, "
            "which is required for gpu processing."
        )
        return {}

    nxmx_obj = NXmx_format(filename)
    bit_depth = nxmx_obj._bit_depth_readout

    if bit_depth not in (16, 32):
        print("Unable to determine bit depth from image file.")
        return {}

    print(f"Data appears to be {bit_depth}-bit")

    executables = find_gpu_executables(bit_depth)

    if executables is None:
        print(
            "Unable to find the gpu program executables.\n"
            "Has the fast-feedback-service code been built and sourced?"
        )
        return {}

    print("GPU program executables found")

    return executables
