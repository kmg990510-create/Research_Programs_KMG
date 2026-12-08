"""PCA of a spectral set: loadings, scores, and band heights in units of loading noise.

Sign rule (one rule for every use): each loading is oriented so that its sum over the channels used
in the PCA is positive. Band heights are read on the loading itself: mean of the loading above a
straight line fitted to the band's side windows, divided by the loading's point-to-point noise in the
spec's noise window. All components and all bands are computed in one pass.

With ``pca_sets: true`` the spec's ``sets`` (groups of bands) are used in the PCA too: each component is
re-oriented so that the set whose mean loading σ has the largest magnitude is positive, and the per-spectrum
set signal (mean over the members of score × loading height, in counts) is kept. The set signal does not
depend on the component's sign, because flipping a component flips both the score and the loading height.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .bands import window_mask
from .dataset import SpectralInputError, SpectralSet
from .preprocess import Prepared, prepare
from .settings import SpectralSettings
from .spatial import smooth_cube
from .spec import AnalysisSpec, Band, SpecError, Window


@dataclass(frozen=True, eq=False)
class PCAResult:
    """Mean-centred PCA. ``loadings`` is (channels, k); ``scores`` (spectra, k) in the data's counts."""

    axis: np.ndarray
    mean_spectrum: np.ndarray
    loadings: np.ndarray
    scores: np.ndarray
    explained: np.ndarray

    @property
    def n_components(self) -> int:
        return int(self.loadings.shape[1])


@dataclass(frozen=True, eq=False)
class PCAAnalysis:
    data: SpectralSet
    prepared: Prepared
    result: PCAResult
    band_sigma: pd.DataFrame
    null: pd.DataFrame | None = None
    orientation: pd.DataFrame | None = None
    set_signal: pd.DataFrame | None = None
    warnings: list[str] = field(default_factory=list)


def spectral_pca(matrix: np.ndarray, n_components: int) -> PCAResult:
    """SVD of the mean-centred (spectra × channels) matrix, oriented by the positive-sum rule.

    ``explained`` is each component's share of the total variance (all components, not only the k kept).
    """
    matrix = np.asarray(matrix, dtype=float)
    if matrix.ndim != 2 or min(matrix.shape) < 2:
        raise SpectralInputError("too_few_for_pca", f"PCA needs at least 2 spectra and 2 channels, got {matrix.shape}")
    k = int(min(n_components, *matrix.shape))
    mean = matrix.mean(axis=0)
    left, singular, right = np.linalg.svd(matrix - mean, full_matrices=False)
    variance = singular**2
    total = variance.sum()
    explained = variance / total if total > 0 else np.zeros_like(variance)
    loadings = right[:k].T.copy()
    scores = (left[:, :k] * singular[:k]).copy()
    sign = np.sign(loadings.sum(axis=0))
    sign[sign == 0] = 1
    return PCAResult(axis=np.empty(0), mean_spectrum=mean, loadings=loadings * sign, scores=scores * sign, explained=explained[:k])


def loading_noise(axis: np.ndarray, loadings: np.ndarray, noise_window: Window, detrend_order: int) -> np.ndarray:
    """Point-to-point noise of each loading in the noise window: std(diff(detrended)) / √2."""
    mask = window_mask(axis, noise_window)
    if mask.sum() < detrend_order + 3:
        raise SpectralInputError("noise_window_too_small", f"noise window {noise_window} has {mask.sum()} channels on this axis")
    x = axis[mask]
    y = loadings[mask]
    trend = np.polynomial.polynomial.polyvander(x - x.mean(), detrend_order)
    coef, *_ = np.linalg.lstsq(trend, y, rcond=None)
    residual = y - trend @ coef
    return np.std(np.diff(residual, axis=0), axis=0) / np.sqrt(2)


def loading_heights(axis: np.ndarray, loadings: np.ndarray, bands: tuple[Band, ...]) -> np.ndarray:
    """(bands, components): mean of each loading over the center window above a line fitted to the sides."""
    out = np.empty((len(bands), loadings.shape[1]))
    for i, band in enumerate(bands):
        side = window_mask(axis, band.left) | window_mask(axis, band.right)
        center = window_mask(axis, band.center)
        if window_mask(axis, band.left).sum() < 1 or window_mask(axis, band.right).sum() < 1 or not center.any():
            raise SpectralInputError(
                "band_outside_pca_channels", f"band {band.name!r} has no channels in a side or center window of the PCA channels",
            )
        design = np.column_stack([np.ones(side.sum()), axis[side] - axis[side].mean()])
        coef, *_ = np.linalg.lstsq(design, loadings[side], rcond=None)
        line = np.column_stack([np.ones(center.sum()), axis[center] - axis[side].mean()]) @ coef
        out[i] = (loadings[center] - line).mean(axis=0)
    return out


def band_sigma_table(
    axis: np.ndarray, result: PCAResult, bands: tuple[Band, ...], noise_window: Window, detrend_order: int,
) -> pd.DataFrame:
    noise = loading_noise(axis, result.loadings, noise_window, detrend_order)
    heights = loading_heights(axis, result.loadings, bands)
    rows = [
        {"component": k + 1, "band": band.name, "loading_height": heights[i, k],
         "loading_noise": noise[k], "loading_sigma": heights[i, k] / noise[k] if noise[k] > 0 else np.nan}
        for k in range(result.n_components) for i, band in enumerate(bands)
    ]
    return pd.DataFrame(rows, columns=["component", "band", "loading_height", "loading_noise", "loading_sigma"])


def band_signal(result: PCAResult, band_sigma: pd.DataFrame, component: int, band: str) -> np.ndarray:
    """Counts carried by one component in one band per spectrum: score × loading height."""
    row = band_sigma[(band_sigma.component == component) & (band_sigma.band == band)]
    if row.empty:
        raise SpecError(f"no loading height for component {component}, band {band!r}")
    return result.scores[:, component - 1] * float(row.loading_height.iloc[0])


def set_signal(result: PCAResult, band_sigma: pd.DataFrame, component: int, members) -> np.ndarray:
    """Mean of ``band_signal`` over the member bands of one set (counts). Independent of the component's sign."""
    members = list(members)
    if not members:
        raise SpecError("a set needs at least one member band")
    return np.mean([band_signal(result, band_sigma, component, band) for band in members], axis=0)


def orient_by_sets(
    result: PCAResult, band_sigma: pd.DataFrame, sets: dict,
) -> tuple[PCAResult, pd.DataFrame, pd.DataFrame]:
    """Re-orient every component so that its dominant set is positive.

    The dominant set of a component is the set whose mean member loading σ has the largest magnitude
    (the first such set in ``sets`` order on a tie). If that mean is negative the loading, scores, loading
    heights and σ of the component are all multiplied by −1. Returns the oriented result and band table and
    a table ``component, dominant_set, dominant_mean_sigma, flipped`` (σ after orientation).
    """
    if not sets:
        raise SpecError("orient_by_sets: needs at least one set")
    sign = np.ones(result.n_components)
    rows = []
    for k in range(1, result.n_components + 1):
        table = band_sigma[band_sigma.component == k].set_index("band").loading_sigma
        means = {}
        for name, members in sets.items():
            missing = [m for m in members if m not in table.index]
            if missing:
                raise SpecError(f"sets.{name}: {missing} not in the PCA bands (with pca_sets every member must be a band)")
            means[name] = float(np.mean([table[m] for m in members]))
        finite = {n: v for n, v in means.items() if np.isfinite(v)}
        if not finite:
            rows.append({"component": k, "dominant_set": "", "dominant_mean_sigma": np.nan, "flipped": False})
            continue
        dominant = max(finite, key=lambda n: abs(finite[n]))
        if finite[dominant] < 0:
            sign[k - 1] = -1.0
        rows.append({"component": k, "dominant_set": dominant, "dominant_mean_sigma": sign[k - 1] * finite[dominant],
                     "flipped": bool(sign[k - 1] < 0)})
    oriented = PCAResult(axis=result.axis, mean_spectrum=result.mean_spectrum, loadings=result.loadings * sign,
                         scores=result.scores * sign, explained=result.explained)
    factor = band_sigma.component.map(lambda c: sign[int(c) - 1]).to_numpy(dtype=float)
    sigma = band_sigma.copy()
    sigma["loading_height"] = sigma.loading_height.to_numpy(dtype=float) * factor
    sigma["loading_sigma"] = sigma.loading_sigma.to_numpy(dtype=float) * factor
    return oriented, sigma, pd.DataFrame(rows, columns=["component", "dominant_set", "dominant_mean_sigma", "flipped"])


def set_signal_table(result: PCAResult, band_sigma: pd.DataFrame, sets: dict) -> pd.DataFrame:
    """Per spectrum, ``PC<k>_<set>`` = set signal of every component and set (counts)."""
    return pd.DataFrame({f"PC{k}_{name}": set_signal(result, band_sigma, k, members)
                         for k in range(1, result.n_components + 1) for name, members in sets.items()})


def _pca_on(prepared_matrix: np.ndarray, data: SpectralSet, width: int, k: int) -> PCAResult:
    matrix = prepared_matrix
    if width > 1:
        matrix = data.from_grid(smooth_cube(data.to_grid(matrix), width))
    return spectral_pca(matrix, k)


def run_pca(data: SpectralSet, spec: AnalysisSpec, settings: SpectralSettings) -> PCAAnalysis:
    """Preprocess, PCA, band heights for every component and band, and the optional shuffle null."""
    if spec.bands and spec.noise_window is None:
        raise SpecError("spec.noise_window: required to express loading band heights in noise units")
    raw = prepare(data, spec, settings, smoothing=False)
    width = spec.smoothing_width or settings.smoothing_width
    k = spec.n_components or settings.n_components
    result = _pca_on(raw.matrix, data, width, k)
    axis = raw.axis
    result = PCAResult(axis=axis, mean_spectrum=result.mean_spectrum, loadings=result.loadings,
                       scores=result.scores, explained=result.explained)
    prepared = Prepared(data=data, full=raw.full, mask=raw.mask,
                        matrix=data.from_grid(smooth_cube(data.to_grid(raw.matrix), width)) if width > 1 else raw.matrix,
                        smoothing_width=width, notes=raw.notes, before_reference=raw.before_reference)
    warnings: list[str] = []
    if result.n_components < k:
        warnings.append(f"n_components reduced from {k} to {result.n_components} by the data size")
    sigma = pd.DataFrame(columns=["component", "band", "loading_height", "loading_noise", "loading_sigma"])
    if spec.bands:
        sigma = band_sigma_table(axis, result, spec.bands, spec.noise_window, settings.detrend_order)
    orientation = signal = None
    if spec.pca_sets:
        if not spec.bands or not spec.sets:
            raise SpecError("spec.pca_sets: needs bands and sets")
        result, sigma, orientation = orient_by_sets(result, sigma, spec.sets)
        signal = set_signal_table(result, sigma, spec.sets)
    null = None
    if spec.pca_null:
        if not spec.bands:
            raise SpecError("spec.pca_null: needs bands to compare against the null")
        data.require_map("pca_null (pixel-shuffle null)")
        if width <= 1:
            warnings.append("pca_null without spatial smoothing: shuffling pixels does not change a per-pixel PCA")
        null = shuffle_null(raw.matrix, data, width, result.n_components, axis, spec, settings, sigma)
    return PCAAnalysis(data=data, prepared=prepared, result=result, band_sigma=sigma, null=null,
                       orientation=orientation, set_signal=signal, warnings=warnings)


def shuffle_null(
    matrix: np.ndarray, data: SpectralSet, width: int, k: int, axis: np.ndarray,
    spec: AnalysisSpec, settings: SpectralSettings, observed: pd.DataFrame,
) -> pd.DataFrame:
    """Pixel-shuffle null: permute map positions, smooth, PCA, band σ; per band the largest |σ| over components."""
    rng = np.random.default_rng(settings.null_seed)
    draws = []
    for _ in range(settings.null_shuffles):
        shuffled = matrix[rng.permutation(len(matrix))]
        result = _pca_on(shuffled, data, width, k)
        result = PCAResult(axis, result.mean_spectrum, result.loadings, result.scores, result.explained)
        table = band_sigma_table(axis, result, spec.bands, spec.noise_window, settings.detrend_order)
        draws.append(table.assign(abs_sigma=table.loading_sigma.abs()).groupby("band").abs_sigma.max())
    null = pd.DataFrame(draws)
    obs = observed.assign(abs_sigma=observed.loading_sigma.abs()).groupby("band").abs_sigma.max()
    rows = []
    for band in spec.bands:
        values = null[band.name].to_numpy()
        rows.append({
            "band": band.name, "observed_max_abs_sigma": float(obs[band.name]),
            "null_mean_max_abs_sigma": float(values.mean()), "null_max_max_abs_sigma": float(values.max()),
            "null_tail": float((1 + np.count_nonzero(values >= obs[band.name])) / (1 + len(values))),
            "shuffles": len(values), "smoothing_width": width,
        })
    return pd.DataFrame(rows)
