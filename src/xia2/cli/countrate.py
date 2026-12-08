from __future__ import annotations

import logging
import os
import pathlib
import shutil
import subprocess
import sys
import textwrap
import time
import traceback

import iotbx.phil
from dials.command_line.countrate import phil_scope as dials_countrate_phil
from dials.command_line.find_spots import working_phil as dials_find_spots_phil
from dials.util.options import ArgumentParser

import xia2.Handlers.Streams
from xia2.Applications.xia2_main import write_citations
from xia2.Handlers.Citations import Citations
from xia2.Handlers.Streams import banner

logger = logging.getLogger("xia2.cli.countrate")


help_message = """
xia2.countrate: Recommend a maximum transmission from the pixel intensities of
strong spots.

This program performs the following steps:
1. Runs dials.import to import image data
2. Runs dials.find_spots to find strong spots
3. Runs dials.countrate to analyse the pixel intensities of the strong spot
   shoeboxes, and recommend a maximum transmission

Any dials.find_spots or dials.countrate parameter can be set, either in full
(e.g. find_spots.spotfinder.filter.min_spot_size=3) or with an unambiguous
suffix (e.g. min_spot_size=3, target_countrate_percentage=5).

Usage examples:
    xia2.countrate /path/to/data/data_master.h5
    xia2.countrate /path/to/data/image_####.cbf
    xia2.countrate image=/path/to/data.h5 spotfinder.filter.min_spot_size=3
"""

phil_scope = iotbx.phil.parse(
    """
input {
    image = None
        .type = str
        .help = "Path to image file (e.g., data_master.h5)"
    template = None
        .type = str
        .help = "Image template (e.g., image_####.cbf)"
}

output {
    experiments = "imported.expt"
        .type = str
        .help = "Output experiments file from dials.import"
    log = "xia2.countrate.log"
        .type = str
        .help = "Log file for processing"
}

find_spots {
    include scope dials.command_line.find_spots.working_phil
}

countrate {
    include scope dials.command_line.countrate.phil_scope
}
""",
    process_includes=True,
)

# Local overrides for the dials.find_spots defaults
phil_overrides = iotbx.phil.parse(
    """
find_spots.spotfinder.filter.ice_rings.filter = True
"""
)
working_phil = phil_scope.fetch(sources=[phil_overrides])


def run_dials_command(
    command: list[str], working_dir: pathlib.Path
) -> subprocess.CompletedProcess:
    """Run a DIALS program, raising an error if it fails."""
    program = command[0]
    logger.info(f"Running {program}...")

    # Resolve the full path, as on Windows the executable is e.g. dials.import.exe
    # and subprocess will not add the .exe to a name that already has a "."
    executable = shutil.which(program)
    if executable is None:
        raise FileNotFoundError(f"Could not find {program} on the PATH")
    command = [executable, *command[1:]]
    logger.debug(f"Running: {' '.join(command)}")

    # The output is only logged, so use errors="replace" to not fail on characters
    # that aren't valid UTF-8 (e.g. on Windows, where the output may contain CP1252 characters)
    result = subprocess.run(
        command,
        cwd=working_dir,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )

    if result.returncode != 0:
        logger.error(f"{program} failed:")
        logger.error(result.stderr or result.stdout)
        raise RuntimeError(f"{program} failed with return code {result.returncode}")

    logger.info(f"{program} completed successfully")
    return result


def write_phil_diff(
    master_phil: iotbx.phil.scope, params, filename: pathlib.Path
) -> list[str]:
    """
    Write the parameters that differ from the master phil to a file.

    Returns the command line argument needed to use the file, which is empty if
    there are no differences.
    """
    diff_phil = master_phil.fetch_diff(source=master_phil.format(python_object=params))
    diff_str = diff_phil.as_str()
    if not diff_str:
        return []
    filename.write_text(diff_str)
    return [str(filename)]


def run_dials_import(working_dir: pathlib.Path, params) -> None:
    """Run dials.import on the input data."""
    import_cmd = [
        "dials.import",
        f"output.experiments={params.output.experiments}",
    ]

    # Images are passed as positional arguments, templates use template=
    if params.input.image:
        import_cmd.append(params.input.image)
    else:
        import_cmd.append(f"template={params.input.template}")

    run_dials_command(import_cmd, working_dir)

    if not (working_dir / params.output.experiments).is_file():
        raise FileNotFoundError(
            f"Experiments file not found: {working_dir / params.output.experiments}"
        )


def run_dials_find_spots(working_dir: pathlib.Path, params) -> pathlib.Path | None:
    """
    Run dials.find_spots on the imported data.

    Returns the path to the strong spots, or None if no spots were found.
    """
    # Shoeboxes are required for the countrate analysis
    params.find_spots.output.shoeboxes = True
    reflections = working_dir / params.find_spots.output.reflections
    # dials.find_spots does not write a file if no spots are found, so remove any
    # output from a previous run to avoid analysing stale data
    if reflections.exists():
        logger.warning(
            f"Removing existing {reflections} before running dials.find_spots, "
            "to avoid analysing spots from a previous run"
        )
        reflections.unlink()

    find_spots_cmd = [
        "dials.find_spots",
        params.output.experiments,
        *write_phil_diff(
            dials_find_spots_phil,
            params.find_spots,
            working_dir / "xia2.countrate.find_spots.phil",
        ),
    ]
    run_dials_command(find_spots_cmd, working_dir)

    return reflections if reflections.is_file() else None


def run_dials_countrate(
    working_dir: pathlib.Path, params, reflections: pathlib.Path
) -> None:
    """Run dials.countrate on the strong spots and report its output."""
    countrate_cmd = [
        "dials.countrate",
        params.output.experiments,
        str(reflections),
        *write_phil_diff(
            dials_countrate_phil,
            params.countrate,
            working_dir / "xia2.countrate.countrate.phil",
        ),
    ]
    result = run_dials_command(countrate_cmd, working_dir)
    # Set the dials.countrate output apart from the xia2 logging, so it is clear
    # that it is the output of the step that has just completed
    logger.info("\n" + banner("dials.countrate output"))
    logger.info(textwrap.indent(result.stdout.strip(), "  "))
    logger.info(banner("") + "\n")


def set_input_from_unhandled(params, unhandled: list[str]) -> None:
    """Set the input PHIL parameter from one positional input path."""
    if not unhandled:
        return
    if len(unhandled) > 1:
        sys.exit("Please provide only one input path")
    if params.input.image or params.input.template:
        sys.exit(
            "Please provide the input path either positionally or with image=, or "
            "template=, but not both"
        )

    input_path = unhandled[0]
    if input_path.endswith(".cbf"):
        params.input.template = input_path
    elif input_path.endswith((".h5", ".nxs")):
        params.input.image = input_path
    else:
        sys.exit("Input path must be a .cbf template, or a .h5/.nxs image file")


def validate_input(params) -> None:
    """Check the input is usable before running any DIALS programs."""
    if params.input.image and params.input.template:
        sys.exit("Please provide only one of image= or template=")
    if params.input.image and not os.path.isfile(params.input.image):
        sys.exit(f"Image file not found: {params.input.image}")
    if params.input.template:
        template_dir = os.path.dirname(params.input.template) or "."
        if not os.path.isdir(template_dir):
            sys.exit(f"Template directory not found: {template_dir}")


def run(args=None):
    """Main entry point for the CLI program."""
    start_time = time.time()

    if args is None:
        args = sys.argv[1:]

    try:
        Citations.cite("dials-general")

        # Parse command line arguments
        parser = ArgumentParser(
            usage="xia2.countrate [options] [param.phil] (image.h5 | image_####.cbf)",
            phil=working_phil,
            read_reflections=False,
            read_experiments=False,
            check_format=False,
            epilog=help_message,
        )

        params, options, unhandled = parser.parse_args(
            args=args, show_diff_phil=False, return_unhandled=True
        )
        set_input_from_unhandled(params, unhandled)

        if not params.input.image and not params.input.template:
            parser.print_help()
            sys.exit("Please provide an image file (.h5, .nxs) or template (.cbf)")

        # Setup logging
        xia2.Handlers.Streams.setup_logging(
            logfile=params.output.log,
            verbose=options.verbose,
            debugfile="xia2.countrate.debug.log",
        )

        validate_input(params)

        # Get current working directory
        working_dir = pathlib.Path.cwd()

        # Show parsed parameters
        diff_phil = parser.diff_phil.as_str()
        if diff_phil:
            logger.info("Parameters:\n%s", diff_phil)

        # Run the processing pipeline
        logger.info("=" * 60)
        logger.info("Starting xia2.countrate")
        logger.info("=" * 60)

        run_dials_import(working_dir, params)

        reflections = run_dials_find_spots(working_dir, params)
        if reflections is None:
            logger.warning(
                "No strong spots found, so no transmission can be recommended"
            )
            sys.exit(1)

        run_dials_countrate(working_dir, params, reflections)

        duration = time.time() - start_time

        logger.info(
            f"xia2.countrate completed processing in {time.strftime('%Hh %Mm %Ss', time.gmtime(duration))}"
        )
        write_citations(program="xia2.countrate")

    except Exception as e:
        with open("xia2-error.txt", "w") as fh:
            traceback.print_exc(file=fh)
        logger.error('Error: "%s"', str(e))
        logger.info(traceback.format_exc())
        sys.exit(1)


if __name__ == "__main__":
    run()
