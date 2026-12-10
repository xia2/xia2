from __future__ import annotations

import concurrent.futures
import logging
import os
import re
import shutil
from pathlib import Path

import numpy as np
from cctbx import sgtbx, uctbx
from dials.array_family import flex
from dials.util.image_grouping import ParsedYAML
from dxtbx.serialize import load

from xia2.Driver.timing import record_step
from xia2.Handlers.Files import FileHandler
from xia2.Handlers.Streams import banner
from xia2.Modules.SSX.data_reduction_definitions import FilePair, ReductionParams
from xia2.Modules.SSX.data_reduction_programs import (
    CrystalsDict,
    MergeResult,
    ProcessingBatch,
    assess_for_indexing_ambiguities,
    cosym_reindex,
    filter_,
    merge,
    parallel_cosym,
    prepare_scaled_array,
    quicken_merge,
    scale_parallel_batches,
    scale_reindex_single,
    split_integrated_data,
)
from xia2.Modules.SSX.yml_handling import (
    apply_scaled_array_to_all_files,
    dose_series_repeat_to_groupings,
    yml_to_merged_filesdict,
)

xia2_logger = logging.getLogger(__name__)


def inspect_directories(
    directories_to_process: list[Path], validate: bool = False
) -> list[FilePair]:
    """
    Inspect the directories and match up integrated .expt and .refl files
    by name.
    """
    new_data: list[FilePair] = []
    for d in directories_to_process:
        expts_this, refls_this = ([], [])
        for file_ in list(d.glob("integrated*.expt")):
            expts_this.append(file_)
        for file_ in list(d.glob("integrated*.refl")):
            refls_this.append(file_)
        if len(expts_this) != len(refls_this):
            raise ValueError(
                f"Unequal number of experiments ({len(expts_this)}) "
                + f"and reflections ({len(refls_this)}) files found in {d}"
            )
        for expt, refl in zip(sorted(expts_this), sorted(refls_this)):
            fp = FilePair(expt, refl)
            if validate:
                try:
                    fp.validate()
                except AssertionError:
                    raise ValueError(
                        f"Files {fp.expt} & {fp.refl} not consistent, please check input data"
                    )
            new_data.append(fp)
        if not expts_this:
            xia2_logger.warning(f"No integrated data files found in {str(d)}")
    if not new_data:
        raise ValueError("No integrated datafiles found in directories")
    return new_data


def validate(expt: Path, refl: Path):
    fp = FilePair(expt, refl)
    try:
        fp.validate()
    except AssertionError:
        raise ValueError(
            f"Files {fp.expt} & {fp.refl} not consistent, please check input data"
        )
    else:
        return fp


def inspect_files(
    reflection_files: list[Path], experiment_files: list[Path], validate: bool = False
) -> list[FilePair]:
    """Inspect the input data, matching by the order of input."""
    new_data: list[FilePair] = []
    for refl_file, expt_file in zip(reflection_files, experiment_files):
        fp = FilePair(expt_file, refl_file)
        try:
            fp.check()
        except FileNotFoundError:
            continue
        if validate:
            try:
                fp.validate()
            except AssertionError:
                raise ValueError(
                    f"Files {fp.expt} & {fp.refl} not consistent, please check input order"
                )
        new_data.append(fp)
    return new_data


def record_merge_files(
    mergeresult: MergeResult, merge_wds: dict[str, Path]
) -> float | None:
    """
    Records the merge output files with the FileHandler, after checking if there was a
    resolution limit suggested and renaming the files to append _full.

    Returns: The suggested resolution limit.
    """
    recorded = False
    name = mergeresult.name
    resolution_limit = None
    if mergeresult.table_1_stats:
        if "Suggested" in mergeresult.table_1_stats:
            res_limits = mergeresult.table_1_stats.split("\n")[1]
            match = re.search(
                r"High resolution limit\s+(\d+(?:\.\d+)?)", res_limits
            )  # match first number
            full_limit_match = re.search(
                r"High resolution limit\s+(?:\d+(?:\.\d+)?\s+){3}(\d+(?:\.\d+)?)",
                res_limits,
            )  # match fourth number
            if match:
                # Rename the files to _full, as we will rerun with a resolution limit.
                resolution_limit = float(match.group(1))
                full_limit = (
                    float(full_limit_match.group(1)) if full_limit_match else ""
                )
                old_mtzname = mergeresult.merge_file.name
                new_mtzname = old_mtzname.removesuffix(".mtz") + "_full.mtz"
                new_logname = (
                    mergeresult.logfile.name.removesuffix(".log") + "_full.log"
                )
                shutil.move(mergeresult.merge_file, merge_wds[name] / new_mtzname)
                shutil.move(mergeresult.logfile, merge_wds[name] / new_logname)
                FileHandler.record_data_file(merge_wds[name] / new_mtzname)
                FileHandler.record_log_file(
                    new_logname[:-4], merge_wds[name] / new_logname
                )
                if mergeresult.jsonfile:
                    new_json = (
                        mergeresult.jsonfile.name.removesuffix(".json") + "_full.json"
                    )
                    shutil.move(mergeresult.jsonfile, merge_wds[name] / new_json)
                    FileHandler.record_more_log_file(
                        new_json[:-5], merge_wds[name] / new_json
                    )
                if mergeresult.htmlfile:
                    new_html = (
                        mergeresult.htmlfile.name.removesuffix(".html") + "_full.html"
                    )
                    shutil.move(mergeresult.htmlfile, merge_wds[name] / new_html)
                    FileHandler.record_html_file(
                        new_html[:-5], merge_wds[name] / new_html
                    )
                recorded = True
                mergeresult.summary += f"Merged mtz file at limit of the data range ({full_limit}Å): {new_mtzname}\n"
                mergeresult.summary += f"Merged mtz file at suggested resolution limit ({resolution_limit}Å): {old_mtzname}\n"
    if not recorded:
        FileHandler.record_data_file(mergeresult.merge_file)
        FileHandler.record_log_file(
            mergeresult.logfile.name.removesuffix(".log"), mergeresult.logfile
        )
        if mergeresult.jsonfile:
            FileHandler.record_more_log_file(
                mergeresult.jsonfile.name.removesuffix(".json"), mergeresult.jsonfile
            )
        if mergeresult.htmlfile:
            FileHandler.record_html_file(
                mergeresult.htmlfile.name.removesuffix(".html"), mergeresult.htmlfile
            )
        stats_lines = mergeresult.table_1_stats.split("\n")
        # table_1_stats can be empty e.g. if merging statistics could not be calculated
        res_limits = stats_lines[1] if len(stats_lines) > 1 else ""
        match = re.search(r"High resolution limit\s+(\d+(?:\.\d+)?)", res_limits)
        full_limit = ""
        if match:
            full_limit = "(" + match.group(1) + "Å)"
        mergeresult.summary += (
            "Single merged mtz file at limit of the data range "
            + f"{full_limit}"
            + f": {mergeresult.merge_file.name}\n"
        )
    return resolution_limit


class BaseDataReduction:
    _no_input_error_msg = (
        "No input data, (experiments+reflections files or integrated directories)\n"
        + "have been found in the input. Please provide at least some integrated/scaled data or\n"
        + "a directory of data integrated with xia2.ssx/dials.ssx_integrate\n"
        + " - Use directory= to specify a directory containing integrated data,\n"
        + "   or both reflections= and experiments= to specify integrated/scaled data files.\n"
        + " - Use steps=merge to remerge already scaled data\n"
    )

    def __init__(
        self,
        main_directory: Path,
        data: list[FilePair],
        reduction_params,
    ):
        self._main_directory: Path = main_directory
        self._reduction_params: ReductionParams = reduction_params

        # Prepend lines in the DIALS log files with the RFC3339 timestamp
        # of when they were logged. The environment variable is checked by
        # the DIALS log formatter and is inherited by the worker processes.
        if reduction_params.log_timestamp:
            os.environ["DIALS_LOG_TIMESTAMP"] = "1"

        self._data_reduction_wd: Path = self._main_directory / "data_reduction"
        self._filter_wd = self._data_reduction_wd / "prefilter"
        self._reindex_wd = self._data_reduction_wd / "reindex"
        self._scale_wd = self._data_reduction_wd / "scale"
        self._merge_wd = self._data_reduction_wd / "merge"

        self._integrated_data: list[FilePair] = []
        self._filtered_batches_to_process: list[ProcessingBatch] = []
        # self._files_to_scale: List[FilePair] = []
        self._batches_to_scale: list[ProcessingBatch] = []
        self._files_to_merge: list[FilePair] = []

        if not data:
            raise ValueError(self._no_input_error_msg)

        # set up the directory structures
        if not Path.is_dir(self._data_reduction_wd):
            Path.mkdir(self._data_reduction_wd)

        if "scale" in self._reduction_params.steps:
            self._integrated_data.extend(data)
            if not Path(self._scale_wd).is_dir():
                Path.mkdir(self._scale_wd)
        else:
            # just merge
            self._files_to_merge.extend(data)

        if not Path(self._merge_wd).is_dir():
            Path.mkdir(self._merge_wd)

        self._parsed_grouping = None
        if self._reduction_params.grouping or self._reduction_params.dose_series_repeat:
            if self._reduction_params.dose_series_repeat:
                option = (
                    "series_repeat"
                    if self._reduction_params.series_repeat_names
                    else "dose_series_repeat"
                )
                metadata_name = (
                    "series_point"
                    if self._reduction_params.series_repeat_names
                    else "dose_point"
                )
                expts = []
                for fp in self._integrated_data + self._files_to_merge:
                    expts.append(load.experiment_list(fp.expt, check_format=False))
                try:
                    self._parsed_grouping = dose_series_repeat_to_groupings(
                        expts,
                        self._reduction_params.dose_series_repeat,
                        metadata_name,
                    )
                except Exception as e:
                    xia2_logger.warning(
                        f"Unable to automatically deduce groupings from input data and {option} option."
                        + f"\nSpecific exception encountered: {e}"
                    )
                else:
                    xia2_logger.info(
                        f"Assigning {metadata_name} groups using: image-index modulo {self._reduction_params.dose_series_repeat} = {metadata_name}"
                    )
            if not self._parsed_grouping and self._reduction_params.grouping:
                try:
                    self._parsed_grouping = ParsedYAML(self._reduction_params.grouping)
                except Exception as e:
                    xia2_logger.warning(
                        f"Error parsing {self._reduction_params.grouping}\n"
                        + f"as a valid grouping yaml file, check input. Exception encountered:\n{e}"
                    )

    @classmethod
    def from_directories(
        cls,
        main_directory: Path,
        directories_to_process: list[Path],
        reduction_params,
        validate=False,
    ):
        new_data = inspect_directories(directories_to_process, validate)
        return cls(main_directory, new_data, reduction_params)

    @classmethod
    def from_files(
        cls,
        main_directory: Path,
        reflection_files: list[Path],
        experiment_files: list[Path],
        reduction_params,
        validate=False,
    ):
        # load and check all integrated files
        new_data = inspect_files(reflection_files, experiment_files, validate)
        return cls(main_directory, new_data, reduction_params)

    def run(self) -> None:
        if not self._integrated_data:
            xia2_logger.notice(banner("Merging"))  # type: ignore
            self._merge()
            return

        # first filter the data based on unit cells.
        xia2_logger.notice(banner("Filtering"))  # type: ignore
        good_crystals_data, best_unit_cell, space_group = self._filter()

        if not self._reduction_params.space_group:
            self._reduction_params.space_group = space_group
            xia2_logger.info(f"Using space group: {str(space_group)}")

        sym_requires_reindex = assess_for_indexing_ambiguities(
            self._reduction_params.space_group,
            best_unit_cell,
            self._reduction_params.lattice_symmetry_max_delta,
        )

        if sym_requires_reindex:
            # split good crystals based on batchsize
            xia2_logger.notice(banner("Reindexing"))  # type: ignore
            self._split_data_for_reindex(good_crystals_data)
            self._reindex()
        else:
            self._prepare_for_scaling(good_crystals_data)

        xia2_logger.notice(banner("Scaling"))  # type: ignore
        self._scale()
        xia2_logger.notice(banner("Merging"))  # type: ignore
        self._merge()

    def _split_data_for_reindex(self, good_crystals_data):
        self._filtered_batches_to_process = split_integrated_data(
            good_crystals_data,
            self._integrated_data,
            self._reduction_params,
        )

    def _filter(self) -> tuple[CrystalsDict, uctbx.unit_cell, sgtbx.space_group_info]:
        return filter_(self._filter_wd, self._integrated_data, self._reduction_params)

    def _reindex(self) -> None:
        reindexed_new_batches = parallel_cosym(
            self._reindex_wd,
            self._filtered_batches_to_process,
            self._reduction_params,
            nproc=self._reduction_params.nproc,
        )
        batches_to_scale = reindexed_new_batches
        if len(batches_to_scale) > 1:
            # first scale each batch
            batches_to_scale, dmins = scale_parallel_batches(
                self._reindex_wd, batches_to_scale, self._reduction_params
            )
            user_dmin = self._reduction_params.d_min
            if not user_dmin:
                dmins = np.array([d for d in dmins if d])
                if len(dmins):
                    self._reduction_params.d_min = np.mean(dmins)
            # Reindex all batches together.
            batches_to_scale = cosym_reindex(
                self._reindex_wd,
                batches_to_scale,
                self._reduction_params.d_min,
                self._reduction_params.lattice_symmetry_max_delta,
                self._reduction_params.partiality_threshold,
                reference=self._reduction_params.reference,
                reference_ksol=self._reduction_params.reference_ksol,
                reference_bsol=self._reduction_params.reference_bsol,
                nproc=self._reduction_params.nproc,
                reduction_params=self._reduction_params,
            )
            if not user_dmin:
                self._reduction_params.d_min = None
            xia2_logger.info(f"Consistently reindexed {len(batches_to_scale)} batches")
        elif self._reduction_params.reference:
            # scale and reindex a single batch
            batches_to_scale = scale_reindex_single(
                self._reindex_wd,
                batches_to_scale[0],
                self._reduction_params,
            )
        self._batches_to_scale = batches_to_scale

    def _prepare_for_scaling(self, good_crystals_data) -> None:
        self._batches_to_scale = split_integrated_data(
            good_crystals_data,
            self._integrated_data,
            self._reduction_params,
        )

    def _scale(self) -> None:
        raise NotImplementedError

    def _merge(self) -> None:
        scaled_results = self._files_to_merge

        uc_params = [flex.double() for _ in range(6)]
        for fp in scaled_results:
            expts = load.experiment_list(fp.expt, check_format=False)
            for c in expts.crystals():
                unit_cell = c.get_recalculated_unit_cell() or c.get_unit_cell()
                for i, p in enumerate(unit_cell.parameters()):
                    uc_params[i].append(p)
        self._reduction_params.space_group = c.get_space_group().info()
        best_unit_cell = uctbx.unit_cell(parameters=[flex.median(p) for p in uc_params])
        self._reduction_params.central_unit_cell = best_unit_cell
        n_final = len(uc_params[0])
        uc_str = ", ".join(str(round(i, 3)) for i in best_unit_cell.parameters())
        xia2_logger.info(
            f"{n_final} crystals in total scaled in space group {self._reduction_params.space_group}\nMedian cell: {uc_str}"
        )
        merge_input = {}
        merge_wds = {}
        if self._parsed_grouping:
            if "merge_by" in self._parsed_grouping._groupings:
                groups_for_merge, metadata_groups = yml_to_merged_filesdict(
                    self._merge_wd,
                    self._parsed_grouping,
                    scaled_results,
                    self._reduction_params,
                    grouping="merge_by",
                )
                if self._reduction_params.dose_series_repeat:
                    names = self._reduction_params.series_repeat_names
                    if names and len(names) != len(groups_for_merge):
                        xia2_logger.warning(
                            f"{len(names)} names given with series_repeat, but the data"
                            + f" was split into {len(groups_for_merge)} groups."
                            + " Using default group names."
                        )
                        names = None
                    if not names:
                        # Not essential, but nicer to be named dose rather than generic 'group'
                        names = [n.replace("group", "dose") for n in groups_for_merge]
                    groups_for_merge = dict(zip(names, groups_for_merge.values()))

                # move the data into subdirs
                for g, flist in groups_for_merge.items():
                    if flist:
                        new_files = []
                        if not Path(self._merge_wd / g).is_dir():
                            Path.mkdir(self._merge_wd / g)
                        for f in flist:
                            new_expt = f.expt.parent / g / f.expt.name
                            new_refl = f.refl.parent / g / f.refl.name
                            f.expt.rename(new_expt)
                            f.refl.rename(new_refl)
                            new_files.append(FilePair(new_expt, new_refl))
                        groups_for_merge[g] = new_files
                for g, flist in groups_for_merge.items():
                    if flist:
                        merge_input[f"{g}"] = flist
                        merge_wds[f"{g}"] = flist[0].expt.parent
                n_groups = len(groups_for_merge)
                if n_groups == 1:
                    xia2_logger.info(
                        f"All data within a single merge group based on metadata items: {', '.join(self._parsed_grouping.groupings['merge_by'].metadata_names)}"
                    )
                else:
                    xia2_logger.info(
                        f"Data split into {n_groups} merge groups based on metadata items: {', '.join(self._parsed_grouping.groupings['merge_by'].metadata_names)}"
                    )
                xia2_logger.info(
                    "Group data ranges:\n"
                    + "\n".join(
                        f"  {n}: {g}"
                        for n, g in zip(merge_input.keys(), metadata_groups)
                    )
                )
                if self._reduction_params.dose_series_repeat:
                    metadata_name = (
                        "series_point"
                        if self._reduction_params.series_repeat_names
                        else "dose_point"
                    )
                    xia2_logger.info(
                        f"Groups assigned using formula: image-index modulo {self._reduction_params.dose_series_repeat} = {metadata_name}"
                    )

        if not merge_input:  # i.e. no "merge_by" in parsed_grouping
            merge_wds = {"merged": self._data_reduction_wd / "merge" / "all"}
            if not Path(merge_wds["merged"]).is_dir():
                Path.mkdir(merge_wds["merged"])
            if self._reduction_params.merge_backend == "quicken":
                # quicken merge reads the files as they are (scaled output or
                # earlier group tables) and applies the same filter, best-cell d
                # and d_min as the group tables would, so none are written.
                merge_input = {"merged": list(scaled_results)}
            else:
                # NB at this point, data could be already grouped and filtered or still scaled output
                merge_input = apply_scaled_array_to_all_files(
                    merge_wds["merged"], scaled_results, self._reduction_params
                )
        if self._reduction_params.merge_backend == "quicken":
            self._merge_with_quicken(merge_input, merge_wds, best_unit_cell)
            return
        name_to_expts_arr: dict[str, tuple] = dict.fromkeys(merge_input.keys(), ())

        futures = {}
        with concurrent.futures.ProcessPoolExecutor(
            max_workers=self._reduction_params.nproc
        ) as pool:
            for name, filelist in merge_input.items():
                futures[pool.submit(prepare_scaled_array, filelist, best_unit_cell)] = (
                    name
                )
        for future in concurrent.futures.as_completed(futures):
            name = futures[future]
            name_to_expts_arr[name] = future.result()

        future_list = []
        summaries = dict.fromkeys(name_to_expts_arr.keys(), "")
        resolution_limits = {}
        with (
            record_step("dials.merge (parallel)"),
            concurrent.futures.ProcessPoolExecutor(
                max_workers=self._reduction_params.nproc
            ) as pool,
        ):
            for name, (scaled_array, elist) in name_to_expts_arr.items():
                future_list.append(
                    pool.submit(
                        merge,
                        merge_wds[name],
                        scaled_array,
                        elist,
                        self._reduction_params.d_min,
                        best_unit_cell,
                        self._reduction_params.partiality_threshold,
                        name,
                    )
                )

        for mergefuture in concurrent.futures.as_completed(future_list):
            mergeresult: MergeResult = mergefuture.result()
            if len(future_list) > 1:
                xia2_logger.info(f"Merged {mergeresult.name}")
            resolution_limit = record_merge_files(mergeresult, merge_wds)
            summaries[mergeresult.name] = mergeresult.summary
            if resolution_limit:
                resolution_limits[mergeresult.name] = resolution_limit

        for result in summaries.values():  # always print stats in same order
            if result:
                xia2_logger.info(result)
        # Now rerun merging where there was a suggested resolution limit within the data range.
        if resolution_limits:
            future_list = []
            with (
                record_step("dials.merge (parallel)"),
                concurrent.futures.ProcessPoolExecutor(
                    max_workers=self._reduction_params.nproc
                ) as pool,
            ):
                for name, (scaled_array, elist) in name_to_expts_arr.items():
                    if name in resolution_limits:
                        data = scaled_array.select(
                            scaled_array.d_spacings().data() >= resolution_limits[name]
                        )
                        future_list.append(
                            pool.submit(
                                merge,
                                merge_wds[name],
                                data,
                                elist,
                                resolution_limits[name],
                                best_unit_cell,
                                self._reduction_params.partiality_threshold,
                                name,
                            )
                        )
            for mergefuture in concurrent.futures.as_completed(future_list):
                record_merge_files(mergefuture.result(), merge_wds)

    def _merge_with_quicken(
        self,
        merge_input: dict[str, list[FilePair]],
        merge_wds: dict[str, Path],
        best_unit_cell: uctbx.unit_cell,
    ) -> None:
        """Merge each group's files with quicken merge, as _merge does with
        dials.merge, then again at the suggested resolution limit where there
        is one. The groups are merged one at a time, each with nproc threads."""
        params = self._reduction_params
        summaries = {}
        resolution_limits = {}
        for name, filelist in merge_input.items():
            mergeresult = quicken_merge(
                merge_wds[name], filelist, params, params.d_min, best_unit_cell, name
            )
            if len(merge_input) > 1:
                xia2_logger.info(f"Merged {name}")
            resolution_limit = record_merge_files(mergeresult, merge_wds)
            summaries[name] = mergeresult.summary
            if resolution_limit:
                resolution_limits[name] = resolution_limit
        for summary in summaries.values():
            if summary:
                xia2_logger.info(summary)
        for name, resolution_limit in resolution_limits.items():
            mergeresult = quicken_merge(
                merge_wds[name],
                merge_input[name],
                params,
                resolution_limit,
                best_unit_cell,
                name,
            )
            record_merge_files(mergeresult, merge_wds)
