from __future__ import annotations

import ctypes
import ctypes.util
from dataclasses import dataclass
from typing import Optional


@dataclass
class CudaInfo:
    gpu_present: bool
    device_count: int
    driver_available: bool
    runtime_available: bool
    runtime_version: Optional[str]
    driver_version: Optional[str]
    runtime_loaded: bool

    def __str__(self):
        return (
            f"GPU present:       {self.gpu_present}\n"
            + f"Device count:      {self.device_count}\n"
            + f"Driver available:  {self.driver_available}\n"
            + f"Driver version:    {self.driver_version}\n"
            + f"Runtime available: {self.runtime_available}\n"
            + f"Runtime version:   {self.runtime_version}\n"
            + f"Runtime loaded:    {self.runtime_loaded}"
        )


def check_cuda() -> CudaInfo:
    """Check CUDA availability and configuration."""

    gpu_present = False
    device_count = 0
    driver_available = False
    runtime_available = False
    runtime_version = None
    driver_version = None
    runtime_loaded = False

    # Check whether libcudart is already loaded
    try:
        with open("/proc/self/maps") as f:
            runtime_loaded = any("libcudart" in line for line in f)
    except OSError:
        pass

    # Query driver/device information
    try:
        cuda = ctypes.CDLL("libcuda.so")

        if cuda.cuInit(0) == 0:
            driver_available = True

            count = ctypes.c_int()
            if cuda.cuDeviceGetCount(ctypes.byref(count)) == 0:
                device_count = count.value
                gpu_present = device_count > 0

            version = ctypes.c_int()
            if cuda.cuDriverGetVersion(ctypes.byref(version)) == 0:
                v = version.value
                driver_version = f"{v // 1000}.{(v % 1000) // 10}"

    except OSError:
        pass

    # Query runtime information
    cudart_name = ctypes.util.find_library("cudart")
    if cudart_name:
        try:
            cudart = ctypes.CDLL(cudart_name)

            version = ctypes.c_int()
            if cudart.cudaRuntimeGetVersion(ctypes.byref(version)) == 0:
                v = version.value
                runtime_version = f"{v // 1000}.{(v % 1000) // 10}"
                runtime_available = True

        except OSError:
            pass

    return CudaInfo(
        gpu_present=gpu_present,
        device_count=device_count,
        driver_available=driver_available,
        runtime_available=runtime_available,
        runtime_version=runtime_version,
        driver_version=driver_version,
        runtime_loaded=runtime_loaded,
    )
