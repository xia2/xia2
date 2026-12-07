from __future__ import annotations

import os
import re

from cctbx import sgtbx

from xia2.Modules.SSX.data_reduction_base import BaseDataReduction
from xia2.Modules.SSX.data_reduction_definitions import FilePair, ReductionParams
from xia2.Modules.SSX.util import log_to_file

RFC3339_PREFIX = r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2} "


def _log_lines(tmp_path, logfile_name="dials.test.log"):
    logfile = tmp_path / logfile_name
    with log_to_file(str(logfile)) as dials_logger:
        dials_logger.info("A test message\non a second line")
        dials_logger.warning("A test warning")
    return [l for l in logfile.read_text().splitlines() if l.strip()]


def test_log_to_file_rfc3339_timestamp(tmp_path, monkeypatch):
    """With DIALS_LOG_TIMESTAMP set, every line in the log file is prefixed
    with the RFC3339 timestamp of when it was logged."""
    monkeypatch.setenv("DIALS_LOG_TIMESTAMP", "1")
    lines = _log_lines(tmp_path)
    assert lines
    assert all(re.match(RFC3339_PREFIX, line) for line in lines)
    assert any(
        re.search(RFC3339_PREFIX + "WARN: A test warning$", line) for line in lines
    )


def test_log_to_file_no_rfc3339_timestamp_by_default(tmp_path, monkeypatch):
    """Without the environment variable, log lines are not timestamped."""
    monkeypatch.delenv("DIALS_LOG_TIMESTAMP", raising=False)
    lines = _log_lines(tmp_path)
    assert lines
    assert not any(re.match(RFC3339_PREFIX, line) for line in lines)
    assert any("A test warning" in line and "WARN:" in line for line in lines)


def _reduction_params(**kwargs):
    return ReductionParams(space_group=sgtbx.space_group_info(1).group(), **kwargs)


def test_reducer_sets_timestamp_env_var(tmp_path, monkeypatch):
    """log_timestamp=True sets DIALS_LOG_TIMESTAMP for the log formatter."""
    monkeypatch.delenv("DIALS_LOG_TIMESTAMP", raising=False)
    data = [FilePair(tmp_path / "integrated.expt", tmp_path / "integrated.refl")]
    BaseDataReduction(tmp_path, data, _reduction_params(log_timestamp=True))
    assert os.environ["DIALS_LOG_TIMESTAMP"] == "1"


def test_reducer_no_timestamp_env_var_by_default(tmp_path, monkeypatch):
    """The environment variable is not set unless log_timestamp=True."""
    monkeypatch.delenv("DIALS_LOG_TIMESTAMP", raising=False)
    data = [FilePair(tmp_path / "integrated.expt", tmp_path / "integrated.refl")]
    BaseDataReduction(tmp_path, data, _reduction_params())
    assert "DIALS_LOG_TIMESTAMP" not in os.environ
