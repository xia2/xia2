from __future__ import annotations

import logging
from pathlib import Path

import iotbx.phil
from dials.util.reference import reference_phil_str
from dials.util.system import CPU_COUNT
from libtbx import Auto

from xia2.Modules.SSX.data_reduction_definitions import ReductionParams
from xia2.Modules.SSX.data_reduction_interface import get_reducer
from xia2.Modules.SSX.util import report_timing

phil_str = """
input {
  directory = None
    .type = str
    .multiple = True
    .help = "Path to directory containing integrated_*.{refl,expt} files"
    .expert_level = 1
  reflections = None
    .type = str
    .multiple = True
    .help = "Path to an integrated reflections file"
    .expert_level = 1
  experiments = None
    .type = str
    .multiple = True
    .help = "Path to an integrated experiments file"
    .expert_level = 1
  processed_directory = None
    .type = str
    .multiple = True
    .help = "DEPRECATED, please use steps=merge to just merge data"
    .expert_level = 1
  validate = False
    .type = bool
    .help = "Validate input order of datafiles"
}
workflow {
  steps = *scale *merge
    .help = "Option to control either full reduction (steps=scale+merge) or just"
            "merging already scaled data (steps=merge)."
    .type=choice(multi=True)
     .expert_level=2
}
grouping = None
  .type = str
  .help = "Path to a .yml file defining grouping structure during processing"
multiprocessing.nproc = Auto
  .type = int
  .expert_level = 1
batch_size = None
  .type = int
  .help = "An alias for reduction_batch_size"
  .expert_level = 1
d_min = None
  .type = float
  .help = "The high resolution cutoff to apply (excludes d < d_min)"
  .expert_level = 1
d_max = None
  .type = float
  .help = "The low resolution cutoff to apply (excludes d > d_max)"
  .expert_level = 2
dose_series_repeat = None
  .type = int(value_min=2)
  .expert_level = 2
  .help = "This option allows the user to specify that the data is a dose series"
          "by providing the number of repeated measurements at each point. i.e. it"
          "is assumed that $dose_series_repeat measurements are taken on each crystal"
          "and that these form consecutive images in the input image files. Each dose"
          "point will be merged separately"
series_repeat = None
  .type = strings
  .expert_level = 2
  .help = "A generalisation of dose_series_repeat, for data where a repeated"
          "series of measurements is taken on each crystal, forming consecutive"
          "images in the input image files. Either give the number of repeated"
          "measurements, e.g. series_repeat=3, in which case the groups are named"
          "group_0, group_1, ..., or give a list of names for the groups, e.g."
          "series_repeat=first,second,last (or series_repeat='first second last'),"
          "in which case the number of names defines the size of the repeat and"
          "the names are used to label the merged output files. A name may be"
          "given more than once, in which case each occurrence is numbered in"
          "order, i.e. series_repeat=dose,dose,apo gives dose_1, dose_2 and apo."
"""

data_reduction_phil_str = (
    """
reduction_batch_size=1000
  .type = int
  .help = "The minimum batch size for consistent reindexing of data with cosym."
  .expert_level=2
reference = None
  .type = path
  .help = "A reference to use for scaling + indexing ambiguity resolution."
          "Can be a model pdb/cif file or a cif/mtz data file contaning"
          "intensity information."
  .expert_level = 1
log_timestamp = False
  .type = bool
  .help = "Prepend lines in the DIALS log files (dials.scale.log,"
          "dials.merge.log/dials.merge_full.log, dials.cosym_reindex.log) with"
          "the RFC3339 timestamp of when they were logged, e.g."
          "2026-12-01T09:03:39+02:00. Equivalent to setting the"
          "DIALS_LOG_TIMESTAMP environment variable."
  .expert_level = 1
partiality_threshold = 0.25
  .type = float
  .help = "Filter out reflections below this partiality in data reduction."
%s
clustering {
  threshold=None
    .type = float(value_min=0, allow_none=True)
    .help = "If no data has previously been reduced, then unit cell clustering"
            "is performed. This threshold is the value at which the dendrogram"
            "will be split in dials.cluster_unit_cell (the default value there"
            "is 5000). A higher threshold value means that unit cells with greater"
            "differences will be retained."
            "Only the largest cluster obtained from cutting at this threshold is"
            "used for data reduction. Setting the threshold to None/0 will"
            "skip this unit cell clustering and proceed to filtering based on"
            "the absolute angle/length tolerances."
    .expert_level = 2
  absolute_angle_tolerance = 1.0
    .type = float(value_min=0, allow_none=True)
    .help = "Filter the integrated data based on the median unit cell angles"
            "and this tolerance. If set to None/0, filtering will be skipped."
    .expert_level = 2
  absolute_length_tolerance = 1.0
    .type = float(value_min=0, allow_none=True)
    .help = "Filters the integrated data based on the median unit cell lengths"
            "and this tolerance. If set to None/0, filtering will be skipped."
    .expert_level = 2
  central_unit_cell = None
    .type = unit_cell
    .help = "Filter the integrated data based on the tolerances about these cell"
            "parameters, rather than the median cell."
    .expert_level = 2
}
filtering {
  method = deltacchalf Isigma
    .type=choice(multi=True)
    .expert_level = 2
    .help = "Apply per-image filtering based on the deltacchalf method and/or"
            "mean I/sigma for an image."
            "The deltacchalf option performs iterative delta-cc-half filtering"
            "during scaling. The stdcutoff value determines the harshness of"
            "filtering, further options can be set through the scaling.phil file."
            "If Isigma is chosen, it applies a per-image mean I/sigma filter,"
            "using the value of the mean_i_over_sigma_threshold parameter "
            "calculated on reflections with partialities above the partiality_threshold".
  stdcutoff = 4.0
    .type = float
    .help = "For deltacchalf filtering, datasets with this number of standard"
            "deviations below the mean are removed. A smaller stdcutoff value"
            "will result in more aggressive filtering."
            "Only used if filtering.method=deltacchalf is chosen."
  mean_i_over_sigma_threshold = 0.5
    .type = float(allow_none=True)
    .help = "Threshold to use for per-image mean I/sigma filter. Only used if"
            "filtering.method=Isigma is chosen."
  remove_filtered_reflections = True
    .type = bool
    .help = "In the output DIALS reflection files, remove reflections that we not"
            "successfully integrated, or that had partiality values below the"
            "partiality threshold, which don't contribute to the final merged data."
            "The actual filtering is controlled by the separate partiality_threshold"
            "parameter. If False, these reflections are retained in the output files"
            "even though they don't contribute to the final merged data, which may"
            "be useful for debugging or further analysis."
}
symmetry {
  backend = *dials quicken
    .type = choice
    .help = "The symmetry analysis program: DIALS (dials.cosym, run in-process),"
            "or quicken (run as a separate program, quicken.executable) for"
            "comparison."
    .expert_level = 3
  space_group = None
    .type = space_group
    .expert_level = 2
  lattice_symmetry_max_delta = 0.5
    .type = float
    .help = "Tolerance for lattice symmetry analysis, used for example when"
            "determining possible symmetries for ambiguity resolution."
    .expert_level=3
  phil = None
    .type = path
    .help = "Phil options file to use for symmetry analysis with dials.cosym. "
            "Parameters defined in the xia2.ssx phil scope will take precedent"
            "over identical options defined in the phil file."
    .expert_level = 3
}
scaling {
  backend = *dials quicken
    .type = choice
    .help = "The scaler: DIALS (dials.scale, run in-process), or quicken (run as a"
            "separate program, quicken.executable) for comparison."
    .expert_level = 3
  anomalous = False
    .type = bool
    .help = "If True, keep anomalous pairs separate during scaling."
    .expert_level = 1
  model = None
    .type = path
    .help = "An alias for the reference= option"
    .expert_level = 2
  phil = None
    .type = path
    .help = "Phil options file to use for dials.scale. "
            "Parameters defined in the xia2.ssx phil scope will take precedent"
            "over identical options defined in the phil file."
    .expert_level = 3
}
merging {
  backend = *dials quicken
    .type = choice
    .help = "The merger: DIALS (dials.merge, run in-process), or quicken (run as a"
            "separate program, quicken.executable) for comparison."
    .expert_level = 3
}
quicken {
  executable = quicken
    .type = str
    .help = "The quicken program, for spotfinding.backend=quicken,"
            "indexing.backend=quicken, integration.backend=quicken,"
            "symmetry.backend=quicken, scaling.backend=quicken or"
            "merging.backend=quicken."
    .expert_level = 3
}
"""
    % reference_phil_str
)

full_phil_str = phil_str + data_reduction_phil_str

xia2_logger = logging.getLogger(__name__)


@report_timing
def run_xia2_ssx_reduce(
    root_working_directory: Path, params: iotbx.phil.scope_extract
) -> None:
    if params.multiprocessing.nproc is Auto:
        params.multiprocessing.nproc = CPU_COUNT

    if params.batch_size:  # This is an alias for reduction_batch_size
        params.reduction_batch_size = params.batch_size

    reduction_params = ReductionParams.from_phil(params)
    reducer_class = get_reducer(reduction_params)

    if params.input.processed_directory:
        xia2_logger.warning(
            "The option processed_directory= is deprecated\n"
            "Instead, to just merge data, specify the reflections and\n"
            "experiments files and use the option steps=merge.\n"
        )
    if params.input.directory:
        if params.input.reflections or params.input.experiments:
            xia2_logger.warning(
                "Only a directory or reflections+experiments can be given\n"
                "as input. Proceeding using only directories"
            )
        directories = [Path(i).resolve() for i in params.input.directory]
        reducer = reducer_class.from_directories(
            root_working_directory,
            directories,
            reduction_params,
            validate=params.input.validate,
        )
    elif params.input.reflections or params.input.experiments:
        if not (params.input.reflections and params.input.experiments):
            raise ValueError("Reflections and experiments files must both be specified")
        reflections = [Path(i).resolve() for i in params.input.reflections]
        experiments = [Path(i).resolve() for i in params.input.experiments]
        reducer = reducer_class.from_files(
            root_working_directory,
            reflections,
            experiments,
            reduction_params,
            validate=params.input.validate,
        )
    else:
        raise ValueError(reducer_class._no_input_error_msg)

    reducer.run()
