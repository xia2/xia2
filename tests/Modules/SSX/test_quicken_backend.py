from __future__ import annotations

import json
import subprocess

import iotbx.phil
import pytest
from cctbx import sgtbx, uctbx
from dials.array_family import flex
from dxtbx.model import Beam, Crystal, Experiment, ExperimentList, Scan

from xia2.Modules.SSX import data_integration_programs as dip
from xia2.Modules.SSX import data_reduction_programs as drp
from xia2.Modules.SSX.data_reduction_definitions import FilePair, ReductionParams
from xia2.Modules.SSX.xia2_ssx import full_phil_str

phil_scope = iotbx.phil.parse(full_phil_str)


def _params(phil_str=""):
    """Working parameters from space-separated assignments."""
    text = "\n".join(phil_str.split())
    return phil_scope.fetch(source=iotbx.phil.parse(text)).extract()


def test_backend_defaults_and_choice():
    p = _params()
    assert dip.SpotfindingParams.from_phil(p).backend == "dials"
    assert dip.IndexingParams.from_phil(p).backend == "dials"
    p = _params(
        "spotfinding.backend=quicken indexing.backend=quicken "
        "quicken.executable=/opt/quicken"
    )
    s = dip.SpotfindingParams.from_phil(p)
    i = dip.IndexingParams.from_phil(p)
    assert (s.backend, s.quicken) == ("quicken", "/opt/quicken")
    assert (i.backend, i.quicken) == ("quicken", "/opt/quicken")


def test_quicken_index_arguments(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        # quicken writes the summary; no image indexed, so no expt or refl.
        summary = next(a for a in cmd if a.startswith("output.summary="))
        with open(summary.split("=", 1)[1], "w") as f:
            json.dump({"0": [{"Image": "x.nxs-1", "n_indexed": 0, "n_strong": 3}]}, f)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    p = _params(
        "indexing.backend=quicken indexing.unit_cell=51,51,51,90,90,90 space_group=I23 "
        "indexing.max_lattices=3 multiprocessing.nproc=4"
    )
    expts, refls, summary = dip.quicken_index(dip.IndexingParams.from_phil(p))
    cmd = calls[0]
    assert cmd[:4] == ["quicken", "index", "imported.expt", "strong.refl"]
    assert "indexing.known_symmetry.unit_cell=51.0,51.0,51.0,90.0,90.0,90.0" in cmd
    assert "indexing.known_symmetry.space_group=I 2 3" in cmd
    assert "indexing.multiple_lattice_search.max_lattices=3" in cmd
    assert "nproc=4" in cmd
    assert isinstance(expts, ExperimentList) and len(expts) == 0
    assert isinstance(refls, flex.reflection_table) and len(refls) == 0
    assert summary == {0: [{"Image": "x.nxs-1", "n_indexed": 0, "n_strong": 3}]}
    assert (tmp_path / "quicken.index.log").is_file()


def test_quicken_failure_is_reported(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        dip.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, "", "ERROR bad input"),
    )
    params = dip.SpotfindingParams.from_phil(_params("spotfinding.backend=quicken"))
    with pytest.raises(RuntimeError, match="bad input"):
        dip.quicken_find_spots(params)


def test_quicken_missing(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    params = dip.SpotfindingParams.from_phil(
        _params("spotfinding.backend=quicken quicken.executable=/no/such/quicken")
    )
    with pytest.raises(RuntimeError, match="quicken.executable"):
        dip.quicken_find_spots(params)


def test_quicken_integrate_arguments(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    p = _params(
        "integration.backend=quicken d_min=1.8 multiprocessing.nproc=4 "
        "integration.ellipsoid.rlp_mosaicity=simple1"
    )
    params = dip.IntegrationParams.from_phil(p)
    assert (params.backend, params.quicken) == ("quicken", "quicken")
    cryst = Crystal((51, 0, 0), (0, 51, 0), (0, 0, 51), space_group_symbol="I23")
    assert dip.quicken_integrate(params, cryst) == []
    cmd = calls[0]
    assert cmd[:5] == [
        "quicken",
        "integrate",
        "indexed.expt",
        "indexed.refl",
        "quicken_integrate_defaults.phil",
    ]
    assert "nproc=4" in cmd
    assert "profile.ellipsoid.rlp_mosaicity.model=simple1" in cmd
    assert "prediction.d_min=1.8" in cmd
    # A cubic cell has 1 free parameter: max(1 + 3 + 1, 1 + 1) = 5.
    defaults = (tmp_path / "quicken_integrate_defaults.phil").read_text().split()
    assert defaults == [
        "output.batch_size=1000",
        "profile.ellipsoid.refinement.min_n_reflections=5",
    ]


def _minimal_expts_and_table():
    """A one-experiment experiment list and a small reflection table, enough to
    be written to and read back from .expt/.refl files."""
    crystal = Crystal((51, 0, 0), (0, 51, 0), (0, 0, 51), space_group_symbol="P1")
    scan = Scan(image_range=[0, 90], oscillation=[0.0, 1.0])
    beam = Beam(s0=(0.0, 0.0, 1.01))
    elist = ExperimentList()
    elist.append(Experiment(identifier="0", beam=beam, scan=scan, crystal=crystal))
    table = flex.reflection_table()
    table.resize(3)
    table["id"] = flex.int([0, 0, 0])
    table["miller_index"] = flex.miller_index([(1, 0, 0), (0, 1, 0), (0, 0, 1)])
    return elist, table


def _quicken_params(**overrides):
    """A ReductionParams configured for the quicken scaling backend."""
    kwargs = {
        "nproc": 4,
        "scaling_backend": "quicken",
        "quicken": "quicken",
    }
    kwargs.update(overrides)
    return ReductionParams(sgtbx.space_group_info("P1").group(), **kwargs)


def _settings(path):
    return [line.strip() for line in path.read_text().splitlines() if line.strip()]


def test_quicken_scale_arguments(tmp_path, monkeypatch):
    """The scaling stage calls out to the external program instead of scaling
    in-process, passing the input pairs in order and dials.scale's settings as
    PHIL files, and reads back the scaled output it produces."""
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        # quicken writes the scaled output we asked it to.
        for key in ("output.experiments=", "output.reflections="):
            suffix = next(a for a in cmd if a.startswith(key)).split("=", 1)[1]
            (tmp_path / suffix).write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    inputs = [
        FilePair(tmp_path / "a.expt", tmp_path / "a.refl"),
        FilePair(tmp_path / "b.expt", tmp_path / "b.refl"),
    ]
    params = _quicken_params(d_min=1.8, anomalous=True)
    out_expt, out_refl = drp.quicken_scale(
        tmp_path, inputs, params, "scaled.expt", "scaled.refl"
    )
    cmd = calls[0]
    assert cmd == [
        "quicken",
        "scale",
        str(tmp_path / "a.expt"),
        str(tmp_path / "a.refl"),
        str(tmp_path / "b.expt"),
        str(tmp_path / "b.refl"),
        "input.defaults.phil",
        "input.xia2.phil",
        "output.experiments=scaled.expt",
        "output.reflections=scaled.refl",
        "nproc=4",
    ]
    defaults = _settings(tmp_path / "input.defaults.phil")
    assert "model=KB" in defaults
    assert "scaling_options.nproc=8" in defaults
    settings = _settings(tmp_path / "input.xia2.phil")
    assert "anomalous=True" in settings
    assert "reflection_selection.min_partiality=0.25" in settings
    assert "cut_data.partiality_cutoff=0.25" in settings
    assert "cut_data.d_min=1.8" in settings
    # the files hold exactly the settings dials.scale is given
    working = drp.scaling_phil_scope.fetch(
        sources=[
            iotbx.phil.parse((tmp_path / "input.defaults.phil").read_text()),
            iotbx.phil.parse((tmp_path / "input.xia2.phil").read_text()),
        ]
    )
    _, diff_phil = drp._extract_scaling_params(params)
    assert (
        drp.scaling_phil_scope.fetch_diff(source=working).as_str() == diff_phil.as_str()
    )
    # the scaled output is what quicken made
    assert out_expt == tmp_path / "scaled.expt"
    assert out_refl == tmp_path / "scaled.refl"
    assert (tmp_path / "quicken.scale.log").is_file()


def test_quicken_scale_with_reference(tmp_path, monkeypatch):
    """Scaling against a reference passes the reference and its model, and a
    user scaling phil file between the defaults and xia2's settings."""
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        out_expt = next(
            a.split("=", 1)[1] for a in cmd if a.startswith("output.experiments=")
        )
        out_refl = next(
            a.split("=", 1)[1] for a in cmd if a.startswith("output.reflections=")
        )
        (tmp_path / out_expt).write_bytes(b"quicken output")
        (tmp_path / out_refl).write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    user_phil = tmp_path / "user.phil"
    user_phil.write_text("scaling_options.outlier_zmax=6\n")
    params = _quicken_params(reference=tmp_path / "model.mtz", scaling_phil=user_phil)
    drp.quicken_scale(
        tmp_path,
        [FilePair(tmp_path / "input.batch.0.expt", tmp_path / "input.batch.0.refl")],
        params,
        "batch.expt",
        "batch.refl",
        reference=True,
        stem="input.batch",
    )
    cmd = calls[0]
    assert cmd[4:7] == [
        "input.batch.defaults.phil",
        str(user_phil),
        "input.batch.xia2.phil",
    ]
    settings = _settings(tmp_path / "input.batch.xia2.phil")
    assert f"scaling_options.reference={params.reference}" in settings
    assert "scaling_options.reference_model.k_sol=0.35" in settings
    assert "scaling_options.reference_model.b_sol=46.0" in settings
    # dials.scale's default block count when scaling against a reference
    assert not any(
        s.startswith("scaling_options.nproc")
        for s in _settings(tmp_path / "input.batch.defaults.phil")
    )


def test_quicken_scale_missing_output(tmp_path, monkeypatch):
    """If quicken does not write the expected output, an error is raised."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        dip.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    inputs = [FilePair(tmp_path / "a.expt", tmp_path / "a.refl")]
    with pytest.raises(RuntimeError, match="did not produce expected output"):
        drp.quicken_scale(
            tmp_path, inputs, _quicken_params(), "scaled.expt", "scaled.refl"
        )


def test_quicken_scale_failure_is_reported(tmp_path, monkeypatch):
    """A non-zero exit from the external program is reported."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        dip.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, "", "ERROR bad input"),
    )
    inputs = [FilePair(tmp_path / "a.expt", tmp_path / "a.refl")]
    with pytest.raises(RuntimeError, match="bad input"):
        drp.quicken_scale(
            tmp_path, inputs, _quicken_params(), "scaled.expt", "scaled.refl"
        )


def _fake_quicken_merge(calls, tmp_path, table_1_stats):
    """A stand-in for quicken merge: records the command, and writes the MTZ, a
    JSON in dials.merge's layout and quicken's crystal count to its output."""

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        mtz = next(a.split("=", 1)[1] for a in cmd if a.startswith("output.mtz="))
        js = next(a.split("=", 1)[1] for a in cmd if a.startswith("output.json="))
        (tmp_path / mtz).write_bytes(b"quicken output")
        (tmp_path / js).write_text(
            json.dumps({"1.0": {"table_1_stats": table_1_stats}})
        )
        return subprocess.CompletedProcess(cmd, 0, "", "INFO 3 crystals in 2 files")

    return fake_run


def test_quicken_merge_arguments(tmp_path, monkeypatch):
    """Merging calls out to quicken merge with the scaled files and the settings
    merge() gives dials.merge, and reads the table 1 statistics back."""
    calls = []
    monkeypatch.setattr(
        dip.subprocess, "run", _fake_quicken_merge(calls, tmp_path, "table 1")
    )
    files = [
        FilePair(tmp_path / "a.expt", tmp_path / "a.refl"),
        FilePair(tmp_path / "b.expt", tmp_path / "b.refl"),
    ]
    params = _quicken_params(merge_backend="quicken", partiality_threshold=0.3)
    cell = uctbx.unit_cell((51.25, 52.5, 53.125, 90, 90, 90))
    result = drp.quicken_merge(tmp_path, files, params, 1.8, cell, "group_1")
    assert calls[0] == [
        "quicken",
        "merge",
        str(tmp_path / "a.expt"),
        str(tmp_path / "a.refl"),
        str(tmp_path / "b.expt"),
        str(tmp_path / "b.refl"),
        "partiality_threshold=0.3",
        "assess_space_group=False",
        "combine_partials=False",
        "output.additional_stats=True",
        "output.mtz=group_1.mtz",
        "output.json=dials.merge.group_1.json",
        "--nproc",
        "4",
        "d_min=1.8",
        "best_unit_cell=51.25,52.5,53.125,90.0,90.0,90.0",
    ]
    assert result.merge_file == tmp_path / "group_1.mtz"
    assert result.logfile == tmp_path / "quicken.merge.group_1.log"
    assert result.jsonfile == tmp_path / "dials.merge.group_1.json"
    assert result.table_1_stats == "table 1"
    assert result.summary == "Merged 3 crystals in group_1\ntable 1"


def test_quicken_merge_all_data(tmp_path, monkeypatch):
    """Merging all data together names the outputs as dials.merge's are."""
    calls = []
    monkeypatch.setattr(dip.subprocess, "run", _fake_quicken_merge(calls, tmp_path, ""))
    files = [FilePair(tmp_path / "a.expt", tmp_path / "a.refl")]
    result = drp.quicken_merge(tmp_path, files, _quicken_params(), name="merged")
    assert "output.mtz=merged.mtz" in calls[0]
    assert "output.json=dials.merge.json" in calls[0]
    assert not any(a.startswith(("d_min=", "best_unit_cell=")) for a in calls[0])
    assert result.summary == ""


def _cosym_params(**overrides):
    """A ReductionParams configured for the quicken cosym backend."""
    kwargs = {
        "nproc": 4,
        "cosym_backend": "quicken",
        "quicken": "quicken",
    }
    kwargs.update(overrides)
    # as in the reduction pipeline, a space_group_info, not a space_group
    return ReductionParams(sgtbx.space_group_info("I 2 3"), **kwargs)


def test_quicken_cosym_arguments(tmp_path, monkeypatch):
    """The cosym stage calls out to the external program instead of running
    dials.cosym in-process, passing the combined input and the relevant
    options, and reads back the reindexed output it produces."""
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        # quicken writes the reindexed output we asked it to.
        for key in ("output.experiments=", "output.reflections="):
            suffix = next(a for a in cmd if a.startswith(key)).split("=", 1)[1]
            (tmp_path / suffix).write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    elist, table = _minimal_expts_and_table()
    params = _cosym_params(d_min=1.8)
    out_expt, out_refl = drp.quicken_cosym(
        tmp_path, elist, table, params, "processed_0.expt", "processed_0.refl"
    )
    cmd = calls[0]
    assert cmd[:4] == ["quicken", "cosym", "input.expt", "input.refl"]
    assert "output.experiments=processed_0.expt" in cmd
    assert "output.reflections=processed_0.refl" in cmd
    assert "nproc=4" in cmd
    assert "d_min=1.8" in cmd
    assert "space_group=I 2 3" in cmd
    assert "partiality_threshold=0.25" in cmd
    assert "lattice_symmetry_max_delta=0.5" in cmd
    # the combined input was written and the output is what quicken made
    assert (tmp_path / "input.expt").is_file()
    assert (tmp_path / "input.refl").is_file()
    assert out_expt == tmp_path / "processed_0.expt"
    assert out_refl == tmp_path / "processed_0.refl"
    assert (tmp_path / "quicken.cosym.log").is_file()


def test_quicken_cosym_with_reference_and_phil(tmp_path, monkeypatch):
    """Reindexing against a reference passes the reference and its model, and
    the user-supplied cosym phil is passed to quicken as a file argument."""
    monkeypatch.chdir(tmp_path)
    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        for key in ("output.experiments=", "output.reflections="):
            suffix = next(a for a in cmd if a.startswith(key)).split("=", 1)[1]
            (tmp_path / suffix).write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    elist, table = _minimal_expts_and_table()
    cosym_phil = tmp_path / "cosym.phil"
    cosym_phil.write_text("cc_weights=None\n")
    params = _cosym_params(reference=tmp_path / "model.mtz", cosym_phil=cosym_phil)
    drp.quicken_cosym(
        tmp_path,
        elist,
        table,
        params,
        "reindexed.expt",
        "reindexed.refl",
        space_group="P 2 3",
        reference=params.reference,
    )
    cmd = calls[0]
    assert "space_group=P 2 3" in cmd
    assert f"reference={params.reference}" in cmd
    assert "reference_model.k_sol=0.35" in cmd
    assert "reference_model.b_sol=46.0" in cmd
    assert cmd[-1] == str(cosym_phil)


def test_quicken_cosym_missing_output(tmp_path, monkeypatch):
    """If quicken does not write the expected output, an error is raised."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        dip.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 0, "", ""),
    )
    elist, table = _minimal_expts_and_table()
    with pytest.raises(RuntimeError, match="did not produce expected output"):
        drp.quicken_cosym(
            tmp_path,
            elist,
            table,
            _cosym_params(),
            "processed_0.expt",
            "processed_0.refl",
        )


def test_quicken_cosym_failure_is_reported(tmp_path, monkeypatch):
    """A non-zero exit from the external program is reported."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(
        dip.subprocess,
        "run",
        lambda cmd, **_kw: subprocess.CompletedProcess(cmd, 1, "", "ERROR bad input"),
    )
    elist, table = _minimal_expts_and_table()
    with pytest.raises(RuntimeError, match="bad input"):
        drp.quicken_cosym(
            tmp_path,
            elist,
            table,
            _cosym_params(),
            "processed_0.expt",
            "processed_0.refl",
        )


def _write_batch(tmp_path, index) -> drp.ProcessingBatch:
    """A ProcessingBatch with a single filepair of minimal expt/refl files,
    with the experiment identifier matching the batch (as in the pipeline,
    where each batch has unique experiment identifiers)."""
    elist, table = _minimal_expts_and_table()
    elist[0].identifier = str(index)
    table["id"] = flex.int([index, index, index])
    in_expt = tmp_path / f"in{index}.expt"
    in_refl = tmp_path / f"in{index}.refl"
    elist.as_file(in_expt)
    table.as_file(in_refl)
    batch = drp.ProcessingBatch()
    batch.add_filepair(FilePair(in_expt, in_refl))
    return batch


def _fake_quicken_run(workdir, subcommand):
    """A fake subprocess.run standing in for the quicken program: it writes
    the output files the command asks for (a valid, empty expt and a refl)."""
    from dxtbx.model import ExperimentList

    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        if len(cmd) < 2 or cmd[1] != subcommand:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        for key in ("output.experiments=", "output.reflections="):
            suffix = next(a for a in cmd if a.startswith(key)).split("=", 1)[1]
            out = workdir / suffix
            if key == "output.experiments=":
                ExperimentList().as_file(str(out))
            else:
                out.write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    return fake_run, calls


def test_individual_cosym_uses_quicken(tmp_path, monkeypatch):
    """With the quicken cosym backend, individual_cosym delegates the
    per-batch symmetry analysis to the external program, using unique input
    names per batch as the batches are processed in parallel."""
    workdir = tmp_path / "reindex"
    workdir.mkdir()
    batch = _write_batch(tmp_path, 0)
    fake_run, calls = _fake_quicken_run(workdir, "cosym")
    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    result = drp.individual_cosym(workdir, batch, 0, _cosym_params())
    assert result.exptfile == workdir / "processed_0.expt"
    assert result.reflfile == workdir / "processed_0.refl"
    assert (workdir / "quicken.cosym.0.log").is_file()
    assert result.htmlfile is None and result.jsonfile is None
    cmd = next(c for c in calls if len(c) > 1 and c[1] == "cosym")
    assert cmd[:4] == ["quicken", "cosym", "input.0.expt", "input.0.refl"]
    assert "output.experiments=processed_0.expt" in cmd
    assert "output.reflections=processed_0.refl" in cmd


def test_cosym_reindex_uses_quicken(tmp_path, monkeypatch):
    """The joint reindexing of the scaled batches also delegates to the
    external program, with all batches in a single call."""
    workdir = tmp_path / "reindex"
    workdir.mkdir()
    batches = [_write_batch(tmp_path, i) for i in range(2)]
    fake_run, calls = _fake_quicken_run(workdir, "cosym")
    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    result = drp.cosym_reindex(workdir, batches, reduction_params=_cosym_params())
    assert len(result) == 1
    assert result[0].filepairs[0].expt == workdir / "reindexed.expt"
    assert result[0].filepairs[0].refl == workdir / "reindexed.refl"
    assert (workdir / "quicken.cosym_reindex.log").is_file()
    cmd = next(c for c in calls if len(c) > 1 and c[1] == "cosym")
    assert cmd[:4] == ["quicken", "cosym", "input.expt", "input.refl"]
    assert "output.experiments=reindexed.expt" in cmd
    assert "output.reflections=reindexed.refl" in cmd


def test_scale_on_batches_uses_quicken(tmp_path, monkeypatch):
    """With scaling.backend=quicken, the full scaling call delegates to the
    external program rather than scaling in-process."""
    workdir = tmp_path / "scale"
    workdir.mkdir()
    elist, table = _minimal_expts_and_table()
    in_expt = tmp_path / "in.expt"
    in_refl = tmp_path / "in.refl"
    elist.as_file(in_expt)
    table.as_file(in_refl)
    batch = drp.ProcessingBatch()
    batch.add_filepair(FilePair(in_expt, in_refl))

    calls = []

    def fake_run(cmd, **_kwargs):
        calls.append(cmd)
        if len(cmd) < 2 or cmd[1] != "scale":
            return subprocess.CompletedProcess(cmd, 0, "", "")
        for key in ("output.experiments=", "output.reflections="):
            suffix = next(a for a in cmd if a.startswith(key)).split("=", 1)[1]
            (workdir / suffix).write_bytes(b"quicken output")
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(dip.subprocess, "run", fake_run)
    result = drp.scale_on_batches(workdir, [batch], _quicken_params())
    assert result.exptfile == workdir / "scaled.expt"
    assert result.reflfile == workdir / "scaled.refl"
    assert (workdir / "scaled.expt").is_file()
    assert (workdir / "scaled.refl").is_file()
    assert (workdir / "quicken.scale.log").is_file()
    # other subprocess calls (e.g. dials_version) may have happened; find quicken
    cmd = next(c for c in calls if len(c) > 1 and c[1] == "scale")
    # a pair used whole is passed to quicken as it is, not rewritten
    assert cmd[:4] == ["quicken", "scale", str(in_expt), str(in_refl)]
    assert not (workdir / "input.0.refl").exists()


def _two_crystal_pair(tmp_path, name):
    """A file pair holding two crystals ("a", "b"), each with an integrated-sum
    row of partiality 0.9, one of partiality 0.1 and one not integrated."""
    elist, _ = _minimal_expts_and_table()
    second = Experiment(
        identifier="b",
        beam=elist[0].beam,
        scan=elist[0].scan,
        crystal=elist[0].crystal,
    )
    elist[0].identifier = "a"
    elist.append(second)
    table = flex.reflection_table()
    table["id"] = flex.int([0, 0, 0, 1, 1, 1])
    table["miller_index"] = flex.miller_index([(1, 0, 0), (0, 1, 0), (0, 0, 1)] * 2)
    table["partiality"] = flex.double([0.9, 0.1, 0.9] * 2)
    table["flags"] = flex.size_t(6, 0)
    integrated = flex.bool([True, True, False] * 2)
    table.set_flags(integrated, table.flags.integrated_sum)
    table.experiment_identifiers()[0] = "a"
    table.experiment_identifiers()[1] = "b"
    fp = FilePair(tmp_path / f"{name}.expt", tmp_path / f"{name}.refl")
    elist.as_file(fp.expt)
    table.as_file(fp.refl)
    return fp


@pytest.mark.parametrize("parallel", [False, True])
def test_quicken_scale_inputs(tmp_path, monkeypatch, parallel):
    """quicken's inputs are the source pairs in order: a pair used whole as it
    is, a selected pair written with its good crystals and only integrated-sum
    rows above the partiality threshold, and a pair left empty dropped."""
    monkeypatch.chdir(tmp_path)
    whole = _two_crystal_pair(tmp_path, "whole")
    selected = _two_crystal_pair(tmp_path, "selected")
    emptied = _two_crystal_pair(tmp_path, "emptied")
    params = _quicken_params(remove_filtered_reflections=True)
    inputs = drp.quicken_scale_inputs(
        [(whole, None), (selected, {"b"}), (emptied, set())],
        params,
        "input",
        parallel=parallel,
    )
    assert inputs[0] is whole
    assert [(fp.expt, fp.refl) for fp in inputs[1:]] == [
        ((tmp_path / "input.1.expt").resolve(), (tmp_path / "input.1.refl").resolve())
    ]
    assert not (tmp_path / "input.2.expt").exists()
    elist = ExperimentList.from_file(inputs[1].expt, check_format=False)
    assert list(elist.identifiers()) == ["b"]
    table = flex.reflection_table.from_file(inputs[1].refl)
    assert list(table["id"]) == [0]
    assert list(table["miller_index"]) == [(1, 0, 0)]
    assert dict(table.experiment_identifiers()) == {0: "b"}
