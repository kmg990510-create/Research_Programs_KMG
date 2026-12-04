"""A set of spectra on one shared axis: the single input of the spectral analysis.

The set can be a map (every spectrum has integer ``map_y``/``map_x`` and the grid is complete) or any
other collection (a series, spectra from several spots). Spatial methods require a map and say so.
Input problems are never repaired silently: each one raises ``SpectralInputError`` with a reason code.
The one reordering done on input: a strictly decreasing axis is reversed together with the spectra.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Mapping, Sequence

import numpy as np
import pandas as pd

MODALITIES = ("raman", "pl")


class SpectralInputError(ValueError):
    """Invalid spectral input. ``code`` names the reason (for example ``axis_mismatch``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code


@dataclass(frozen=True, eq=False)
class SpectralSet:
    """Spectra (rows) on one strictly increasing axis.

    ``grid`` holds 1-based ``(map_y, map_x)`` per spectrum when the set is a complete map.
    ``extra`` holds per-spectrum external columns (fit results, calibration) usable as covariates.
    ``sources`` lists the input files, for the SHA-256 record of the output metadata.
    """

    axis: np.ndarray
    values: np.ndarray
    spectrum_ids: tuple[str, ...]
    modality: str
    label: str = ""
    grid: np.ndarray | None = None
    extra: pd.DataFrame | None = None
    sources: tuple[str, ...] = field(default_factory=tuple)

    def __post_init__(self) -> None:
        axis = np.asarray(self.axis, dtype=float)
        values = np.asarray(self.values, dtype=float)
        object.__setattr__(self, "axis", axis)
        object.__setattr__(self, "values", values)
        object.__setattr__(self, "spectrum_ids", tuple(str(i) for i in self.spectrum_ids))
        if self.modality not in MODALITIES:
            raise SpectralInputError("unknown_modality", f"modality must be one of {MODALITIES}, got {self.modality!r}")
        if axis.ndim != 1 or axis.size < 2:
            raise SpectralInputError("axis_too_short", "the axis needs at least two channels")
        if not np.isfinite(axis).all() or not np.all(np.diff(axis) > 0):
            raise SpectralInputError("axis_not_increasing", "the axis must be finite and strictly increasing")
        if values.ndim != 2 or values.shape[1] != axis.size:
            raise SpectralInputError("shape_mismatch", f"values must be (n_spectra, {axis.size}), got {values.shape}")
        if values.shape[0] < 1:
            raise SpectralInputError("empty_set", "the set has no spectra")
        if not np.isfinite(values).all():
            raise SpectralInputError("non_finite_values", "spectra contain NaN or infinite values")
        if len(self.spectrum_ids) != values.shape[0] or len(set(self.spectrum_ids)) != len(self.spectrum_ids):
            raise SpectralInputError("bad_spectrum_ids", "spectrum ids must be unique and one per spectrum")
        if self.grid is not None:
            object.__setattr__(self, "grid", _check_grid(np.asarray(self.grid), values.shape[0]))
        if self.extra is not None:
            if len(self.extra) != values.shape[0]:
                raise SpectralInputError("extra_length", "extra columns must have one row per spectrum")
            object.__setattr__(self, "extra", self.extra.reset_index(drop=True))

    # --- shape -----------------------------------------------------------------------------------
    @property
    def n_spectra(self) -> int:
        return int(self.values.shape[0])

    @property
    def is_map(self) -> bool:
        return self.grid is not None

    @property
    def map_shape(self) -> tuple[int, int]:
        grid = self.require_map("map_shape")
        return int(grid[:, 0].max()), int(grid[:, 1].max())

    def require_map(self, what: str) -> np.ndarray:
        if self.grid is None:
            raise SpectralInputError("not_a_map", f"{what} needs map coordinates (map_y, map_x) for every spectrum")
        return self.grid

    def to_grid(self, values: np.ndarray) -> np.ndarray:
        """Per-spectrum values (n,) or (n, m) → (ny, nx) or (ny, nx, m)."""
        grid = self.require_map("to_grid")
        values = np.asarray(values)
        ny, nx = self.map_shape
        out = np.full((ny, nx) + values.shape[1:], np.nan)
        out[grid[:, 0] - 1, grid[:, 1] - 1] = values
        return out

    def from_grid(self, cube: np.ndarray) -> np.ndarray:
        grid = self.require_map("from_grid")
        return np.asarray(cube)[grid[:, 0] - 1, grid[:, 1] - 1]

    def cube(self) -> np.ndarray:
        return self.to_grid(self.values)

    def replace(self, **changes: Any) -> "SpectralSet":
        fields = {
            "axis": self.axis, "values": self.values, "spectrum_ids": self.spectrum_ids, "modality": self.modality,
            "label": self.label, "grid": self.grid, "extra": self.extra, "sources": self.sources,
        }
        fields.update(changes)
        return SpectralSet(**fields)

    def extra_column(self, name: str) -> np.ndarray:
        if self.extra is None or name not in self.extra.columns:
            raise SpectralInputError("unknown_column", f"extra column {name!r} is not in the set {self.label!r}")
        values = pd.to_numeric(self.extra[name], errors="coerce").to_numpy(dtype=float)
        return values

    # --- constructors ----------------------------------------------------------------------------
    @classmethod
    def from_records(cls, records: Sequence[Any], label: str = "", modality: str | None = None) -> "SpectralSet":
        """Build from ``SpectrumRecord`` objects (``fitting.mos2_core.io.load_raman_txt_directory``)."""
        if not records:
            raise SpectralInputError("empty_set", f"no spectra for {label!r}")
        rows = [
            {"spectrum_id": r.spectrum_id, "x": r.x, "y": r.y, "modality": r.modality, **dict(r.metadata)}
            for r in records
        ]
        for row in rows:
            header = row.get("header") or {}
            if isinstance(header, Mapping) and "LEN_MISMATCH" in header:
                raise SpectralInputError("length_mismatch", f"{row['spectrum_id']}: {header['LEN_MISMATCH']}")
        sources = tuple(str(row["source_file"]) for row in rows if row.get("source_file"))
        return cls._from_rows(rows, label, modality, sources=sources, extra_fields=())

    @classmethod
    def from_report_rows(
        cls, rows: Iterable[Mapping[str, Any]], label: str = "", modality: str | None = None,
        extra_fields: Sequence[str] | None = None,
    ) -> "SpectralSet":
        """Build from the ``spectra`` rows of a fit report (each row embeds ``raw_x``/``raw_y``).

        Numeric scalar fields of the rows become ``extra`` columns (all of them, or ``extra_fields``).
        """
        prepared = []
        for row in rows:
            if not isinstance(row.get("raw_x"), list) or not isinstance(row.get("raw_y"), list):
                raise SpectralInputError("missing_raw_spectrum", f"{row.get('spectrum_id')}: report row has no raw_x/raw_y")
            prepared.append({**row, "x": row["raw_x"], "y": row["raw_y"]})
        if not prepared:
            raise SpectralInputError("empty_set", f"no spectra for {label!r}")
        if extra_fields is None:
            skip = {"x", "y", "raw_x", "raw_y", "map_x", "map_y", "spectrum_id"}
            extra_fields = [
                key for key, value in prepared[0].items()
                if key not in skip and isinstance(value, (int, float)) and not isinstance(value, bool)
            ]
        sources = tuple(sorted({str(r["source_file"]) for r in prepared if r.get("source_file")}))
        return cls._from_rows(prepared, label, modality, sources=sources, extra_fields=tuple(extra_fields))

    @classmethod
    def _from_rows(
        cls, rows: list[dict], label: str, modality: str | None, sources: tuple[str, ...], extra_fields: tuple[str, ...],
    ) -> "SpectralSet":
        modalities = {str(r.get("modality", "")).strip().lower() for r in rows}
        if modality is None:
            if len(modalities) != 1:
                raise SpectralInputError("mixed_modality", f"spectra of {label!r} mix modalities {sorted(modalities)}")
            modality = modalities.pop()
        axis = np.asarray(rows[0]["x"], dtype=float)
        for row in rows[1:]:
            x = np.asarray(row["x"], dtype=float)
            if x.shape != axis.shape or not np.array_equal(x, axis):
                raise SpectralInputError("axis_mismatch", f"{row['spectrum_id']}: axis differs from {rows[0]['spectrum_id']}")
        values = np.asarray([np.asarray(r["y"], dtype=float) for r in rows])
        if values.shape != (len(rows), axis.size):
            raise SpectralInputError("shape_mismatch", f"spectra of {label!r} have different lengths")
        if axis.size > 1 and np.all(np.diff(axis) < 0):  # e.g. PL in eV converted from an increasing nm axis
            axis, values = axis[::-1], values[:, ::-1]
        has_xy = ["map_x" in r and "map_y" in r and r["map_x"] is not None and r["map_y"] is not None for r in rows]
        grid = None
        if all(has_xy):
            grid = np.array([[r["map_y"], r["map_x"]] for r in rows])
        elif any(has_xy):
            raise SpectralInputError("partial_coordinates", f"only some spectra of {label!r} have map coordinates")
        order = np.arange(len(rows))
        if grid is not None:
            grid = _check_grid(grid, len(rows))
            order = np.lexsort((grid[:, 1], grid[:, 0]))  # row-major (map_y, then map_x)
            grid = grid[order]
        extra = None
        if extra_fields:
            extra = pd.DataFrame({key: [rows[i].get(key) for i in order] for key in extra_fields})
        return cls(
            axis=axis, values=values[order], spectrum_ids=tuple(str(rows[i]["spectrum_id"]) for i in order),
            modality=modality, label=label, grid=grid, extra=extra, sources=sources,
        )


def _check_grid(grid: np.ndarray, n: int) -> np.ndarray:
    if grid.shape != (n, 2):
        raise SpectralInputError("bad_coordinates", f"map coordinates must be (n, 2), got {grid.shape}")
    as_float = grid.astype(float)
    if not np.isfinite(as_float).all() or not np.array_equal(as_float, np.round(as_float)):
        raise SpectralInputError("bad_coordinates", "map coordinates must be integers")
    grid = as_float.astype(int)
    if (grid < 1).any():
        raise SpectralInputError("bad_coordinates", "map coordinates are 1-based and must be >= 1")
    if len(np.unique(grid, axis=0)) != n:
        raise SpectralInputError("duplicate_coordinates", "two spectra share the same map coordinates")
    ny, nx = grid.max(axis=0)
    if ny * nx != n:
        raise SpectralInputError("incomplete_grid", f"{n} spectra do not fill the {ny} x {nx} map")
    return grid
