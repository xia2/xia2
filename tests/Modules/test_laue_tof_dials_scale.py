from __future__ import annotations

import pathlib

import pytest

from xia2.Modules.Laue_TOF import laue_tof_dials_scale
from xia2.Modules.Laue_TOF.laue_tof import DialsScaleParams, LambdaNormParams


@pytest.fixture(autouse=True)
def bare_executables(monkeypatch):
    monkeypatch.setattr(laue_tof_dials_scale, "_executable", lambda name: name)


def test_lambda_norm_command_defaults():
    command = laue_tof_dials_scale.lambda_norm_command(
        "symmetrized.expt", "symmetrized.refl", LambdaNormParams(), "profile", False
    )
    assert command[:3] == ["dials.lambda_norm", "symmetrized.expt", "symmetrized.refl"]
    assert "intensity_choice=profile" in command
    assert not [arg for arg in command if arg.startswith(("wavelength", "gpr"))]


def test_lambda_norm_command_options():
    params = LambdaNormParams(
        wavelength_range=(2.1, 3.9),
        reference_wavelength=3.0,
        gpr_bins=30,
        phil=pathlib.Path("/a/norm.phil"),
    )
    command = laue_tof_dials_scale.lambda_norm_command(
        "in.expt", "in.refl", params, "sum", True
    )
    assert command[1] == "/a/norm.phil"
    for arg in (
        "wavelength_range=2.1,3.9",
        "reference_wavelength=3.0",
        "gpr.nbins=30",
        "anomalous=True",
    ):
        assert arg in command


def test_dials_scale_command():
    command = laue_tof_dials_scale.dials_scale_command(
        DialsScaleParams(resolution=2.5, panel_correction=True), "sum"
    )
    assert command[:3] == ["dials.scale", "lambda_norm.expt", "lambda_norm.refl"]
    for arg in (
        "intensity_choice=sum",
        "cut_data.d_min=2.5",
        "tof.panel_correction=True",
        "tof.decay_correction=False",
        "output.unmerged_mtz=scaled_unmerged.mtz",
    ):
        assert arg in command


def test_log_section(tmp_path: pathlib.Path):
    log = tmp_path / "dials.scale.log"
    log.write_text(
        "a\n--Summary of merging statistics--\nCC half 0.9\nTotal unique 7\nb\n"
    )
    assert laue_tof_dials_scale.log_section(
        log, "Summary of merging statistics", "Total unique"
    ) == ["--Summary of merging statistics--", "CC half 0.9", "Total unique 7"]
    assert laue_tof_dials_scale.log_section(log, "absent", "Total unique") == []
    assert laue_tof_dials_scale.log_section(tmp_path / "none.log", "a", "b") == []
