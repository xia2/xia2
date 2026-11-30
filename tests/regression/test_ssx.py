from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess

import pytest
from dials.algorithms.scaling.scaling_library import determine_best_unit_cell
from dials.array_family import flex
from dxtbx.serialize import load
from iotbx import mtz


def check_output(main_dir, find_spots=False, index=False, integrate=False):
    assert find_spots is (main_dir / "batch_1" / "strong.refl").is_file()
    assert index is (main_dir / "batch_1" / "indexed.expt").is_file()
    assert index is (main_dir / "batch_1" / "indexed.refl").is_file()
    assert integrate is (main_dir / "batch_1" / "integrated_1.expt").is_file()
    assert integrate is (main_dir / "batch_1" / "integrated_1.refl").is_file()
    assert (main_dir / "xia2.ssx.log").is_file()
    assert integrate is (main_dir / "DataFiles" / "integrated_1_batch_1.expt").is_file()
    assert integrate is (main_dir / "DataFiles" / "integrated_1_batch_1.expt").is_file()


@pytest.mark.parametrize(
    "option,expected_success",
    [
        ("assess_crystals.images_to_use=3:5", [True, False, True]),
        ("batch_size=2", [False, False, True, False, True]),
        ("assess_crystals.n_crystals=2", [False, False, True, False, True]),
    ],
)
def test_assess_crystals(dials_data, tmp_path, option, expected_success):
    """
    Test a basic run. Expect to import and then do crystal assessment,
    and nothing more (for now).

    The options test the two modes of operation - either assess a specific
    image range or process cumulatively in batches until a given number of
    crystals are indexed, or all images are used.
    """

    ssx = dials_data("cunir_serial")
    # Set the max cell to avoid issue of a suitable max cell not being found
    # due to very thin batch size.
    with (tmp_path / "index.phil").open(mode="w") as f:
        f.write("indexing.max_cell=150")
    args = [shutil.which("xia2.ssx"), option, "indexing.phil=index.phil"]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    # want to test
    assert (tmp_path / "import").is_dir()
    assert (tmp_path / "import" / "file_input.json").is_file()

    with (tmp_path / "import" / "file_input.json").open(mode="r") as f:
        file_input = json.load(f)
        assert file_input["reference_geometry"] is None
        assert file_input["images"] == [os.fspath(ssx / "merlin0047_1700*.cbf")]

    assert (tmp_path / "assess_crystals").is_dir()
    assert (tmp_path / "assess_crystals" / "assess_crystals.json").is_file()
    assert (tmp_path / "assess_crystals" / "dials.cell_clusters.html").is_file()

    with open(tmp_path / "assess_crystals" / "assess_crystals.json") as f:
        data = json.load(f)
    assert data["success_per_image"] == expected_success


def test_import_phil_handling(dials_data, tmp_path):
    """Just run geometry refinement. This will do the refinement then reimport
    using the refined as reference."""
    ssx = dials_data("cunir_serial")
    with (tmp_path / "import.phil").open(mode="w") as f:
        f.write("geometry.beam.wavelength=1.36\ngeometry.detector.distance=247.6")
    with (tmp_path / "index.phil").open(mode="w") as f:
        f.write("indexing.max_cell=150")
    args = [
        shutil.which("xia2.ssx"),
        "steps=None",
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        "indexing.phil=index.phil",
        "dials_import.phil=import.phil",
        "max_lattices=1",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    imported_with_ref = load.experiment_list(tmp_path / "import" / "imported.expt")
    assert (
        imported_with_ref.beams()[0].get_wavelength() == 1.36
    )  # would be 1.37611 without import.phil
    assert (
        imported_with_ref.detectors()[0].to_dict()["panels"][0]["origin"][2] != -247.6
    )
    imported_without_ref = load.experiment_list(
        tmp_path / "geometry_refinement" / "imported.expt"
    )
    assert (
        imported_without_ref.beams()[0].get_wavelength() == 1.36
    )  # would be 1.37611 without import.phil
    assert (
        imported_without_ref.detectors()[0].to_dict()["panels"][0]["origin"][2]
        == -247.6
    )


@pytest.mark.parametrize(
    "option,expected_success",
    [
        ("geometry_refinement.images_to_use=3:5", [True, True, True]),
        ("batch_size=2", [False, True, True, True, True]),
        ("geometry_refinement.n_crystals=2", [False, True, True, True, True]),
    ],
)
def test_geometry_refinement(dials_data, tmp_path, option, expected_success):
    ssx = dials_data("cunir_serial")
    # Set the max cell to avoid issue of a suitable max cell not being found
    # due to very thin batch size.
    with (tmp_path / "index.phil").open(mode="w") as f:
        f.write("indexing.max_cell=150")
    args = [
        shutil.which("xia2.ssx"),
        "steps=None",
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        option,
        "indexing.phil=index.phil",
        "max_lattices=1",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    # Check that the processing went straight to geometry refinement and then
    # stopped before processing the batches
    assert not (tmp_path / "assess_crystals").is_dir()
    assert (tmp_path / "geometry_refinement").is_dir()
    reference = tmp_path / "geometry_refinement" / "refined.expt"
    assert reference.is_file()
    assert not (tmp_path / "batch_1").is_dir()

    # Test the data was reimported correctly ready for next run
    assert (tmp_path / "import").is_dir()
    assert (tmp_path / "import" / "file_input.json").is_file()
    assert (tmp_path / "import" / "imported.expt").is_file()
    with (tmp_path / "import" / "file_input.json").open(mode="r") as f:
        file_input = json.load(f)
        assert file_input["reference_geometry"] == os.fspath(reference)
        assert file_input["images"] == [os.fspath(ssx / "merlin0047_1700*.cbf")]

    # Inspect the output to check which images were used in refinement.
    assert (tmp_path / "geometry_refinement" / "geometry_refinement.json").is_file()
    assert (tmp_path / "geometry_refinement" / "dials.cell_clusters.html").is_file()
    with open(tmp_path / "geometry_refinement" / "geometry_refinement.json") as f:
        data = json.load(f)
    assert data["success_per_image"] == expected_success
    refined_expts = load.experiment_list(reference, check_format=False)
    assert len(refined_expts) == sum(expected_success)
    assert len(refined_expts.detectors()) == 1

    assert (tmp_path / "DataFiles" / "refined.expt").is_file()
    assert (tmp_path / "LogFiles" / "dials.ssx_refine.log").is_file()


@pytest.fixture
def refined_expt(dials_data, tmp_path):
    ssx = dials_data("cunir_serial")
    args = [
        shutil.which("xia2.ssx"),
        "steps=None",
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    assert (tmp_path / "geometry_refinement").is_dir()
    reference = tmp_path / "geometry_refinement" / "refined.expt"
    assert reference.is_file()
    refined_expts = load.experiment_list(reference, check_format=False)

    shutil.rmtree(tmp_path / "DataFiles")
    shutil.rmtree(tmp_path / "LogFiles")
    return refined_expts


@pytest.mark.parametrize(
    "starting",
    [True, False],
)
def test_run_with_reference(dials_data, tmp_path, refined_expt, starting):
    """
    Test running with a supplied reference geometry from a refined.expt.
    """
    refined_expt.as_file(tmp_path / "refined.expt")

    ssx = dials_data("cunir_serial")
    args = [
        shutil.which("xia2.ssx"),
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        "integration.algorithm=stills",
        "steps=find_spots+index+integrate",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))
    if starting:
        args.append(f"starting_geometry={os.fspath(tmp_path / 'refined.expt')}")
    else:
        args.append(f"reference_geometry={os.fspath(tmp_path / 'refined.expt')}")

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_output(tmp_path, find_spots=True, index=True, integrate=True)
    if starting:
        assert (tmp_path / "DataFiles" / "refined.expt").is_file()
        assert (tmp_path / "LogFiles" / "dials.ssx_refine.log").is_file()
    else:
        assert not (tmp_path / "DataFiles" / "refined.expt").is_file()
        assert not (tmp_path / "LogFiles" / "dials.ssx_refine.log").is_file()
    assert (tmp_path / "geometry_refinement" / "detector_models.pdf").is_file()


def test_slice_cbfs(dials_data, tmp_path, refined_expt):
    """
    Test slicing an image range from the cbf template
    """
    refined_expt.as_file(tmp_path / "refined.expt")

    ssx = dials_data("cunir_serial")
    args = [
        shutil.which("xia2.ssx"),
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        "integration.algorithm=stills",
        f"reference_geometry={os.fspath(tmp_path / 'refined.expt')}",
        "steps=find_spots+index",
        "max_lattices=1",
    ]
    args.append(
        "template=" + os.fspath(ssx / "merlin0047_17###.cbf:2:4")
    )  # i.e. 17002,17003,17004

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_output(tmp_path, find_spots=True, index=True, integrate=False)

    indexed = load.experiment_list(tmp_path / "batch_1" / "indexed.expt")
    images = []
    iset = indexed.imagesets()[0]
    for i, expt in enumerate(indexed):
        images.append(iset.get_image_identifier(i).split("_")[-1].rstrip(".cbf"))

    assert images == ["17002", "17003", "17004"]
    # Also check the correct images were reported in the indexing report.
    images = []
    with open(tmp_path / "batch_1" / "dials.ssx_index.log") as f:
        lines = f.readlines()
        for l in lines:
            if "merlin" in l:
                for p in l.split():
                    if "merlin" in p:
                        images.append(p.split("_")[-1].rstrip(".cbf"))
    assert images == ["17002", "17003", "17004"]


def test_full_run_without_reference(dials_data, tmp_path):
    ssx = dials_data("cunir_serial")
    d_min = 2.0
    d_max = 15.0
    args = [
        shutil.which("xia2.ssx"),
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        "integration.algorithm=stills",
        f"d_min={d_min}",
        "enable_live_reporting=True",
        "max_lattices=1",
        f"d_max={d_max}",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    # Now check that the processing went straight to geometry refinement
    assert not (tmp_path / "assess_crystals").is_dir()
    assert (tmp_path / "geometry_refinement").is_dir()
    reference = tmp_path / "geometry_refinement" / "refined.expt"
    assert reference.is_file()
    assert (tmp_path / "DataFiles" / "refined.expt").is_file()
    assert (tmp_path / "LogFiles" / "dials.ssx_refine.log").is_file()

    # Now check that the data was reimported with this reference
    assert (tmp_path / "import" / "file_input.json").is_file()
    with (tmp_path / "import" / "file_input.json").open(mode="r") as f:
        file_input = json.load(f)
        assert file_input["reference_geometry"] == os.fspath(reference)
        assert file_input["images"] == [os.fspath(ssx / "merlin0047_1700*.cbf")]
    expts = tmp_path / "import" / "imported.expt"
    assert expts.is_file()
    with_reference_identifiers = load.experiment_list(
        expts, check_format=False
    ).identifiers()

    # Check that the data were integrated with this new reference geometry
    assert (tmp_path / "batch_1").is_dir()
    assert (tmp_path / "batch_1/nuggets").is_dir()
    sliced_expts = tmp_path / "batch_1" / "imported.expt"
    assert sliced_expts.is_file()
    sliced_identifiers = load.experiment_list(
        sliced_expts, check_format=False
    ).identifiers()
    assert with_reference_identifiers == sliced_identifiers
    check_output(tmp_path, find_spots=True, index=True, integrate=True)
    assert len(list((tmp_path / "batch_1/nuggets").glob("nugget_index*"))) == 5
    assert len(list((tmp_path / "batch_1/nuggets").glob("nugget_integrate*"))) == 5

    # Check that data reduction completed.
    check_data_reduction_files(tmp_path, d_min=d_min, d_max=d_max)


def test_stepwise_run_without_reference(dials_data, tmp_path):
    ssx = dials_data("cunir_serial")
    args = [
        shutil.which("xia2.ssx"),
        "unit_cell=96.4,96.4,96.4,90,90,90",
        "space_group=P213",
        "integration.algorithm=stills",
        "d_min=2.0",
        "steps=find_spots+index+integrate",
    ]
    args.append("image=" + os.fspath(ssx / "merlin0047_1700*.cbf"))
    args.append("steps=find_spots")

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    # Now check that the processing went straight to geometry refinement
    assert not (tmp_path / "assess_crystals").is_dir()
    assert (tmp_path / "geometry_refinement").is_dir()
    reference = tmp_path / "geometry_refinement" / "refined.expt"
    assert reference.is_file()

    # Now check that the data was reimported with this reference
    assert (tmp_path / "import" / "file_input.json").is_file()
    with (tmp_path / "import" / "file_input.json").open(mode="r") as f:
        file_input = json.load(f)
        assert file_input["reference_geometry"] == os.fspath(reference)
        assert file_input["images"] == [os.fspath(ssx / "merlin0047_1700*.cbf")]
    expts = tmp_path / "import" / "imported.expt"
    assert expts.is_file()
    with_reference_identifiers = load.experiment_list(
        expts, check_format=False
    ).identifiers()

    # Check that find_spots was run with this new reference geometry
    assert (tmp_path / "batch_1").is_dir()
    sliced_expts = tmp_path / "batch_1" / "imported.expt"
    assert sliced_expts.is_file()
    sliced_identifiers = load.experiment_list(
        sliced_expts, check_format=False
    ).identifiers()
    assert with_reference_identifiers == sliced_identifiers
    check_output(tmp_path, find_spots=True)

    # Now rerun, check nothing further done if forgetting to specify geometry
    # Should exit with returncode 1.
    args[-1] = "steps=index"
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert result.returncode == 1
    check_output(tmp_path, find_spots=True)

    # Now specify geometry
    args.append("reference_geometry=geometry_refinement/refined.expt")
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_output(tmp_path, find_spots=True, index=True)

    # Now specify geometry
    args[-2] = "steps=integrate"
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_output(tmp_path, find_spots=True, index=True, integrate=True)


def check_data_reduction_files(
    tmp_path,
    reindex=True,
    reference=False,
    d_min=None,
    d_max=None,
    cosym_backend="dials",
):
    assert (tmp_path / "data_reduction").is_dir()
    assert reindex is (tmp_path / "data_reduction" / "reindex").is_dir()
    assert reindex is (tmp_path / "LogFiles" / "dials.cosym.0.log").is_file()
    if cosym_backend == "dials":
        assert reindex is (tmp_path / "LogFiles" / "dials.cosym.0.html").is_file()
    else:
        # quicken writes its output to its own log, not an html report
        assert reindex is not (tmp_path / "LogFiles" / "dials.cosym.0.html").is_file()
    assert (tmp_path / "data_reduction" / "scale").is_dir()
    assert (tmp_path / "data_reduction" / "merge" / "all" / "merged.mtz").is_file()
    assert (tmp_path / "DataFiles" / "merged.mtz").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.html").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.log").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.json").is_file()
    if reference:
        scaled_refl = tmp_path / "DataFiles" / "scaled_batch1.refl"
        assert scaled_refl.is_file()
        assert (tmp_path / "DataFiles" / "scaled_batch1.expt").is_file()
        assert (tmp_path / "LogFiles" / "dials.scale.scaled_batch1.log").is_file()
    else:
        scaled_refl = tmp_path / "DataFiles" / "scaled.refl"
        assert scaled_refl.is_file()
        assert (tmp_path / "DataFiles" / "scaled.expt").is_file()
        assert (tmp_path / "LogFiles" / "dials.scale.log").is_file()
    if d_min or d_max:
        refls = flex.reflection_table.from_file(scaled_refl)
        refls = refls.select(refls.get_flags(refls.flags.scaled))
        if d_max:
            assert flex.max(refls["d"]) < d_max
        if d_min:
            assert flex.min(refls["d"]) > d_min
    else:
        assert (
            tmp_path / "data_reduction" / "merge" / "all" / "merged_full.mtz"
        ).is_file()


def check_data_reduction_files_on_scaled_only(tmp_path, reference=False):
    assert (tmp_path / "data_reduction").is_dir()
    assert not (tmp_path / "data_reduction" / "reindex").is_dir()
    assert not (tmp_path / "LogFiles" / "dials.cosym.0.log").is_file()
    assert not (tmp_path / "LogFiles" / "dials.cosym.0.html").is_file()
    assert (tmp_path / "data_reduction" / "merge").is_dir()
    assert (tmp_path / "data_reduction" / "merge" / "all" / "merged.mtz").is_file()
    assert (tmp_path / "DataFiles" / "merged.mtz").is_file()
    assert (tmp_path / "data_reduction" / "merge" / "all" / "merged_full.mtz").is_file()
    assert (tmp_path / "DataFiles" / "merged_full.mtz").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.html").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.log").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge.json").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge_full.html").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge_full.log").is_file()
    assert (tmp_path / "LogFiles" / "dials.merge_full.json").is_file()


# For testing data reduction, there are a few different paths.
# Processing can be done on integrated data, only on previously scaled data,
# or on a mix of new data and previously scaled.
# Processing can be done with or without a reference pdb model
# There can be an indexing ambiguity or not

# With a reference - reindexing is done against this if idx ambiguity. New data is
# scaled. Any previously scaled data is merged in at the end.
# Without a reference - if idx ambiguity, unscaled input data is reindexed in
# batches, then all data (scaled plus unscaled) must be reindexed together in
# batch mode. Then all data is scaled together


@pytest.mark.parametrize(
    "pdb_model,idx_ambiguity",
    [(True, True), (True, False), (False, True), (False, False)],
)
def test_ssx_reduce(dials_data, tmp_path, pdb_model, idx_ambiguity):
    """Test ssx_reduce in the case of an indexing ambiguity or not.

    Test with and without a reference model, plus processing integrated,
    scaled, and integrated+scaled data.
    """
    ssx = dials_data("cunir_serial_processed")
    if not idx_ambiguity:
        # Reindex to P432, which doesn't have an indexing ambiguity.
        cmd = [
            shutil.which("dials.reindex"),
            f"{ssx / 'integrated.refl'}",
            f"{ssx / 'integrated.expt'}",
            "space_group=P432",
        ]
        result = subprocess.run(
            cmd,
            cwd=tmp_path,
            capture_output=True,
        )

        assert not result.returncode
        assert not result.stderr
        expts = tmp_path / "reindexed.expt"
        refls = tmp_path / "reindexed.refl"
        args = [
            shutil.which("xia2.ssx_reduce"),
            f"{refls}",
            f"{expts}",
        ]  # note - pass as files rather than directory to test that input option
        cosym_phil = "d_min=1.8"
    else:
        args = [shutil.which("xia2.ssx_reduce"), f"directory={ssx}", "batch_size=2"]
        cosym_phil = "d_min=1.8\ncc_weights=None\nweights=None"
        # forcing a stupidly small batch size can cause cosym failures, so change some options
    extra_args = []
    if pdb_model:
        model = dials_data("cunir_serial") / "2BW4.pdb"
        extra_args.append(f"model={str(model)}")
    # also test using scaling and cosym phil files
    scaling_phil = "reflection_selection.Isigma_range=3.0,0.0"
    with open(tmp_path / "scaling.phil", "w") as f:
        f.write(scaling_phil)
    with open(tmp_path / "cosym.phil", "w") as f:
        f.write(cosym_phil)
    extra_args.append(f"symmetry.phil={tmp_path / 'cosym.phil'}")
    extra_args.append(f"scaling.phil={tmp_path / 'scaling.phil'}")

    result = subprocess.run(args + extra_args, cwd=tmp_path, capture_output=True)
    assert not result.returncode
    assert not result.stderr
    check_data_reduction_files(tmp_path, reference=pdb_model, reindex=idx_ambiguity)

    # now run again only on previously scaled data
    pathlib.Path.mkdir(tmp_path / "reduce")
    args = (
        [
            shutil.which("xia2.ssx_reduce"),
            "steps=merge",
        ]
        + list((tmp_path / "DataFiles").glob("scale*"))
        + extra_args
    )
    result = subprocess.run(args, cwd=tmp_path / "reduce", capture_output=True)
    assert not result.returncode
    assert not result.stderr
    check_data_reduction_files_on_scaled_only(tmp_path / "reduce", reference=pdb_model)


_FAKE_QUICKEN = (
    """#!/usr/bin/env python3
"""
    + '''"""A stand-in for the quicken program, for testing: it implements the
``quicken scale`` and ``quicken cosym`` subcommands by running the DIALS
ScalingAlgorithm / cosym in-process on the given input, translating the
quicken-style options into dials.scale / dials.cosym options, and writing the
output to the requested paths."""
import sys

# quicken option -> dials.scale phil option
_TRANSLATIONS = {
    "d_min": "cut_data.d_min",
    "d_max": "cut_data.d_max",
    "reference": "scaling_options.reference",
    "reference_model.k_sol": "scaling_options.reference_model.k_sol",
    "reference_model.b_sol": "scaling_options.reference_model.b_sol",
}

# the same scaling setup xia2 uses when it scales in-process
_DEFAULTS = """
model=KB
scaling_options.full_matrix=False
scaling_options.nproc=8
weighting.error_model.reset_error_model=True
scaling_options.outlier_rejection=simple
scaling_options.outlier_zmax=4.0
reflection_selection.intensity_choice=sum
reflection_selection.method=intensity_ranges
reflection_selection.Isigma_range=2.0,0.0
output.additional_stats=True
"""

# the same cosym setup xia2 uses when it runs cosym in-process
_COSYM_DEFAULTS = """
min_i_mean_over_sigma_mean=0.5
unit_cell_clustering.threshold=None
cc_weights=sigma
weights=count
minimization.engine=scipy
"""


def run_scale(args):
    in_expt, in_refl = args[1], args[2]
    out_expt = out_refl = None
    phil_lines = []
    for opt in args[3:]:
        if "=" not in opt:
            # a user-provided phil file
            with open(opt) as f:
                phil_lines.append(f.read())
            continue
        key, _, value = opt.partition("=")
        if key == "output.experiments":
            out_expt = value
        elif key == "output.reflections":
            out_refl = value
        elif key == "nproc":
            # dials only uses this to partition the data into blocks for
            # the scale calculation, and on very small datasets the fitted
            # scale factors depend on the number of blocks. Use the fixed
            # value from _DEFAULTS, the one xia2 uses for in-process
            # scaling.
            pass
        elif key == "partiality_threshold":
            phil_lines.append(f"reflection_selection.min_partiality={value}")
            phil_lines.append(f"cut_data.partiality_cutoff={value}")
        else:
            phil_lines.append(f"{_TRANSLATIONS.get(key, key)}={value}")
    if not (out_expt and out_refl):
        print("quicken scale: missing output.experiments/output.reflections",
              file=sys.stderr)
        return 1

    import iotbx.phil
    from dials.algorithms.scaling.algorithm import ScalingAlgorithm
    from dials.array_family import flex
    from dials.command_line.scale import phil_scope
    from dxtbx.serialize import load

    working = phil_scope.fetch(
        iotbx.phil.parse(_DEFAULTS + "\\n" + "\\n".join(phil_lines))
    ).extract()
    expts = load.experiment_list(in_expt, check_format=False)
    tables = [flex.reflection_table.from_file(in_refl)]
    scaler = ScalingAlgorithm(working, expts, tables)
    scaler.run()
    scaled_expts, scaled_table = scaler.finish()
    scaled_expts.as_file(out_expt)
    scaled_table.as_file(out_refl)
    print(f"quicken: scaled {in_refl} -> {out_refl}")
    return 0


def run_cosym(args):
    in_expt, in_refl = args[1], args[2]
    out_expt = out_refl = None
    top_lines = []    # xia2 settings that always take precedence
    low_lines = []    # e.g. d_min: the user phil may override these
    user_phil = None
    for opt in args[3:]:
        if "=" not in opt:
            # a user-provided phil file
            with open(opt) as f:
                user_phil = f.read()
            continue
        key, _, value = opt.partition("=")
        if key == "output.experiments":
            out_expt = value
        elif key == "output.reflections":
            out_refl = value
        elif key == "nproc":
            pass
        elif key == "space_group":
            top_lines.append(f"space_group={value}")
        else:
            low_lines.append(f"{key}={value}")
    if not (out_expt and out_refl):
        print("quicken cosym: missing output.experiments/output.reflections",
              file=sys.stderr)
        return 1

    import iotbx.phil
    from dials.array_family import flex
    from dials.command_line.cosym import cosym, phil_scope
    from dials.command_line.cosym import register_default_cosym_observers
    from dxtbx.serialize import load

    # as in xia2: its own cosym setup, overridden by the user phil,
    # overridden by its own fixed settings
    sources = [iotbx.phil.parse(_COSYM_DEFAULTS + "\\n" + "\\n".join(low_lines))]
    if user_phil:
        sources.append(iotbx.phil.parse(user_phil))
    sources.append(iotbx.phil.parse("\\n".join(top_lines)))
    working = phil_scope.fetch(sources=sources).extract()
    expts = load.experiment_list(in_expt, check_format=False)
    table = flex.reflection_table.from_file(in_refl)
    instance = cosym(expts, table.split_by_experiment_id(), working)
    register_default_cosym_observers(instance)
    instance.run()
    instance.experiments.as_file(out_expt)
    flex.reflection_table.concat(instance.reflections).as_file(out_refl)
    print(f"quicken: cosym'd {in_refl} -> {out_refl}")
    return 0


def main():
    args = sys.argv[1:]
    if not args or args[0] not in ("scale", "cosym"):
        print(f"quicken: expected 'scale' or 'cosym' subcommand, got {args}",
              file=sys.stderr)
        return 1
    if args[0] == "scale":
        return run_scale(args)
    return run_cosym(args)


if __name__ == "__main__":
    sys.exit(main())
'''
)


def test_ssx_reduce_with_quicken_scaling(dials_data, tmp_path):
    """The scaling stage can be delegated to an external program: with
    scaling.backend=quicken, xia2.ssx_reduce calls out to the quicken program
    (here a stand-in that does real in-process DIALS scaling) instead of
    scaling in-process. The small batch size means the reindexing step scales
    the batches in parallel, each via a separate quicken call."""
    ssx = dials_data("cunir_serial_processed")
    quicken = tmp_path / "quicken"
    quicken.write_text(_FAKE_QUICKEN)
    quicken.chmod(0o755)
    with open(tmp_path / "cosym.phil", "w") as f:
        f.write("d_min=1.8\ncc_weights=None\nweights=None\n")
    with open(tmp_path / "scaling.phil", "w") as f:
        f.write("reflection_selection.Isigma_range=3.0,0.0")
    args = [
        shutil.which("xia2.ssx_reduce"),
        f"directory={ssx}",
        "batch_size=2",
        "symmetry.phil=cosym.phil",
        "scaling.phil=scaling.phil",
        "scaling.backend=quicken",
        f"quicken.executable={quicken}",
    ]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode, result.stderr
    assert not result.stderr
    check_data_reduction_files(tmp_path, reindex=True)
    # the scaling stage was done by the external program, not in-process:
    # the batches, scaled in parallel in the reindex step, and the final scale
    reindex_wd = tmp_path / "data_reduction" / "reindex"
    assert sorted(p.name for p in reindex_wd.glob("quicken.scale.batch*.log")) == [
        "quicken.scale.batch1.log",
        "quicken.scale.batch2.log",
    ]
    for b in [1, 2]:
        log = (reindex_wd / f"quicken.scale.batch{b}.log").read_text()
        assert f"{quicken} scale input.batch{b}.expt input.batch{b}.refl" in log
        # the user-supplied scaling phil is passed to quicken as a file argument
        assert str(tmp_path / "scaling.phil") in log
    quicken_log = tmp_path / "data_reduction" / "scale" / "quicken.scale.log"
    assert quicken_log.is_file()
    log = quicken_log.read_text()
    assert f"{quicken} scale input.expt input.refl" in log
    assert "output.experiments=scaled.expt" in log
    assert "output.reflections=scaled.refl" in log
    assert str(tmp_path / "scaling.phil") in log


def test_ssx_reduce_with_quicken_cosym(dials_data, tmp_path):
    """The symmetry analysis (cosym) stage can be delegated to an external
    program: with symmetry.backend=quicken, xia2.ssx_reduce calls out to the
    quicken program (here a stand-in that does real in-process DIALS cosym)
    instead of running dials.cosym in-process - once per batch, in parallel,
    to resolve the indexing ambiguities, and again on the scaled batches to
    reindex them consistently."""
    ssx = dials_data("cunir_serial_processed")
    quicken = tmp_path / "quicken"
    quicken.write_text(_FAKE_QUICKEN)
    quicken.chmod(0o755)
    with open(tmp_path / "cosym.phil", "w") as f:
        f.write("d_min=1.8\ncc_weights=None\nweights=None\n")
    with open(tmp_path / "scaling.phil", "w") as f:
        f.write("reflection_selection.Isigma_range=3.0,0.0")
    args = [
        shutil.which("xia2.ssx_reduce"),
        f"directory={ssx}",
        "batch_size=2",
        "symmetry.phil=cosym.phil",
        "scaling.phil=scaling.phil",
        "symmetry.backend=quicken",
        f"quicken.executable={quicken}",
    ]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode, result.stderr
    assert not result.stderr
    check_data_reduction_files(tmp_path, reindex=True, cosym_backend="quicken")
    # the symmetry analysis was done by the external program, not in-process:
    # once per batch (in parallel) to resolve the indexing ambiguities
    reindex_wd = tmp_path / "data_reduction" / "reindex"
    cosym_logs = sorted(p.name for p in reindex_wd.glob("quicken.cosym.*.log"))
    assert cosym_logs
    for index, logname in enumerate(cosym_logs):
        assert f"quicken.cosym.{index}.log" == logname
        log = (reindex_wd / logname).read_text()
        assert f"{quicken} cosym input.{index}.expt input.{index}.refl" in log
        assert f"output.experiments=processed_{index}.expt" in log
        assert f"output.reflections=processed_{index}.refl" in log
        # the user-supplied cosym phil is passed to quicken as a file argument
        assert str(tmp_path / "cosym.phil") in log
    # and again on the scaled batches, all together in a single call
    joint_log = reindex_wd / "quicken.cosym_reindex.log"
    assert joint_log.is_file()
    log = joint_log.read_text()
    assert f"{quicken} cosym input.expt input.refl" in log
    assert "output.experiments=reindexed.expt" in log
    assert "output.reflections=reindexed.refl" in log


@pytest.mark.xfail(
    os.name == "nt",
    reason="Failures due to translated paths; see https://github.com/cctbx/dxtbx/issues/613",
)
def test_reduce_h5(dials_data, tmp_path):
    """Test the data reduction on data from h5 format. Use as an opportunity to test
    groupings too for h5 data."""
    ssx = dials_data("dtpb_serial_processed")
    grouping_yml = """
metadata:
  well_id:
    "/dls/mx/data/nt30330/nt30330-15/VMXi-AB1698/well_39/images/image_58763.nxs" : 39
    "/dls/mx/data/nt30330/nt30330-15/VMXi-AB1698/well_42/images/image_58766.nxs" : 42
grouping:
  merge_by:
    values:
      - well_id
"""
    files = [
        os.fspath(ssx / "well39_batch12_integrated.expt"),
        os.fspath(ssx / "well39_batch12_integrated.refl"),
        os.fspath(ssx / "well42_batch6_integrated.expt"),
        os.fspath(ssx / "well42_batch6_integrated.refl"),
    ]
    with open(tmp_path / "example.yaml", "w") as f:
        f.write(grouping_yml)

    args = [shutil.which("xia2.ssx_reduce"), "grouping=example.yaml"] + files
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode
    assert not result.stderr
    output_names = [f"group_{i}" for i in [1, 2]]
    for n in output_names:
        assert (tmp_path / "DataFiles" / f"{n}.mtz").is_file()
        assert (tmp_path / "LogFiles" / f"dials.merge.{n}.html").is_file()

    g1_mtz = mtz.object(
        file_name=os.fspath(tmp_path / "DataFiles" / f"{output_names[0]}_full.mtz")
    )
    assert abs(g1_mtz.n_reflections() - 6791) < 10
    g2_mtz = mtz.object(
        file_name=os.fspath(tmp_path / "DataFiles" / f"{output_names[1]}_full.mtz")
    )
    assert abs(g2_mtz.n_reflections() - 10276) < 10


@pytest.mark.parametrize(
    "grouping_option",
    ["yaml", "dose_series_repeat", "series_repeat", "series_repeat_integer"],
)
def test_reduce_with_grouping(dials_data, tmp_path, grouping_option):
    """Test the features for defining merge groups i.e. a grouping yaml file,
    the dose_series_repeat option and the series_repeat option (as both a
    list of names and an integer).
    """
    ssx = dials_data("cunir_serial_processed")
    ssx_data = dials_data("cunir_serial")
    args = [shutil.which("xia2.ssx_reduce"), f"directory={ssx}", "d_min=1.7"]
    extra_args = []
    model = dials_data("cunir_serial") / "2BW4.pdb"
    extra_args.append(f"model={str(model)}")
    # also test using scaling and cosym phil files
    cosym_phil = "d_min=1.8"
    scaling_phil = "reflection_selection.Isigma_range=3.0,0.0"
    with open(tmp_path / "scaling.phil", "w") as f:
        f.write(scaling_phil)
    with open(tmp_path / "cosym.phil", "w") as f:
        f.write(cosym_phil)
    extra_args.append("symmetry.phil=cosym.phil")
    extra_args.append("scaling.phil=scaling.phil")

    # pretend that this is some dose series data
    if grouping_option == "yaml":
        grouping = f"""
metadata:
    dose_point:
        {os.fspath(ssx_data / "merlin0047_#####.cbf")} : "repeat=2"
grouping:
    merge_by:
        values:
            - dose_point
        """
        with open(tmp_path / "example.yaml", "w") as f:
            f.write(grouping)
        extra_args.append("grouping=example.yaml")
        output_names = ["group_1", "group_2"]
    elif grouping_option == "dose_series_repeat":
        extra_args.append("dose_series_repeat=2")
        output_names = ["dose_1", "dose_2"]
    elif grouping_option == "series_repeat_integer":
        extra_args.append("series_repeat=2")
        output_names = ["group_0", "group_1"]
    else:
        extra_args.append("series_repeat=first,second")
        output_names = ["first", "second"]

    result = subprocess.run(args + extra_args, cwd=tmp_path, capture_output=True)
    assert not result.returncode
    assert not result.stderr
    for n in output_names:
        assert (tmp_path / "DataFiles" / f"{n}.mtz").is_file()
        assert (tmp_path / "LogFiles" / f"dials.merge.{n}.html").is_file()

    g1_mtz = mtz.object(
        file_name=os.fspath(tmp_path / "DataFiles" / f"{output_names[0]}.mtz")
    )
    n_g1 = g1_mtz.n_reflections()
    with open(tmp_path / "LogFiles" / f"dials.merge.{output_names[0]}.json") as f:
        data_1 = json.load(f)
    n_g1_unique = sum(data_1["1.37611"]["merging_stats"]["n_uniq"])
    g2_mtz = mtz.object(
        file_name=os.fspath(tmp_path / "DataFiles" / f"{output_names[1]}.mtz")
    )
    n_g2 = g2_mtz.n_reflections()
    with open(tmp_path / "LogFiles" / f"dials.merge.{output_names[1]}.json") as f:
        data_2 = json.load(f)
    n_g2_unique = sum(data_2["1.37611"]["merging_stats"]["n_uniq"])
    # A test to check things have made it to the right output files
    assert n_g1 != n_g2
    assert n_g1_unique == n_g1
    assert n_g2_unique == n_g2
    assert not (tmp_path / "DataFiles" / "merged.mtz").is_file()

    # now rerun with a res limit on one group. Should be able to just process straight from
    # the group files for fast merging.
    args = [shutil.which("xia2.ssx_reduce"), "d_min=3.0", "steps=merge"]
    group_dir = tmp_path / "data_reduction" / "merge" / output_names[0]
    args += list(group_dir.glob("group*.expt"))
    args += list(group_dir.glob("group*.refl"))

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode
    assert not result.stderr
    assert (tmp_path / "DataFiles" / "merged.mtz").is_file()


@pytest.mark.parametrize(
    ("cluster_args", "reference", "expected_results"),
    [
        (
            ["clustering.threshold=1"],
            False,
            {
                "best_unit_cell": [96.411, 96.411, 96.411, 90.0, 90.0, 90.0],
                "n_cryst": 3,
            },
        ),
        (
            [
                "central_unit_cell=96.4,96.4,96.4,90,90,90",
                "absolute_length_tolerance=0.015",
            ],
            False,
            {
                "best_unit_cell": [96.4107, 96.4107, 96.4107, 90.0, 90.0, 90.0],
                "n_cryst": 4,
            },
        ),
        (
            ["absolute_length_tolerance=0.001"],
            False,
            {
                "best_unit_cell": [96.4107, 96.4107, 96.4107, 90.0, 90.0, 90.0],
                "n_cryst": 2,
            },
        ),
        (
            ["filtering.method=Isigma", "mean_i_over_sigma_threshold=1.5"],
            False,
            {
                "best_unit_cell": [96.410488, 96.410488, 96.410488, 90.0, 90.0, 90.0],
                "n_cryst": 3,
            },
        ),
        (
            ["filtering.method=deltacchalf", "stdcutoff=0.5"],
            False,
            {
                "best_unit_cell": [96.402166, 96.402166, 96.402166, 90.0, 90.0, 90.0],
                "n_cryst": 4,
            },
        ),
        (
            ["filtering.method=deltacchalf", "stdcutoff=0.5"],
            True,
            {
                "best_unit_cell": [96.410488, 96.410488, 96.410488, 90.0, 90.0, 90.0],
                "n_cryst": 3,
            },
        ),
    ],
)
def test_ssx_reduce_filter_options(
    dials_data,
    tmp_path,
    cluster_args: list[str],
    reference: bool,
    expected_results: dict,
):
    ssx = dials_data("cunir_serial_processed")
    args = [shutil.which("xia2.ssx_reduce"), f"directory={ssx}"] + cluster_args
    if reference:
        model = dials_data("cunir_serial") / "2BW4.pdb"
        args.append(f"model={str(model)}")
    cosym_phil = "d_min=1.8\ncc_weights=None\nweights=None"
    with open(tmp_path / "cosym.phil", "w") as f:
        f.write(cosym_phil)
    args.append(f"symmetry.phil={tmp_path / 'cosym.phil'}")

    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_data_reduction_files(
        tmp_path, d_min=0.01, reference=reference
    )  # no _full files expected
    if reference:
        expts = load.experiment_list(tmp_path / "DataFiles" / "scaled_batch1.expt")
    else:
        expts = load.experiment_list(tmp_path / "DataFiles" / "scaled.expt")
    assert len(expts) == expected_results["n_cryst"]

    assert list(determine_best_unit_cell(expts).parameters()) == pytest.approx(
        expected_results["best_unit_cell"]
    )


def test_on_sacla_data(dials_data, tmp_path):
    sacla_path = dials_data("image_examples")
    image = sacla_path / "SACLA-MPCCD-run266702-0-subset.h5"
    # NB need to set gain, as using reference from detector overwrites gain to 1
    # error with reference geom file? Alt is to manually set detector distance in
    # import.
    find_spots_phil = """spotfinder.threshold.dispersion.gain=10"""
    fp = tmp_path / "sf.phil"
    with open(fp, "w") as f:
        f.write(find_spots_phil)
    geometry = (
        sacla_path / "SACLA-MPCCD-run266702-0-subset-refined_experiments_level1.json"
    )
    args = [
        shutil.which("xia2.ssx"),
        f"image={image}",
        f"reference_geometry={geometry}",
        "space_group = P43212",
        "unit_cell=77,77,37,90,90,90",
        "min_spot_size=2",
        "integration.algorithm=stills",
        f"spotfinding.phil={fp}",
    ]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr
    check_output(tmp_path, find_spots=True, index=True, integrate=True)

    imported = load.experiment_list(
        tmp_path / "import" / "imported.expt", check_format=False
    )
    assert len(imported) == 4
    assert len(imported.imagesets()) == 1
    assert (tmp_path / "DataFiles" / "merged.mtz").is_file()


def test_on_sacla_data_slice(dials_data, tmp_path):
    "Just import to check the slicing functionality"
    sacla_path = dials_data("image_examples")
    image = sacla_path / "SACLA-MPCCD-run266702-0-subset.h5:3:4"
    geometry = (
        sacla_path / "SACLA-MPCCD-run266702-0-subset-refined_experiments_level1.json"
    )
    find_spots_phil = """spotfinder.threshold.dispersion.gain=10"""
    fp = tmp_path / "sf.phil"
    with open(fp, "w") as f:
        f.write(find_spots_phil)
    args = [
        shutil.which("xia2.ssx"),
        f"image={image}",
        f"reference_geometry={geometry}",
        "space_group = P43212",
        "unit_cell=77,77,37,90,90,90",
        "min_spot_size=2",
        "steps=find_spots+index",
        f"spotfinding.phil={fp}",
        "max_lattices=1",
    ]
    result = subprocess.run(args, cwd=tmp_path, capture_output=True)
    assert not result.returncode and not result.stderr

    imported = load.experiment_list(
        tmp_path / "import" / "imported.expt", check_format=False
    )
    assert len(imported) == 2
    assert len(imported.imagesets()) == 1
    assert imported.scans()[0].get_image_range() == (3, 3)
    assert imported.scans()[1].get_image_range() == (4, 4)

    indexed = load.experiment_list(
        tmp_path / "batch_1" / "indexed.expt", check_format=False
    )

    assert indexed[0].scan.get_image_range() == (4, 4)  # i.e. the fourth image
