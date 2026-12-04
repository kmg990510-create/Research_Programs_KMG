"""Exported figures (matplotlib) of a spectral run, in the shared labkit paper look.

Each function returns a figure; ``export.write_run`` saves them. Nothing here computes a result.
"""

from __future__ import annotations

import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

# ``labkit`` sits next to this program in the repository (inside the program folder in the exe/Docker).
_PROGRAM_ROOT = Path(__file__).resolve().parents[3]
if not (_PROGRAM_ROOT / "labkit").is_dir() and (_PROGRAM_ROOT.parent / "labkit").is_dir():
    if str(_PROGRAM_ROOT.parent) not in sys.path:
        sys.path.append(str(_PROGRAM_ROOT.parent))

import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402

from labkit import plot_theme as theme  # noqa: E402

from .pca import PCAAnalysis  # noqa: E402
from .spec import AnalysisSpec  # noqa: E402
from .target import TargetAnalysis  # noqa: E402

PANEL_W_IN = 6.0
PANEL_H_IN = 2.2
MAP_IN = 2.6


def _style() -> dict:
    return {
        "font.family": "sans-serif",
        "font.sans-serif": [f.strip() for f in theme.FONT_FAMILY.split(",")] + ["DejaVu Sans"],
        "font.size": theme.FONT_SIZE * 0.75,
        "axes.edgecolor": theme.INK, "axes.labelcolor": theme.INK, "text.color": theme.INK,
        "xtick.color": theme.INK, "ytick.color": theme.INK,
        "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
        "figure.facecolor": theme.SURFACE, "axes.facecolor": theme.SURFACE, "axes.grid": False,
    }


_AXIS_NAMES = {"cm-1": "Raman shift", "eV": "Energy"}


def _label(name: str, unit: str = "") -> str:
    return theme.axis_label(name, unit.replace("cm-1", "cm^-1"))


def _axis_title(unit: str) -> str:
    return _label(_AXIS_NAMES.get(unit, "Axis"), unit)


def _cmap(name: str) -> str:
    return name if name in plt.colormaps() else name.lower()


def _marks(ax, spec: AnalysisSpec) -> None:
    for band in spec.bands:
        ax.axvspan(*band.center, color=theme.AUX, alpha=0.15, linewidth=0)
    for x in spec.guides:
        ax.axvline(x, color=theme.AUX, linewidth=theme.LINE_AUX, linestyle="--")


def loadings_figure(analysis: PCAAnalysis, spec: AnalysisSpec, unit: str) -> Figure:
    result = analysis.result
    k = result.n_components
    with plt.rc_context(_style()):
        fig, axes = plt.subplots(k, 1, figsize=(PANEL_W_IN, PANEL_H_IN * k), sharex=True, squeeze=False)
        for i, ax in enumerate(axes[:, 0]):
            ax.plot(result.axis, result.loadings[:, i], color=theme.DATA, linewidth=theme.LINE_DATA)
            ax.axhline(0, color=theme.AUX, linewidth=theme.LINE_AUX)
            _marks(ax, spec)
            ax.set_ylabel(f"PC{i + 1} ({100 * result.explained[i]:.1f}%)")
        axes[-1, 0].set_xlabel(_axis_title(unit))
        fig.suptitle(f"{analysis.data.label}: PCA loadings")
        fig.tight_layout()
    return fig


def score_maps_figure(analysis: PCAAnalysis) -> Figure | None:
    data = analysis.data
    if not data.is_map:
        return None
    k = analysis.result.n_components
    with plt.rc_context(_style()):
        fig, axes = plt.subplots(1, k, figsize=(MAP_IN * k, MAP_IN), squeeze=False)
        for i, ax in enumerate(axes[0]):
            grid = data.to_grid(analysis.result.scores[:, i])
            limit = np.nanmax(np.abs(grid)) or 1.0
            image = ax.imshow(grid, cmap=_cmap(theme.DIVERGING), vmin=-limit, vmax=limit, origin="upper",
                              extent=(0.5, grid.shape[1] + 0.5, grid.shape[0] + 0.5, 0.5))
            ax.set_title(f"PC{i + 1} score")
            ax.set_xlabel("map_x")
            ax.set_ylabel("map_y")
            fig.colorbar(image, ax=ax, shrink=0.8)
        fig.tight_layout()
    return fig


def value_maps_figure(analysis: TargetAnalysis, columns: list[str]) -> Figure | None:
    data = analysis.data
    if not data.is_map or not columns:
        return None
    with plt.rc_context(_style()):
        fig, axes = plt.subplots(1, len(columns), figsize=(MAP_IN * len(columns), MAP_IN), squeeze=False)
        for ax, column in zip(axes[0], columns):
            grid = data.to_grid(analysis.table[column].to_numpy(dtype=float))
            image = ax.imshow(grid, cmap=_cmap(theme.SEQUENTIAL), origin="upper",
                              extent=(0.5, grid.shape[1] + 0.5, grid.shape[0] + 0.5, 0.5))
            ax.set_title(column, fontsize=theme.FONT_SIZE * 0.6)
            ax.set_xlabel("map_x")
            ax.set_ylabel("map_y")
            fig.colorbar(image, ax=ax, shrink=0.8)
        fig.tight_layout()
    return fig


def pairs_figure(analysis: TargetAnalysis) -> Figure | None:
    if analysis.pairs.empty:
        return None
    rows = analysis.pairs.to_dict("records")
    with plt.rc_context(_style()):
        fig, axes = plt.subplots(1, len(rows), figsize=(MAP_IN * 1.3 * len(rows), MAP_IN * 1.2), squeeze=False)
        for ax, row in zip(axes[0], rows):
            ax.scatter(analysis.blocks[row["x"]], analysis.blocks[row["y"]], s=theme.MARKER_RAW**2 / 2,
                       color=theme.DATA, edgecolors=theme.SURFACE, linewidths=theme.OUTLINE_THIN)
            ax.set_xlabel(f"{row['x']} (residual)")
            ax.set_ylabel(f"{row['y']} (residual)")
            ax.set_title(f"r = {row['partial_r']:.2f}, n = {row['n_units']} ({row['unit']})", fontsize=theme.FONT_SIZE * 0.6)
        fig.tight_layout()
    return fig


def region_spectra_figure(analysis: TargetAnalysis, spec: AnalysisSpec, unit: str) -> Figure | None:
    frame = analysis.region_spectra
    if frame.empty:
        return None
    axis = frame.iloc[:, 0].to_numpy()
    with plt.rc_context(_style()):
        fig, ax = plt.subplots(figsize=(PANEL_W_IN, PANEL_H_IN * 1.5))
        colors = theme.categorical_colors(list(frame.columns[1:]))
        for name in frame.columns[1:]:
            ax.plot(axis, frame[name], color=colors[name], linewidth=theme.LINE_DATA, label=name)
        _marks(ax, spec)
        ax.set_xlabel(_axis_title(unit))
        ax.set_ylabel(_label("Intensity", "counts"))
        ax.legend(loc="upper left", frameon=False)
        ax.set_title(f"{analysis.data.label}: region mean spectra")
        fig.tight_layout()
    return fig
