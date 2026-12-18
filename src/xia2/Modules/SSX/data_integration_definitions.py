from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from dials.util.image_grouping import ParsedYAML


class Backend(Enum):
    DIALS = 1
    FASTFEEDBACK = 2


@dataclass
class AlgorithmParams:
    assess_images_to_use: tuple[int, int] | None = None
    refinement_images_to_use: tuple[int, int] | None = None
    assess_crystals_n_crystals: int = 250
    geometry_refinement_n_crystals: int = 250
    batch_size: int = 1000
    steps: list[str] = field(default_factory=list)
    nproc: int = 1
    njobs: int = 1
    multiprocessing_method: str = "multiprocessing"
    enable_live_reporting: bool = False
    parsed_grouping: ParsedYAML | None = None
    wait_for_images: bool = False
    wait_for_images_method: str = "swmr"
    wait_for_images_timeout: float = 3600
    wait_for_images_interval: float = 10
    backend: Backend = Backend.DIALS
    fast_feedback_executables: dict[str, Any] = field(default_factory=dict)
