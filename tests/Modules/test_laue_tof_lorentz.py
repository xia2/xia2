from __future__ import annotations

import pathlib

import iotbx.phil
import pytest

from xia2.Modules.Laue_TOF import laue_tof_scale
from xia2.Modules.Laue_TOF.laue_tof import (
    FileInput,
    IntegrationParams,
    LawlessParams,
    full_phil_str,
)

phil_scope = iotbx.phil.parse(full_phil_str)


def _params(*args: str):
    return phil_scope.fetch(sources=[iotbx.phil.parse(arg) for arg in args]).extract()


@pytest.mark.parametrize(
    "args, integration",
    [
        ((), True),
        (("scaling.lorentz=True",), False),
        (("integration.lorentz=False",), False),
        (("integration.lorentz=False", "scaling.lorentz=True"), False),
    ],
)
def test_lorentz_is_applied_in_one_place(args, integration):
    params = _params(*args)
    assert IntegrationParams.from_phil(params, FileInput()).lorentz is integration


def test_lorentz_twice_is_an_error():
    params = _params("integration.lorentz=True", "scaling.lorentz=True")
    with pytest.raises(ValueError, match="twice"):
        IntegrationParams.from_phil(params, FileInput())


@pytest.fixture
def mtz_ranges(monkeypatch):
    monkeypatch.setattr(laue_tof_scale, "_batch_range", lambda _: (1, 11))
    monkeypatch.setattr(laue_tof_scale, "_wavelength_range", lambda _: (2.0, 4.0))


def test_scaling_lorentz_is_a_bare_keyword(mtz_ranges):
    keywords = laue_tof_scale.lawless_keywords(
        pathlib.Path("unmerged.mtz"), LawlessParams(lorentz=True), False
    )
    assert "LORENTZ" in keywords


def test_no_keyword_when_integration_applied_it(mtz_ranges):
    keywords = laue_tof_scale.lawless_keywords(
        pathlib.Path("unmerged.mtz"), LawlessParams(), True
    )
    assert not [line for line in keywords if line.startswith("LORENTZ")]


def test_scaling_lorentz_on_corrected_data_is_an_error(mtz_ranges):
    with pytest.raises(ValueError, match="twice"):
        laue_tof_scale.lawless_keywords(
            pathlib.Path("unmerged.mtz"), LawlessParams(lorentz=True), True
        )
