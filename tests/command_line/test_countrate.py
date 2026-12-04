from __future__ import annotations

import json
import shutil
import subprocess

import pytest


def run_countrate(args, cwd):
    return subprocess.run(
        [shutil.which("xia2.countrate"), *args],
        cwd=cwd,
        capture_output=True,
        encoding="utf-8",
    )


def test_countrate(dials_data, tmp_path):
    master = dials_data("thaumatin_eiger_screen") / "Therm_6_1_master.h5"
    result = run_countrate(
        [master, "min_spot_size=3", "target_countrate_percentage=5"], tmp_path
    )
    assert not result.returncode, result.stderr

    for filename in (
        "imported.expt",
        "strong.refl",
        "countrate.json",
        "xia2.countrate.log",
        "dials.countrate.log",
    ):
        assert (tmp_path / filename).is_file()

    # Parameters are passed through to the DIALS programs, along with the xia2
    # override of the dials.find_spots defaults
    find_spots_phil = (tmp_path / "xia2.countrate.find_spots.phil").read_text()
    assert "min_spot_size = 3" in find_spots_phil
    assert "filter = True" in find_spots_phil
    countrate_phil = (tmp_path / "xia2.countrate.countrate.phil").read_text()
    assert "target_countrate_percentage = 5" in countrate_phil

    results = json.loads((tmp_path / "countrate.json").read_text())
    assert results["counts"]
    assert results["trusted_range_upper_limit"] > 0
    assert 0 < results["recommended_transmission"] <= 1

    # The dials.countrate summary is relayed to the xia2 output
    assert "Recommended max transmission" in result.stdout
    assert "xia2.countrate completed processing in" in result.stdout


def test_countrate_no_spots(dials_data, tmp_path):
    master = dials_data("thaumatin_eiger_screen") / "Therm_6_1_master.h5"
    # Strong spots from a previous run must not be analysed as if they were new
    (tmp_path / "strong.refl").write_text("stale")

    result = run_countrate([master, "sigma_strong=100000"], tmp_path)
    assert result.returncode == 1
    assert "No strong spots found" in result.stdout
    assert "Removing existing" in result.stdout
    assert not (tmp_path / "strong.refl").exists()
    assert not (tmp_path / "countrate.json").exists()


@pytest.mark.parametrize(
    "args, message",
    [
        ([], "Please provide an image file"),
        (["a_master.h5", "b_master.h5"], "Please provide only one input path"),
        (["data.txt"], "Input path must be a .cbf template, or a .h5/.nxs image file"),
        (
            ["image=a_master.h5", "template=image_####.cbf"],
            "Please provide only one of image= or template=",
        ),
        (["missing_master.h5"], "Image file not found: missing_master.h5"),
        (
            ["missing_dir/image_####.cbf"],
            "Template directory not found: missing_dir",
        ),
    ],
)
def test_countrate_invalid_input(tmp_path, args, message):
    result = run_countrate(args, tmp_path)
    assert result.returncode == 1
    assert message in result.stderr
    assert "Traceback" not in result.stdout + result.stderr
    assert not (tmp_path / "xia2-error.txt").exists()
