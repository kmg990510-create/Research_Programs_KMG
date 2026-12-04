"""Target analysis: band areas, Lorentzian template amplitudes, matched filters, and pair statistics.

Names used in ``pairs``, ``sets``, ``covariates`` and ``normalize_by`` refer to (in this order) a band,
a template, a ``<template>_<detector>`` score, a set, or an ``extra`` column of the input. A covariate
written ``log:<name>`` uses the natural log of that value. Band values in pairs and sets are the
normalized areas when ``normalize_by`` is given, otherwise the areas.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.ndimage import median_filter

from .bands import area_column, band_table, region_mask, window_mask
from .dataset import SpectralInputError, SpectralSet
from .preprocess import prepare
from .settings import SpectralSettings
from .spec import AnalysisSpec, SpecError, Template
from .stats import block_partial_r


@dataclass(frozen=True, eq=False)
class TargetAnalysis:
    data: SpectralSet
    table: pd.DataFrame
    pairs: pd.DataFrame
    blocks: pd.DataFrame
    region_spectra: pd.DataFrame
    warnings: list[str] = field(default_factory=list)
    notes: dict = field(default_factory=dict)


def lorentzian_template(axis: np.ndarray, template: Template) -> np.ndarray:
    axis = np.asarray(axis, dtype=float)
    out = np.zeros_like(axis)
    for center, fwhm, weight in zip(template.centers, template.fwhms, template.weights):
        half = fwhm / 2
        out += weight * half**2 / ((axis - center) ** 2 + half**2)
    return out


def _odd_channels(axis: np.ndarray, width: float) -> int:
    return int(width / np.mean(np.diff(axis))) | 1


def template_amplitude(
    axis: np.ndarray, values: np.ndarray, template: Template, highpass_width: float,
    value_range: tuple[float, float] | None, exclude: tuple[tuple[float, float], ...] = (),
) -> np.ndarray:
    """Least-squares amplitude of a high-passed template in high-passed spectra.

    Spectra and template are both high-passed by subtracting a running median of ``highpass_width``
    (axis units) over the contiguous ``value_range``; excluded windows are then left out of the fit.
    """
    axis = np.asarray(axis, dtype=float)
    span = np.ones(axis.size, dtype=bool) if value_range is None else window_mask(axis, value_range)
    x = axis[span]
    width = _odd_channels(x, highpass_width)
    if width >= x.size:
        raise SpectralInputError("highpass_too_wide", f"high-pass width {highpass_width} spans the whole range")
    y = np.asarray(values, dtype=float)[:, span]
    high = y - median_filter(y, size=(1, width), mode="nearest")
    shape = lorentzian_template(x, template)
    shape = shape - median_filter(shape, size=width, mode="nearest")
    keep = np.ones(x.size, dtype=bool)
    for window in exclude:
        keep &= ~window_mask(x, window)
    t = shape[keep]
    norm = float(t @ t)
    if norm <= 0:
        raise SpectralInputError("template_outside_range", f"template {template.name!r} has no signal in the analysis range")
    return high[:, keep] @ t / norm


def ledoit_wolf_covariance(matrix: np.ndarray) -> tuple[np.ndarray, float]:
    """Ledoit–Wolf shrinkage covariance of mean-centred rows (same estimator as scikit-learn's)."""
    x = np.asarray(matrix, dtype=float)
    x = x - x.mean(axis=0)
    n, p = x.shape
    empirical = x.T @ x / n
    x2 = x**2
    trace_mean = x2.sum() / (n * p)
    beta_sum = float((x2.T @ x2).sum())
    delta_sum = float((empirical**2).sum())
    beta = (beta_sum / n - delta_sum) / (n * p) if n > 0 else 0.0
    delta = (delta_sum - 2 * trace_mean * np.trace(empirical) + p * trace_mean**2) / p
    beta = min(beta, delta)
    shrinkage = 0.0 if beta == 0 else beta / delta
    return (1 - shrinkage) * empirical + shrinkage * trace_mean * np.eye(p), float(shrinkage)


def ppca_covariance(matrix: np.ndarray, components: int) -> np.ndarray:
    """Top-k principal directions with their variances plus a white floor (mean of the remaining variances)."""
    x = np.asarray(matrix, dtype=float)
    x = x - x.mean(axis=0)
    _, singular, right = np.linalg.svd(x, full_matrices=False)
    lam = singular**2 / max(len(x) - 1, 1)
    k = min(components, len(lam) - 1)
    floor = lam[k:].mean() if len(lam) > k else 0.0
    if floor <= 0:
        raise SpectralInputError("ppca_degenerate", "no residual variance left for the PPCA noise floor")
    return right[:k].T @ np.diag(lam[:k]) @ right[:k] + floor * np.eye(x.shape[1])


def matched_filter_scores(
    axis: np.ndarray, matrix: np.ndarray, template: np.ndarray, detectors: tuple[str, ...],
    covariance: np.ndarray, osp_order: int,
) -> dict[str, np.ndarray]:
    """AMF, ACE (signed adaptive cosine) and OSP scores of one template on the rows of ``matrix``.

    AMF = t'S⁻¹(x−μ)/√(t'S⁻¹t); ACE = AMF/√((x−μ)'S⁻¹(x−μ)); OSP = t'P x / t'P t with
    P = I − B B⁺ and B = [mean spectrum, 1, z, …, z^order] (z = axis scaled to −1…1).
    """
    matrix = np.asarray(matrix, dtype=float)
    mu = matrix.mean(axis=0)
    centred = matrix - mu
    out: dict[str, np.ndarray] = {}
    if {"AMF", "ACE"} & set(detectors):
        solve_t = np.linalg.solve(covariance, template)
        amf = centred @ solve_t / np.sqrt(template @ solve_t)
        if "AMF" in detectors:
            out["AMF"] = amf
        if "ACE" in detectors:
            whitened = np.linalg.solve(covariance, centred.T).T
            out["ACE"] = amf / np.sqrt(np.einsum("ij,ij->i", centred, whitened))
    if "OSP" in detectors:
        z = (axis - axis.mean()) / ((axis[-1] - axis[0]) / 2)
        basis = np.column_stack([mu] + [z**d for d in range(osp_order + 1)])
        projector = np.eye(axis.size) - basis @ np.linalg.pinv(basis)
        pt = projector @ template
        denominator = float(template @ pt)
        if abs(denominator) < 1e-12:
            raise SpectralInputError("template_in_background", "the template lies in the OSP background subspace")
        out["OSP"] = matrix @ pt / denominator
    return out


def run_target(data: SpectralSet, spec: AnalysisSpec, settings: SpectralSettings) -> TargetAnalysis:
    unit = settings.axis_unit(data.modality)
    warnings: list[str] = []
    notes: dict = {}
    prepared = prepare(data, spec, settings, smoothing=False)
    full = prepared.full
    table = pd.DataFrame({"spectrum_id": list(data.spectrum_ids)})
    if data.is_map:
        table["map_y"] = data.grid[:, 0]
        table["map_x"] = data.grid[:, 1]
    values: dict[str, np.ndarray] = {}
    if spec.bands:
        areas = band_table(data, spec.bands, unit, full)
        table = table.join(areas)
        for band in spec.bands:
            values[band.name] = areas[area_column(band.name, unit)].to_numpy()
    if spec.templates or spec.detectors:
        if not spec.templates:
            raise SpecError("spec.detectors: needs templates")
        if data.modality == "pl":
            raise SpectralInputError("template_unsupported_for_pl", "template amplitudes and matched filters are not enabled for PL")
        templates = list(spec.templates) + [t.shifted(s) for t in spec.templates for s in spec.decoy_shifts]
        for template in templates:
            amp = template_amplitude(data.axis, full, template, settings.raman_highpass_width, spec.range, spec.exclude)
            table[f"{template.name}_amplitude"] = amp
            values[template.name] = amp
        if spec.detectors:
            axis = data.axis[prepared.mask]
            matrix = full[:, prepared.mask]
            if settings.covariance == "ledoit_wolf":
                covariance, shrinkage = ledoit_wolf_covariance(matrix)
                notes["ledoit_wolf_shrinkage"] = shrinkage
            else:
                covariance = ppca_covariance(matrix, settings.ppca_components)
            for template in templates:
                scores = matched_filter_scores(axis, matrix, lorentzian_template(axis, template), spec.detectors,
                                               covariance, settings.osp_polynomial_order)
                for detector, score in scores.items():
                    table[f"{template.name}_{detector}"] = score
                    values[f"{template.name}_{detector}"] = score

    def lookup(name: str) -> np.ndarray:
        if name.startswith("log:"):
            base = lookup(name[4:])
            if (base <= 0).any():
                raise SpectralInputError("log_of_nonpositive", f"{name}: values must be positive to take the log")
            return np.log(base)
        if name in values:
            return values[name]
        if data.extra is not None and name in data.extra.columns:
            return data.extra_column(name)
        raise SpecError(f"spec: {name!r} is not a band, template, detector score, set or input column")

    if spec.normalize_by:
        norm = lookup(spec.normalize_by)
        if not np.all(np.isfinite(norm)) or (norm == 0).any():
            raise SpectralInputError("bad_normalizer", f"normalize_by {spec.normalize_by!r} has zero or missing values")
        for band in spec.bands:
            normalized = values[band.name] / norm
            table[f"{band.name}_area_per_{spec.normalize_by}"] = normalized
            values[band.name] = normalized
    for set_name, members in spec.sets.items():
        stacked = np.column_stack([lookup(m) for m in members])
        table[f"set_{set_name}"] = stacked.mean(axis=1)
        values[set_name] = table[f"set_{set_name}"].to_numpy()
    covariates = {name: lookup(name) for name in spec.covariates}
    for name, column in covariates.items():
        table[f"covariate_{name}"] = column
    pairs = pd.DataFrame()
    blocks = pd.DataFrame()
    if spec.pairs:
        columns = {name: lookup(name) for pair in spec.pairs for name in pair}
        if any(not np.isfinite(c).all() for c in covariates.values()):
            raise SpectralInputError("non_finite_covariate", "a covariate has missing values; fill or drop them before the run")
        pairs, blocks = block_partial_r(data, columns, covariates, spec.pairs, settings.block_width)
    region_spectra = pd.DataFrame()
    if spec.regions:
        region_spectra = pd.DataFrame({f"axis_{unit}": data.axis})
        for name, region in spec.regions.items():
            region_spectra[name] = full[region_mask(data, region)].mean(axis=0)
    return TargetAnalysis(data=data, table=table, pairs=pairs, blocks=blocks, region_spectra=region_spectra, warnings=warnings,
                          notes={**prepared.notes, **notes})
