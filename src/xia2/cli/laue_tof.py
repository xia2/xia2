"""
xia2.laue_tof: A processing pipeline for neutron Laue time-of-flight data,
using tools from the DIALS package.

The data are expected to be a single crystal measured as one or more stationary
exposures at different orientations, each exposure a stack of TOF bins. The
exposures are processed together, one program call per step: import ->
find_spots -> index -> refine -> tof_integrate -> combine -> cosym -> export ->
dials.lambda_norm -> dials.scale -> lawless (merge) -> report. Each exposure
keeps its own crystal model; one that will not index alone is seeded from a
solved one.

The input has to be data dials.import can read, which for a time-of-flight
experiment means it has already been binned; raw event data must be reduced
before it is given to this pipeline, which stops with an error otherwise.
    xia2.laue_tof image=run_binned.h5 unit_cell=x space_group=y
Give one file per crystal orientation, by name, wildcard or directory:
    xia2.laue_tof image=setting1.h5 image=setting2.h5 unit_cell=x space_group=y
    xia2.laue_tof data/*.nxs unit_cell=x space_group=y
    xia2.laue_tof image="data/*.nxs" unit_cell=x space_group=y
    xia2.laue_tof directory=data unit_cell=x space_group=y
An incident (vanadium) run and an empty-instrument run are optional but
recommended; they are passed on to dials.tof_integrate:
    xia2.laue_tof image=run.h5 vanadium_run=vanadium.nxs empty_run=empty.nxs

Refer to the individual DIALS program documentation for more details on
time-of-flight processing in DIALS.
"""

from __future__ import annotations

import logging
import os
import pathlib
import sys
import traceback

import iotbx.phil
from dials.util.options import ArgumentParser

import xia2.Driver.timing
import xia2.Handlers.Streams
from xia2.Applications.xia2_main import write_citations
from xia2.Handlers.Citations import Citations
from xia2.Modules.Laue_TOF.laue_tof import full_phil_str, run_xia2_laue_tof
from xia2.Modules.Laue_TOF.util import RESULTS, collect_results

phil_scope = iotbx.phil.parse(full_phil_str)

xia2_logger = logging.getLogger(__name__)


def run(args=sys.argv[1:]):
    """
    Parse the command line input, setup logging and run the Laue-TOF pipeline.
    """
    Citations.cite("dials-integration")
    Citations.cite("xia2")
    parser = ArgumentParser(
        usage="xia2.laue_tof image=run_binned.h5 unit_cell=x space_group=y",
        read_experiments=False,
        read_reflections=False,
        phil=phil_scope,
        check_format=False,
        epilog=__doc__,
    )
    params, _, unhandled = parser.parse_args(
        args=args, show_diff_phil=False, return_unhandled=True
    )
    # A bare filename is an image=, so that a shell glob can name the run
    not_files = [arg for arg in unhandled if not os.path.isfile(arg)]
    if not_files:
        parser.error(f"Unrecognised argument(s): {' '.join(not_files)}")
    params.image.extend(unhandled)

    xia2.Handlers.Streams.setup_logging(
        logfile="xia2.laue_tof.log", debugfile="xia2.laue_tof.debug.log"
    )
    # remove the xia2 handler from the dials logger.
    dials_logger = logging.getLogger("dials")
    dials_logger.handlers.clear()

    diff_phil = parser.diff_phil.as_str()
    if diff_phil:
        xia2_logger.info("The following parameters have been modified:\n%s", diff_phil)

    cwd = pathlib.Path.cwd()
    try:
        with collect_results(cwd / RESULTS):
            run_xia2_laue_tof(cwd, params)
    except ValueError as e:
        # Unlike xia2.ssx, which exits 0 here, a run that could not do what it
        # was asked exits non-zero, so that a caller can tell
        xia2_logger.error(f"Error: {e}")
        sys.exit(1)
    except FileNotFoundError as e:
        xia2_logger.error(e)
        sys.exit(1)
    except Exception as e:
        with (cwd / "xia2-error.txt").open(mode="w") as fh:
            traceback.print_exc(file=fh)
        xia2_logger.error("Error: %s", str(e))
        xia2_logger.info(traceback.format_exc())
        xia2_logger.warning(
            "Please send the contents of xia2.laue_tof.log and xia2-error.txt to xia2.support@gmail.com"
        )
        sys.exit(1)

    write_citations(program="xia2.laue_tof")
