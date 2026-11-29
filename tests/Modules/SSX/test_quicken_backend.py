from __future__ import annotations

import json
import subprocess

import iotbx.phil
import pytest
from dials.array_family import flex
from dxtbx.model import Crystal, ExperimentList

from xia2.Modules.SSX import data_integration_programs as dip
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
