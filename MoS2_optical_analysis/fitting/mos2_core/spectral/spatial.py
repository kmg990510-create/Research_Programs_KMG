"""Spatial helpers for map sets: neighbour means, smoothing, complete blocks."""

from __future__ import annotations

import numpy as np
from scipy.ndimage import convolve, median_filter, uniform_filter

from .dataset import SpectralInputError


def neighbor_mean(grid: np.ndarray) -> np.ndarray:
    """Mean of the available 8 neighbours of each pixel (the pixel itself excluded). NaN pixels are skipped."""
    grid = np.asarray(grid, dtype=float)
    kernel = np.ones((3, 3))
    kernel[1, 1] = 0
    valid = np.isfinite(grid)
    total = convolve(np.where(valid, grid, 0.0), kernel, mode="constant")
    count = convolve(valid.astype(float), kernel, mode="constant")
    out = np.full(grid.shape, np.nan)
    np.divide(total, count, out=out, where=count > 0)
    return out


def smooth_cube(cube: np.ndarray, width: int) -> np.ndarray:
    """Moving average of width × width pixels per channel (edges repeat the nearest pixel)."""
    if width <= 1:
        return np.asarray(cube, dtype=float)
    return uniform_filter(np.asarray(cube, dtype=float), size=(width, width, 1), mode="nearest")


def spatial_despike(cube: np.ndarray, width: int, mad_multiplier: float, mad_scale: float) -> tuple[np.ndarray, np.ndarray]:
    """Replace values far above the spatial median of their neighbourhood, per channel.

    A value is replaced by the width × width spatial median when it exceeds that median by more than
    ``mad_multiplier`` × robust σ, where σ = ``mad_scale`` × the channel's median absolute residual.
    Returns the cleaned cube and the boolean mask of replaced values.
    """
    cube = np.asarray(cube, dtype=float)
    median = median_filter(cube, size=(width, width, 1), mode="nearest")
    residual = cube - median
    sigma = mad_scale * np.median(np.abs(residual), axis=(0, 1))
    replace = residual > mad_multiplier * sigma
    return np.where(replace, median, cube), replace


def block_means(grid: np.ndarray, width: int) -> tuple[np.ndarray, np.ndarray]:
    """Means of non-overlapping width × width blocks that are complete (all pixels finite).

    ``grid`` is (ny, nx) or (ny, nx, m). Returns block indices (b, 2) as 0-based (block_y, block_x) and
    the block means (b,) or (b, m). Partial blocks at the right/bottom edge and blocks with a missing
    pixel are left out.
    """
    grid = np.asarray(grid, dtype=float)
    if width < 1:
        raise SpectralInputError("bad_block_width", "block width must be ≥ 1")
    ny, nx = grid.shape[0] // width, grid.shape[1] // width
    if ny == 0 or nx == 0:
        raise SpectralInputError("map_too_small", f"the map is smaller than one {width} × {width} block")
    trimmed = grid[: ny * width, : nx * width]
    blocks = trimmed.reshape((ny, width, nx, width) + grid.shape[2:])
    finite = np.isfinite(blocks).all(axis=(1, 3))
    if finite.ndim > 2:
        finite = finite.all(axis=-1)
    means = blocks.mean(axis=(1, 3))
    index = np.argwhere(finite)
    return index, means[finite]
