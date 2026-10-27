from __future__ import annotations

import pytest

from xia2.Modules.Laue_TOF import laue_tof
from xia2.Modules.Laue_TOF.laue_tof import expand_images


@pytest.fixture
def run_directory(tmp_path, monkeypatch):
    """Exposures run_9 to run_11 beside a log dxtbx would not claim."""
    for name in ("run_9.nxs", "run_10.nxs", "run_11.nxs", "coarsen_10.log"):
        (tmp_path / name).touch()
    monkeypatch.setattr(
        laue_tof, "_format_class", lambda path: None if path.suffix == ".log" else 1
    )
    return tmp_path


def _names(files):
    return [f.rsplit("/", 1)[-1] for f in files]


def test_image_wildcard_is_expanded_in_numeric_order(run_directory):
    files = expand_images([str(run_directory / "run_*.nxs")], [], [])
    assert _names(files) == ["run_9.nxs", "run_10.nxs", "run_11.nxs"]


def test_template_hashes_match_digits(run_directory):
    files = expand_images([], [str(run_directory / "run_##.nxs")], [])
    assert _names(files) == ["run_10.nxs", "run_11.nxs"]


def test_directory_gives_files_dxtbx_claims(run_directory):
    files = expand_images([], [], [str(run_directory)])
    assert _names(files) == ["run_9.nxs", "run_10.nxs", "run_11.nxs"]


def test_plain_images_keep_their_order_and_duplicates_go(run_directory):
    b, a = str(run_directory / "run_10.nxs"), str(run_directory / "run_9.nxs")
    files = expand_images([b, a, b], [], [])
    assert _names(files) == ["run_10.nxs", "run_9.nxs"]


def test_unmatched_wildcard_is_an_error(run_directory):
    with pytest.raises(ValueError, match="No file matches"):
        expand_images([str(run_directory / "*.h5")], [], [])


def test_directory_with_nothing_readable_is_an_error(tmp_path):
    (tmp_path / "notes.txt").touch()
    with pytest.raises(ValueError, match="dxtbx can read"):
        expand_images([], [], [str(tmp_path)])
