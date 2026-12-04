"""Statistics on per-spectrum values: covariate residuals, block partial correlation, spatial nulls."""

from __future__ import annotations

from typing import Mapping, Sequence

import numpy as np
import pandas as pd
from scipy import stats as sps

from .dataset import SpectralInputError, SpectralSet
from .spatial import block_means, neighbor_mean


def correlation(a: np.ndarray, b: np.ndarray) -> float:
    """Pearson r over pairs where both are finite; NaN when fewer than 3 pairs or a constant input."""
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    ok = np.isfinite(a) & np.isfinite(b)
    if ok.sum() < 3 or np.std(a[ok]) == 0 or np.std(b[ok]) == 0:
        return float("nan")
    return float(np.corrcoef(a[ok], b[ok])[0, 1])


def residualize(values: np.ndarray, covariates: np.ndarray | None, keep_mean: bool = False) -> np.ndarray:
    """Least-squares residual of ``values`` (n,) or (n, m) on [1, covariates]; optionally add the mean back."""
    values = np.asarray(values, dtype=float)
    n = values.shape[0]
    design = np.ones((n, 1)) if covariates is None or np.size(covariates) == 0 else np.column_stack([np.ones(n), covariates])
    if not np.isfinite(design).all() or not np.isfinite(values).all():
        raise SpectralInputError("non_finite_covariate", "values and covariates must be finite before residualizing")
    coef, *_ = np.linalg.lstsq(design, values, rcond=None)
    residual = values - design @ coef
    return residual + values.mean(axis=0) if keep_mean else residual


def partial_r_test(x: np.ndarray, y: np.ndarray, n_covariates: int) -> tuple[float, float, int]:
    """r between two residual vectors and its two-sided t-test p with n − 2 − q degrees of freedom."""
    r = correlation(x, y)
    dof = len(x) - 2 - n_covariates
    if not np.isfinite(r) or dof < 1:
        return r, float("nan"), dof
    if abs(r) >= 1:
        return r, 0.0, dof
    t = r * np.sqrt(dof / (1 - r * r))
    return r, float(2 * sps.t.sf(abs(t), dof)), dof


def block_partial_r(
    data: SpectralSet, columns: Mapping[str, np.ndarray], covariates: Mapping[str, np.ndarray],
    pairs: Sequence[tuple[str, str]], width: int,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Partial r between column pairs on complete width × width block means, covariates regressed out.

    For a non-map set, the units are the spectra themselves (width is not used). Returns the pair
    table and the per-block residual table (block_y, block_x 0-based, one residual column per name).
    """
    names = list(dict.fromkeys(n for pair in pairs for n in pair))
    missing = [n for n in names if n not in columns]
    if missing:
        raise SpectralInputError("unknown_column", f"pair members not computed: {missing}")
    stack = np.column_stack([columns[n] for n in names] + [covariates[c] for c in covariates]) if covariates else \
        np.column_stack([columns[n] for n in names])
    if data.is_map:
        index, means = block_means(data.to_grid(stack), width)
        unit = f"{width}x{width} block"
    else:
        ok = np.isfinite(stack).all(axis=1)
        index, means = np.column_stack([np.flatnonzero(ok), np.zeros(ok.sum(), dtype=int)]), stack[ok]
        unit = "spectrum"
    q = len(covariates)
    residual = residualize(means[:, : len(names)], means[:, len(names):] if q else None)
    frame = pd.DataFrame(residual, columns=names)
    rows = []
    for x, y in pairs:
        r, p, dof = partial_r_test(frame[x].to_numpy(), frame[y].to_numpy(), q)
        rows.append({"pair": f"{x} ~ {y}", "x": x, "y": y, "partial_r": r, "p": p, "n_units": len(frame),
                     "unit": unit, "dof": dof, "covariates": ", ".join(covariates)})
    blocks = pd.DataFrame({"block_y": index[:, 0], "block_x": index[:, 1]}).join(frame)
    return pd.DataFrame(rows), blocks


def quantile_split_spectrum(
    ranking: np.ndarray, spectra: np.ndarray, quantile: float,
) -> tuple[np.ndarray, np.ndarray, int, int]:
    """Mean spectrum of the top ``quantile`` units minus the bottom ``quantile`` units, with its standard error."""
    ranking = np.asarray(ranking, dtype=float)
    hi = ranking >= np.quantile(ranking, 1 - quantile)
    lo = ranking <= np.quantile(ranking, quantile)
    if hi.sum() < 2 or lo.sum() < 2:
        raise SpectralInputError("too_few_units", "each quantile group needs at least two units")
    diff = spectra[hi].mean(axis=0) - spectra[lo].mean(axis=0)
    se = np.sqrt(spectra[hi].var(axis=0, ddof=1) / hi.sum() + spectra[lo].var(axis=0, ddof=1) / lo.sum())
    return diff, se, int(hi.sum()), int(lo.sum())


def neighbor_shift_null(
    predictor: np.ndarray, response: np.ndarray, quantile: float, min_shift: int,
) -> tuple[float, float, int]:
    """Response contrast between pixels whose neighbours are high vs low in the predictor, with a shift null.

    Pixels are ranked by the mean of their 8 neighbours in ``predictor`` (self excluded, so the pixel's
    own noise cannot select it). The contrast is mean response of the top quantile minus the bottom.
    The null circularly shifts the predictor map by every (dy, dx) at least ``min_shift`` from the edges;
    the tail is (1 + #|null| ≥ |observed|) / (1 + #null). Returns (observed, tail, n_shifts).
    """
    predictor = neighbor_mean(np.asarray(predictor, dtype=float))
    response = np.asarray(response, dtype=float)

    def contrast(v: np.ndarray) -> float:
        lo, hi = np.nanquantile(v, (quantile, 1 - quantile))
        return float(np.nanmean(response[v >= hi]) - np.nanmean(response[v <= lo]))

    observed = contrast(predictor)
    ny, nx = predictor.shape
    shifts = [(dy, dx) for dy in range(min_shift, ny - min_shift + 1) for dx in range(min_shift, nx - min_shift + 1)]
    if not shifts:
        raise SpectralInputError("map_too_small", f"no circular shift ≥ {min_shift} px fits this map")
    null = np.array([contrast(np.roll(predictor, (dy, dx), axis=(0, 1))) for dy, dx in shifts])
    tail = (1 + np.count_nonzero(np.abs(null) >= abs(observed))) / (1 + len(null))
    return observed, float(tail), len(null)


def robust_z(values: np.ndarray, reference: np.ndarray, mad_scale: float) -> dict[str, float]:
    """Median shift of ``values`` from ``reference`` in units of the reference's robust σ."""
    values = np.asarray(values, dtype=float)
    reference = np.asarray(reference, dtype=float)
    values, reference = values[np.isfinite(values)], reference[np.isfinite(reference)]
    ref_median = float(np.median(reference))
    sigma = mad_scale * float(np.median(np.abs(reference - ref_median)))
    delta = float(np.median(values)) - ref_median
    return {
        "median": float(np.median(values)), "reference_median": ref_median, "delta": delta,
        "z_vs_reference": delta / sigma if sigma > 0 else float("nan"),
        "frac_above_reference_p95": float(np.mean(values > np.quantile(reference, 0.95))),
    }


def compare_groups(
    tables: Mapping[str, pd.DataFrame], columns: Sequence[str], reference: str, mad_scale: float,
) -> pd.DataFrame:
    """Robust z of every group against the reference group, column by column."""
    if reference not in tables:
        raise SpectralInputError("unknown_reference_group", f"reference group {reference!r} is not among {list(tables)}")
    rows = []
    for group, table in tables.items():
        for column in columns:
            rows.append({"group": group, "column": column,
                         **robust_z(table[column].to_numpy(), tables[reference][column].to_numpy(), mad_scale)})
    return pd.DataFrame(rows)
