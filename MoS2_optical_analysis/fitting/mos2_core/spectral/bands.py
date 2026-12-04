"""Band areas above a local straight baseline, and region difference spectra.

All windows are closed: a channel at ``low`` or ``high`` belongs to the window.
"""

from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd
from scipy.integrate import trapezoid

from .dataset import SpectralInputError, SpectralSet
from .spec import Band, Region, Window


def window_mask(axis: np.ndarray, window: Window) -> np.ndarray:
    """Channels with ``low <= x <= high``."""
    axis = np.asarray(axis, dtype=float)
    return (axis >= window[0]) & (axis <= window[1])


def analysis_mask(axis: np.ndarray, value_range: Window | None, exclude: Sequence[Window] = ()) -> np.ndarray:
    """Channels inside ``value_range`` (whole axis when None) and outside every excluded window."""
    axis = np.asarray(axis, dtype=float)
    mask = np.ones(axis.size, dtype=bool) if value_range is None else window_mask(axis, value_range)
    if value_range is not None and (value_range[0] < axis[0] or value_range[1] > axis[-1]):
        raise SpectralInputError("range_outside_axis", f"range {value_range} is outside the axis {axis[0]:g}–{axis[-1]:g}")
    for window in exclude:
        mask &= ~window_mask(axis, window)
    if mask.sum() < 2:
        raise SpectralInputError("empty_range", "fewer than two channels remain after range and exclusions")
    return mask


def area_column(name: str, unit: str) -> str:
    return f"{name}_area_counts_{unit}"


def band_area(axis: np.ndarray, values: np.ndarray, band: Band) -> np.ndarray:
    """Area (counts × axis unit) of each spectrum above the line through the side-window means.

    The baseline joins (mean x, mean y) of the left window and of the right window; the area is the
    trapezoid integral of spectrum − baseline over the center window.
    """
    axis = np.asarray(axis, dtype=float)
    values = np.atleast_2d(np.asarray(values, dtype=float))
    left, right, center = (window_mask(axis, w) for w in (band.left, band.right, band.center))
    if not left.any() or not right.any() or center.sum() < 2:
        raise SpectralInputError(
            "band_outside_axis",
            f"band {band.name!r}: needs ≥1 channel in each side window and ≥2 in the center window on this axis",
        )
    x_left, x_right = axis[left].mean(), axis[right].mean()
    y_left = values[:, left].mean(axis=1, keepdims=True)
    y_right = values[:, right].mean(axis=1, keepdims=True)
    x = axis[center]
    baseline = y_left + (y_right - y_left) * (x - x_left) / (x_right - x_left)
    return trapezoid(values[:, center] - baseline, x, axis=1)


def band_table(data: SpectralSet, bands: Sequence[Band], unit: str, values: np.ndarray | None = None) -> pd.DataFrame:
    """One area column per band, one row per spectrum."""
    values = data.values if values is None else values
    return pd.DataFrame({area_column(b.name, unit): band_area(data.axis, values, b) for b in bands})


def region_mask(data: SpectralSet, region: Region) -> np.ndarray:
    """Spectra whose (map_y, map_x) fall in the region rows and any of its column ranges."""
    grid = data.require_map("regions")
    rows = (grid[:, 0] >= region.rows[0]) & (grid[:, 0] <= region.rows[1])
    cols = np.zeros(len(grid), dtype=bool)
    for lo, hi in region.columns:
        cols |= (grid[:, 1] >= lo) & (grid[:, 1] <= hi)
    mask = rows & cols
    if not mask.any():
        raise SpectralInputError("empty_region", f"region {region} holds no spectra of {data.label!r}")
    return mask


def region_difference_spectrum(data: SpectralSet, first: Region, second: Region) -> np.ndarray:
    """Mean spectrum of ``first`` minus mean spectrum of ``second``."""
    return data.values[region_mask(data, first)].mean(axis=0) - data.values[region_mask(data, second)].mean(axis=0)
