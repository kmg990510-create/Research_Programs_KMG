"""One analysis run in memory: load the inputs, run PCA and target per set, compare groups.

Each set is analysed on its own (per-sample PCA); sets are only compared through their per-spectrum
values against the reference group. Nothing is written here (see ``export.write_run``).
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

import pandas as pd

from ..io import load_raman_txt_directory
from .dataset import SpectralInputError, SpectralSet
from .pca import PCAAnalysis, run_pca
from .settings import SpectralSettings
from .spec import AnalysisSpec
from .stats import compare_groups
from .target import TargetAnalysis, run_target

logger = logging.getLogger(__name__)

ID_COLUMNS = ("spectrum_id", "map_y", "map_x")


@dataclass(frozen=True, eq=False)
class SpectralRun:
    spec: AnalysisSpec
    settings: SpectralSettings
    sets: Mapping[str, SpectralSet]
    inputs: Mapping[str, str]
    pca: Mapping[str, PCAAnalysis] = field(default_factory=dict)
    target: Mapping[str, TargetAnalysis] = field(default_factory=dict)
    comparison: pd.DataFrame = field(default_factory=pd.DataFrame)

    @property
    def warnings(self) -> list[str]:
        out = [f"{label}: {w}" for label, a in self.pca.items() for w in a.warnings]
        return out + [f"{label}: {w}" for label, a in self.target.items() for w in a.warnings]


def load_input(path: str | Path, label: str, modality: str | None = None) -> SpectralSet:
    """A folder of Raman TXT spectra, or a fit report JSON (Raman or PL) that embeds raw spectra."""
    path = Path(path)
    if path.is_dir():
        records = load_raman_txt_directory(path)
        data = SpectralSet.from_records(records, label=label, modality=modality)
        if data.modality == "pl":
            raise SpectralInputError(
                "pl_raw_folder", f"{path}: give the PL fit report instead (it holds the spectra on the eV axis)",
            )
        return data
    if path.suffix.lower() == ".json" and path.is_file():
        payload = json.loads(path.read_text(encoding="utf-8"))
        rows = payload.get("spectra") if isinstance(payload, dict) else None
        if not isinstance(rows, list):
            raise SpectralInputError("not_a_report", f"{path}: no 'spectra' list in this JSON")
        data = SpectralSet.from_report_rows(rows, label=label, modality=modality)
        return data.replace(sources=(str(path),))
    raise SpectralInputError("unknown_input", f"{path}: give a folder of TXT spectra or a fit report JSON")


def value_columns(table: pd.DataFrame) -> list[str]:
    """Per-spectrum result columns that can be compared between groups."""
    return [c for c in table.columns if c not in ID_COLUMNS and not c.startswith("covariate_")]


def run_analysis(
    sets: Mapping[str, SpectralSet], spec: AnalysisSpec, settings: SpectralSettings,
    inputs: Mapping[str, str] | None = None, *, pca: bool = True, target: bool = True,
) -> SpectralRun:
    if not sets:
        raise SpectralInputError("empty_set", "no input sets")
    modalities = {s.modality for s in sets.values()}
    if len(modalities) != 1:
        raise SpectralInputError("mixed_modality", f"all sets must share one modality, got {sorted(modalities)}")
    wants_target = target and bool(spec.bands or spec.templates or spec.regions or spec.pairs)
    pca_out = {label: run_pca(data, spec, settings) for label, data in sets.items()} if pca else {}
    target_out: dict[str, TargetAnalysis] = {}
    if wants_target:
        order = list(sets)
        scales = None
        if spec.reference_group:
            if spec.reference_group not in sets:
                raise SpectralInputError("unknown_reference_group", f"reference group {spec.reference_group!r} is not an input label")
            order.remove(spec.reference_group)
            ref = run_target(sets[spec.reference_group], spec, settings)
            target_out[spec.reference_group] = ref
            scales = {k: tuple(v) for k, v in ref.notes.get("set_scales", {}).items() if k != "source"} or None
        for label in order:
            target_out[label] = run_target(sets[label], spec, settings, scales, spec.reference_group)
        target_out = {label: target_out[label] for label in sets}
    comparison = pd.DataFrame()
    if spec.reference_group:
        if not target_out:
            raise SpectralInputError("nothing_to_compare", "reference_group needs target values (bands or templates)")
        tables = {label: a.table for label, a in target_out.items()}
        columns = value_columns(next(iter(tables.values())))
        comparison = compare_groups(tables, columns, spec.reference_group, settings.mad_scale)
    for label in sets:
        logger.info("spectral run: %s (%d spectra)", label, sets[label].n_spectra)
    return SpectralRun(spec=spec, settings=settings, sets=dict(sets), inputs=dict(inputs or {}),
                       pca=pca_out, target=target_out, comparison=comparison)
