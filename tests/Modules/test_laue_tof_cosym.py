from __future__ import annotations

import logging

import numpy
import pytest
from cctbx import sgtbx, uctbx
from dxtbx.model import Crystal, Experiment, ExperimentList

from xia2.Modules.Laue_TOF.data_integration import (
    _has_indexing_ambiguity,
    _hkl_operator,
    _index_changes,
    _reference_matches,
)

C2221 = sgtbx.space_group_info("C 2 2 21").group()
RUBISCO = uctbx.unit_cell((157.6, 157.7, 201.7, 90, 90, 90))


def _pdb(path, cell, symbol):
    a, b, c, al, be, ga = cell
    path.write_text(
        f"CRYST1{a:9.3f}{b:9.3f}{c:9.3f}{al:7.2f}{be:7.2f}{ga:7.2f} {symbol:<11s}\n"
        "END\n"
    )
    return path


def test_hkl_operator():
    assert _hkl_operator(numpy.identity(3, dtype=int)) == "h,k,l"
    assert _hkl_operator([[0, 1, 0], [1, 0, 0], [0, 0, -1]]) == "k,h,-l"
    assert _hkl_operator([[1, 1, 0], [-1, 1, 0], [0, 0, 2]]) == "h+k,-h+k,2l"


def test_ambiguity_needs_more_lattice_than_space_group_symmetry():
    assert _has_indexing_ambiguity(C2221, RUBISCO)
    distinct = uctbx.unit_cell((120.0, 157.7, 201.7, 90, 90, 90))
    assert not _has_indexing_ambiguity(C2221, distinct)


def test_reference_in_the_same_setting_matches(tmp_path):
    reference = _pdb(
        tmp_path / "ref.pdb", (157.2, 157.2, 201.3, 90, 90, 90), "C 2 2 21"
    )
    assert _reference_matches(reference, C2221, RUBISCO)


@pytest.mark.parametrize(
    "cell, symbol",
    [
        ((157.2, 157.2, 201.3, 90, 90, 90), "P 21 21 21"),
        ((201.3, 157.2, 157.2, 90, 90, 90), "A 21 2 2"),
        ((140.0, 157.2, 201.3, 90, 90, 90), "C 2 2 21"),
    ],
)
def test_reference_in_another_setting_is_refused(tmp_path, caplog, cell, symbol):
    reference = _pdb(tmp_path / "ref.pdb", cell, symbol)
    with caplog.at_level(logging.WARNING):
        assert not _reference_matches(reference, C2221, RUBISCO)
    assert "not passed to dials.cosym" in caplog.text


def test_unreadable_reference_is_refused(tmp_path, caplog):
    reference = tmp_path / "ref.txt"
    reference.write_text("nothing crystallographic\n")
    with caplog.at_level(logging.WARNING):
        assert not _reference_matches(reference, C2221, RUBISCO)
    assert "not passed to dials.cosym" in caplog.text


def _experiments(a_matrices):
    experiments = ExperimentList()
    for i, a in enumerate(a_matrices):
        crystal = Crystal((1, 0, 0), (0, 1, 0), (0, 0, 1), space_group=C2221)
        crystal.set_A(tuple(numpy.ravel(a)))
        experiments.append(Experiment(crystal=crystal, identifier=str(i)))
    return experiments


def test_index_changes_found_from_the_crystal_models():
    a = numpy.diag([1 / 157.6, 1 / 157.7, 1 / 201.7])
    swap = numpy.array([[0, 1, 0], [1, 0, 0], [0, 0, -1]])
    before = _experiments([a, a])
    # cosym reindexes the second: A_after = A_before M^-1, with h_after = M h_before
    after = _experiments([a, a @ numpy.linalg.inv(swap)])
    assert _index_changes(before, after) == {"1": "k,h,-l"}
