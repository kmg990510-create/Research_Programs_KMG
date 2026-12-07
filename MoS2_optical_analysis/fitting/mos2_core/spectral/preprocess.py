"""Shared preprocessing before PCA or template amplitudes.

Order: spatial despike (maps, when the spec asks) → row reference subtraction (maps, when the spec
gives columns) → channel selection (range minus exclusions) → spatial smoothing (maps, width > 1).
Every step that needs a map refuses a non-map set by name.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .bands import analysis_mask
from .dataset import SpectralInputError, SpectralSet
from .settings import SpectralSettings
from .spatial import smooth_cube, spatial_despike
from .spec import AnalysisSpec, Window


@dataclass(frozen=True, eq=False)
class Prepared:
    """Spectra after preprocessing. ``full`` keeps every channel; ``matrix`` only the selected ones."""

    data: SpectralSet
    full: np.ndarray
    mask: np.ndarray
    matrix: np.ndarray
    smoothing_width: int
    notes: dict = field(default_factory=dict)
    before_reference: np.ndarray | None = None  # every channel, despiked, before row reference (None: same as full)

    @property
    def unreferenced(self) -> np.ndarray:
        return self.full if self.before_reference is None else self.before_reference

    @property
    def axis(self) -> np.ndarray:
        return self.data.axis[self.mask]


def row_reference_subtract(cube: np.ndarray, left_columns: Window, right_columns: Window) -> np.ndarray:
    """Per map row, subtract a reference spectrum and add back the map median spectrum.

    The reference is the median spectrum of the left columns and of the right columns of that row
    (1-based, inclusive), linearly interpolated across the columns between them. It removes
    row-wise offsets (acquisition drift, a horizontal boundary) while keeping the in-row contrast.
    """
    cube = np.asarray(cube, dtype=float)
    nx = cube.shape[1]
    (l0, l1), (r0, r1) = (int(v) for v in left_columns), (int(v) for v in right_columns)
    if not (1 <= l0 <= l1 < r0 <= r1 <= nx):
        raise SpectralInputError("bad_row_reference", f"row reference columns must satisfy 1 ≤ left < right ≤ {nx}")
    left = np.median(cube[:, l0 - 1 : l1], axis=1)
    right = np.median(cube[:, r0 - 1 : r1], axis=1)
    col = np.arange(1, nx + 1)
    frac = np.clip((col - l1) / (r0 - l1), 0, 1)[None, :, None]
    reference = (1 - frac) * left[:, None, :] + frac * right[:, None, :]
    return cube - reference + np.median(cube.reshape(-1, cube.shape[2]), axis=0)


def prepare(
    data: SpectralSet, spec: AnalysisSpec, settings: SpectralSettings, *, smoothing: bool = True,
) -> Prepared:
    values = data.values
    before_reference = None
    notes: dict = {}
    if spec.despike or spec.row_reference is not None:
        cube = data.cube()
        if spec.despike:
            cube, replaced = spatial_despike(
                cube, settings.despike_width, settings.despike_mad_multiplier, settings.mad_scale,
            )
            notes["despiked_values"] = int(replaced.sum())
        if spec.row_reference is not None:
            before_reference = data.from_grid(cube)
            cube = row_reference_subtract(cube, *spec.row_reference)
            notes["row_reference_columns"] = [list(w) for w in spec.row_reference]
        values = data.from_grid(cube)
    mask = analysis_mask(data.axis, spec.range, spec.exclude)
    width = (spec.smoothing_width or settings.smoothing_width) if smoothing else 1
    matrix = values[:, mask]
    if width > 1:
        matrix = data.from_grid(smooth_cube(data.to_grid(matrix), width))
    notes["channels"] = int(mask.sum())
    return Prepared(data=data, full=values, mask=mask, matrix=matrix, smoothing_width=width, notes=notes,
                    before_reference=before_reference)
