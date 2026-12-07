"""Target analysis: band areas, Lorentzian template amplitudes, matched filters, and pair statistics.

Names used in ``pairs``, ``sets``, ``covariates``, ``adjust`` and ``normalize_by`` refer to (in this order)
a band, a template, a ``<template>_<detector>`` score, a set, or an ``extra`` column of the input. A name
written ``log:<name>`` uses the natural log of that value.

Order of the per-spectrum values:
1. band areas, template amplitudes, detector scores (on the row-referenced spectra when the spec has one);
2. ``adjust``: each target is regressed on [1, by] per spectrum and the mean is kept (``adjusted_<name>``);
3. ``normalize_by``: band values divided by that value (``<band>_area_per_<name>``);
4. ``sets``: each member is put in robust σ units, (value − center) / scale with center = median and
   scale = ``robust.mad_scale`` × MAD, so every member weighs the same; the set is the mean (``set_<name>``).
   ``run_analysis`` takes center and scale from the reference group when the spec names one, so the
   groups share one scale; otherwise each set uses its own.
Covariates, ``adjust.by`` and ``normalize_by`` are read from the spectra before the row reference is
subtracted (the row reference is a special correction of the weak signal), unless the spec sets
``covariates_after_row_reference: true``.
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
from .stats import block_partial_r, residualize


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


def _band_and_template_values(
    data: SpectralSet, spectra: np.ndarray, spec: AnalysisSpec, settings: SpectralSettings, unit: str,
) -> dict[str, np.ndarray]:
    out = {}
    if spec.bands:
        areas = band_table(data, spec.bands, unit, spectra)
        out.update({b.name: areas[area_column(b.name, unit)].to_numpy() for b in spec.bands})
    if data.modality == "raman":
        for template in spec.templates:
            out[template.name] = template_amplitude(data.axis, spectra, template, settings.raman_highpass_width,
                                                    spec.range, spec.exclude)
    return out


def set_scales(values: dict[str, np.ndarray], members: list[str], mad_scale: float) -> dict[str, tuple[float, float]]:
    """Robust center (median) and scale (mad_scale × MAD) of each set member."""
    out = {}
    for name in members:
        v = values[name][np.isfinite(values[name])]
        center = float(np.median(v))
        scale = mad_scale * float(np.median(np.abs(v - center)))
        if not scale > 0:
            raise SpectralInputError("zero_spread", f"set member {name!r} has no spread; it cannot be put in σ units")
        out[name] = (center, scale)
    return out


def run_target(
    data: SpectralSet, spec: AnalysisSpec, settings: SpectralSettings,
    scales: dict[str, tuple[float, float]] | None = None, scale_source: str | None = None,
) -> TargetAnalysis:
    """``scales`` (member → center, scale) fixes the set units; by default each set uses its own."""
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

    covariate_values = dict(values)  # covariates use the raw values, not adjusted or normalized ones
    if spec.row_reference is not None and not spec.covariates_after_row_reference:
        covariate_values = {**values, **_band_and_template_values(data, prepared.unreferenced, spec, settings, unit)}
        notes["covariates_from"] = "spectra before row reference"

    def lookup(name: str, source: dict[str, np.ndarray] | None = None) -> np.ndarray:
        source = values if source is None else source
        if name.startswith("log:"):
            base = lookup(name[4:], source)
            if (base <= 0).any():
                raise SpectralInputError("log_of_nonpositive", f"{name}: values must be positive to take the log")
            return np.log(base)
        if name in source:
            return source[name]
        if data.extra is not None and name in data.extra.columns:
            return data.extra_column(name)
        raise SpecError(f"spec: {name!r} is not a band, template, detector score, set or input column")

    if spec.adjust:
        by = np.column_stack([lookup(name, covariate_values) for name in spec.adjust.by])
        for name in spec.adjust.targets:
            if name not in values:
                raise SpecError(f"spec.adjust.targets: {name!r} is not a band, template or detector score")
            adjusted = residualize(values[name], by, keep_mean=True)
            table[f"adjusted_{name}"] = adjusted
            values[name] = adjusted
    if spec.normalize_by:
        norm = lookup(spec.normalize_by, covariate_values)
        if not np.all(np.isfinite(norm)) or (norm == 0).any():
            raise SpectralInputError("bad_normalizer", f"normalize_by {spec.normalize_by!r} has zero or missing values")
        for band in spec.bands:
            normalized = values[band.name] / norm
            table[f"{band.name}_area_per_{spec.normalize_by}"] = normalized
            values[band.name] = normalized
    if spec.sets:
        members = list(dict.fromkeys(m for ms in spec.sets.values() for m in ms))
        member_values = {m: lookup(m) for m in members}
        if scales is None:
            scales, scale_source = set_scales(member_values, members, settings.mad_scale), data.label
        missing = [m for m in members if m not in scales]
        if missing:
            raise SpecError(f"spec.sets: no scale for {missing}")
        notes["set_scales"] = {"source": scale_source, **{m: list(scales[m]) for m in members}}
        for set_name, set_members in spec.sets.items():
            stacked = np.column_stack([(member_values[m] - scales[m][0]) / scales[m][1] for m in set_members])
            table[f"set_{set_name}"] = stacked.mean(axis=1)
            values[set_name] = table[f"set_{set_name}"].to_numpy()
    covariates = {name: lookup(name, {**covariate_values, **{k: v for k, v in values.items() if k not in covariate_values}})
                  for name in spec.covariates}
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
