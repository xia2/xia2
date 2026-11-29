"""
Consistent reindexing of batches of serial data with cosym.

Each batch is merged to one dataset, cosym determines a reindexing operator per batch,
and the operators are applied to the batch files.

The reflection tables are streamed: a batch's table is loaded only while that batch
is merged for cosym (pass 1) and while it is reindexed and written (pass 2), each in
a worker process. Peak memory is set by the batch size and the number of processes,
not by the size of the whole dataset. The experiment models, one small merged array
per batch, and (with a reference) the normalised intensities are held for the run.
"""

from __future__ import annotations

import concurrent.futures
import copy
import logging
import os
import random
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from cctbx import crystal, sgtbx, uctbx
from dials.algorithms.scaling.scaling_library import (
    determine_best_unit_cell,
    scaled_data_as_miller_array,
)
from dials.algorithms.symmetry import (
    apply_change_of_basis_ops,
    change_of_basis_ops_to_minimum_cell,
    eliminate_sys_absent,
    symmetry_base,
)
from dials.algorithms.symmetry.cosym import CosymAnalysis
from dials.algorithms.symmetry.reindex_to_reference import (
    determine_reindex_operator_against_reference,
)
from dials.array_family import flex
from dials.util.filter_reflections import filtered_arrays_from_experiments_reflections
from dials.util.observer import Subject
from dials.util.reference import intensities_from_reference_file
from dxtbx.model import Experiment, ExperimentList
from dxtbx.serialize import load

from xia2.Modules.SSX.data_reduction_definitions import FilePair

logger = logging.getLogger("dials")
xia2_logger = logging.getLogger(__name__)


@dataclass
class _TableJob:
    """What a worker needs to process one batch's reflection table.

    first_expt is an unmodified copy of the batch's first experiment, from which
    the worker builds the batch's symmetry experiment (_symmetry_copy).
    """

    refl: Path
    first_expt: Experiment
    wavelength: float
    best_unit_cell: tuple[float, ...]
    cb_op_to_minimum: sgtbx.change_of_basis_op
    index_op: sgtbx.change_of_basis_op | None = None  # from cosym
    reference_op: sgtbx.change_of_basis_op | None = None
    output_refl: Path | None = None


def _symmetry_copy(
    first_expt: Experiment, wavelength: float, best_unit_cell: tuple[float, ...]
) -> ExperimentList:
    """One experiment that stands for the whole batch: mean wavelength, best cell.

    The copy is made before the cell is set: copying a crystal model can change
    its cell in the last bits, and cosym's choice between equivalent settings can
    depend on those.
    """
    expt = copy.deepcopy(first_expt)
    expt.beam.set_wavelength(wavelength)
    expt.crystal.set_unit_cell(uctbx.unit_cell(best_unit_cell))
    return ExperimentList([expt])


def _load_in_minimum_cell(job: _TableJob):
    """Load a batch's table, remove systematic absences, change to the minimum cell.

    Returns the symmetry experiment (in the minimum cell, P1) and the table.
    """
    table = flex.reflection_table.from_file(job.refl)
    elist = _symmetry_copy(job.first_expt, job.wavelength, job.best_unit_cell)
    tables = eliminate_sys_absent(elist, [table])
    elist, tables = apply_change_of_basis_ops(elist, tables, [job.cb_op_to_minimum])
    return elist, tables[0]


def _load_reindexed(job: _TableJob):
    _, table = _load_in_minimum_cell(job)
    if job.index_op is not None:
        table["miller_index"] = job.index_op.apply(table["miller_index"])
    return table


def _merged_for_cosym(job: _TableJob, partiality_threshold: float) -> list:
    """Pass 1: a batch's merged, non-anomalous array(s) in the minimum cell."""
    elist, table = _load_in_minimum_cell(job)
    arrays = filtered_arrays_from_experiments_reflections(
        elist,
        [table],
        outlier_rejection_after_filter=False,
        partiality_threshold=partiality_threshold,
    )
    return [ma.as_non_anomalous_array().merge_equivalents().array() for ma in arrays]


def _normalised_intensities(
    job: _TableJob,
    symmetry: ExperimentList,
    best_unit_cell: uctbx.unit_cell,
    wavelength: float,
):
    """With a reference: a batch's normalised intensities, in the cosym setting.

    symmetry holds one experiment of the reindexed batch, for its space group.
    """
    table = _load_reindexed(job)
    intensities = scaled_data_as_miller_array(
        [table], symmetry, best_unit_cell=best_unit_cell, wavelength=wavelength
    )
    return symmetry_base.ml_iso_normalisation(intensities)


def _write_reindexed(job: _TableJob) -> None:
    """Pass 2: apply every operator to a batch's table and write it."""
    table = _load_reindexed(job)
    if job.reference_op is not None:
        table["miller_index"] = job.reference_op.apply(table["miller_index"])
    table.as_file(job.output_refl)


def _apply_reindex_to_experiments(
    expts: ExperimentList,
    reindex_op: sgtbx.change_of_basis_op,
    subgroup_cb_op: sgtbx.change_of_basis_op | None,
    acentric_space_group: sgtbx.space_group | None,
) -> sgtbx.change_of_basis_op:
    """Reindex a batch's crystals; return the operator to apply to its indices.

    Note: the crystals receive reindex_op and then (subgroup_cb_op *) reindex_op
    again, whereas the indices receive (subgroup_cb_op *) reindex_op once. This
    keeps the behaviour of the previous implementation exactly.
    """
    cb_op = reindex_op
    for expt in expts:
        expt.crystal = expt.crystal.change_basis(cb_op)
    if subgroup_cb_op is not None:
        cb_op = subgroup_cb_op * cb_op
        for expt in expts:
            expt.crystal = expt.crystal.change_basis(cb_op)
            expt.crystal.set_space_group(acentric_space_group)
    else:
        for expt in expts:
            expt.crystal = expt.crystal.change_basis(cb_op)
    for expt in expts:
        expt.crystal.set_unit_cell(
            expt.crystal.get_space_group().average_unit_cell(
                expt.crystal.get_unit_cell()
            )
        )
    return cb_op


class BatchCosym(Subject):
    """Reindex batches of data consistently with each other (or a reference),
    merging each batch to one dataset for cosym.

    Args:
        filepairs: one (expt, refl) FilePair per batch.
        params: a dials.cosym params extract.
        nproc: the number of processes reading and writing reflection tables.
            Peak memory is roughly that many batches' tables, plus the
            experiment models of all batches.

    run() writes processed_N.{expt,refl} in the current directory.
    """

    def __init__(self, filepairs: list[FilePair], params, nproc: int = 1):
        super().__init__(events=["run_cosym", "performed_unit_cell_clustering"])
        self.params = params
        self.filepairs = list(filepairs)
        self.nproc = max(1, min(nproc, len(self.filepairs)))
        self._reflections = None
        self._output_expt_files: list[str] = []
        self._output_refl_files: list[str] = []

        if params.seed is not None:
            flex.set_random_seed(params.seed)
            np.random.seed(params.seed)
            random.seed(params.seed)

        self.input_experiments = [
            load.experiment_list(fp.expt, check_format=False) for fp in self.filepairs
        ]
        all_expts = ExperimentList([])
        for expts in self.input_experiments:
            all_expts.extend(expts)
        best_unit_cell = tuple(determine_best_unit_cell(all_expts).parameters())
        self._experiments = all_expts

        self._jobs: list[_TableJob] = []
        for fp, expts in zip(self.filepairs, self.input_experiments):
            first_expt = copy.deepcopy(expts[0])
            wavelength = float(np.mean([e.beam.get_wavelength() for e in expts]))
            elist = _symmetry_copy(first_expt, wavelength, best_unit_cell)
            cb_op = change_of_basis_ops_to_minimum_cell(
                elist,
                params.lattice_symmetry_max_delta,
                params.relative_length_tolerance,
                params.absolute_angle_tolerance,
            )[0]
            self._jobs.append(
                _TableJob(fp.refl, first_expt, wavelength, best_unit_cell, cb_op)
            )
            for expt in expts:
                expt.crystal = expt.crystal.change_basis(cb_op)
                expt.crystal.set_space_group(sgtbx.space_group())

        merged = self._map(
            _merged_for_cosym,
            self._jobs,
            [params.partiality_threshold] * len(self._jobs),
        )
        datasets = [array for arrays in merged for array in arrays]
        self.cosym_analysis = CosymAnalysis(datasets, params)

    def _map(self, fn, *iterables) -> list:
        """Run fn over the batches, in order, in a process pool if nproc > 1."""
        if self.nproc == 1:
            return list(map(fn, *iterables))
        with concurrent.futures.ProcessPoolExecutor(max_workers=self.nproc) as pool:
            return list(pool.map(fn, *iterables))

    @Subject.notify_event(event="run_cosym")
    def run(self):
        self.cosym_analysis.run()
        reindexing_ops = self.cosym_analysis.reindexing_ops
        datasets_ = list(set(self.cosym_analysis.dataset_ids))

        # Log reindexing operators
        logger.info("Reindexing operators:")
        for cb_op in set(reindexing_ops):
            datasets = [d for d, o in zip(datasets_, reindexing_ops) if o == cb_op]
            logger.info(f"{cb_op}: {datasets}")

        subgroup = self.cosym_analysis.best_subgroup
        subgroup_cb_op = None
        acentric_sg = None
        if subgroup:
            subgroup_cb_op = subgroup["cb_op_inp_best"]
            acentric_sg = (
                subgroup["best_subsym"].space_group().build_derived_acentric_group()
            )

        unique_ids = set(self.cosym_analysis.dataset_ids)
        for cb_op, dataset_id in zip(reindexing_ops, unique_ids):
            cb_op = sgtbx.change_of_basis_op(cb_op)
            logger.debug(
                "Applying reindexing op %s to dataset %i", cb_op.as_xyz(), dataset_id
            )
            self._jobs[dataset_id].index_op = _apply_reindex_to_experiments(
                self.input_experiments[dataset_id], cb_op, subgroup_cb_op, acentric_sg
            )

        # reindex the final result against the reference, if provided.
        if self.params.reference:
            self._reindex_against_reference(self.params.reference)

        cwd = Path.cwd()
        for i, (job, expts) in enumerate(zip(self._jobs, self.input_experiments)):
            self._output_expt_files.append(f"processed_{i}.expt")
            self._output_refl_files.append(f"processed_{i}.refl")
            job.output_refl = cwd / self._output_refl_files[i]
            expts.as_file(cwd / self._output_expt_files[i])
        self._map(_write_reindexed, self._jobs)

    def _reindex_against_reference(self, reference) -> None:
        """Find the operator to the reference's setting, and apply it to the
        experiments and (when the tables are written) to the indices."""
        # Use every crystal in the post-cosym setting, including crystals from
        # large batches in proportion to their number.
        dataset_cell = determine_best_unit_cell(
            [expt for expts in self.input_experiments for expt in expts]
        )
        dataset_symmetry = crystal.symmetry(
            unit_cell=dataset_cell,
            space_group=self.input_experiments[0][0].crystal.get_space_group(),
            assert_is_compatible_unit_cell=False,
        )
        symmetry, best_cells, wavelengths = [], [], []
        for job, expts in zip(self._jobs, self.input_experiments):
            batch_cell = determine_best_unit_cell(expts)
            batch_symmetry = crystal.symmetry(
                unit_cell=batch_cell,
                space_group=expts[0].crystal.get_space_group(),
                assert_is_compatible_unit_cell=False,
            )
            if not dataset_symmetry.is_similar_symmetry(batch_symmetry):
                raise ValueError(
                    f"Cannot reindex against the reference: batch {job.refl.name} "
                    f"has cell {batch_cell!s} and space group "
                    f"{batch_symmetry.space_group_info()}, incompatible with the "
                    f"dataset median cell {dataset_cell!s} and space group "
                    f"{dataset_symmetry.space_group_info()} "
                    "(cell tolerances: 1% in lengths and 1 degree in angles)."
                )
            symmetry.append(ExperimentList([expts[0]]))
            best_cells.append(batch_cell)
            wavelengths.append(np.mean([e.beam.get_wavelength() for e in expts]))

        batch_lengths = [cell.parameters()[:3] for cell in best_cells]
        for axis, lengths in zip("abc", zip(*batch_lengths)):
            lengths_by_batch = list(zip(lengths, (job.refl.name for job in self._jobs)))
            shortest, shortest_batch = min(lengths_by_batch)
            longest, longest_batch = max(lengths_by_batch)
            if longest > shortest * 1.01:
                xia2_logger.warning(
                    "Batch median cell length %s spans %.4f Å (%s) to %.4f Å (%s), "
                    "a %.2f%% increase from the minimum (over 1%%).",
                    axis,
                    shortest,
                    shortest_batch,
                    longest,
                    longest_batch,
                    100 * (longest / shortest - 1),
                )

        test_miller_set = None
        for norm in self._map(
            _normalised_intensities, self._jobs, symmetry, best_cells, wavelengths
        ):
            # Normalise with the batch cell, then pool in the dataset symmetry.
            norm = norm.customized_copy(unit_cell=dataset_symmetry.unit_cell())
            if not test_miller_set:
                test_miller_set = norm
            else:
                test_miller_set = test_miller_set.concatenate(norm)

        reference_miller_set = intensities_from_reference_file(
            os.fspath(reference),
            wavelength=self.input_experiments[0][0].beam.get_wavelength(),
            k_sol=self.params.reference_model.k_sol,
            b_sol=self.params.reference_model.b_sol,
        )
        self.change_of_basis_op = determine_reindex_operator_against_reference(
            test_miller_set, reference_miller_set
        )
        if self.change_of_basis_op.as_abc() == "a,b,c":
            return
        space_group = self.params.space_group.group()
        for expts, job in zip(self.input_experiments, self._jobs):
            for expt in expts:
                expt.crystal = expt.crystal.change_basis(self.change_of_basis_op)
                expt.crystal.set_unit_cell(
                    expt.crystal.get_space_group().average_unit_cell(
                        expt.crystal.get_unit_cell()
                    )
                )
                expt.crystal.set_space_group(space_group)
            job.reference_op = self.change_of_basis_op
