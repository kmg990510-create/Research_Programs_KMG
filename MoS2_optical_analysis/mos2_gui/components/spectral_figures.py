"""Plotly figures of the Spectral Analysis page. No Streamlit import; nothing here computes a result."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go

from fitting.mos2_core.spectral.pca import PCAAnalysis
from fitting.mos2_core.spectral.spec import AnalysisSpec
from fitting.mos2_core.spectral.target import TargetAnalysis
from labkit.plot_theme import (
    AUX,
    CATEGORICAL,
    DATA,
    DIVERGING,
    LINE_AUX,
    LINE_DATA,
    MARKER_RAW,
    OUTLINE_THIN,
    SEQUENTIAL,
    SURFACE,
    apply_paper_layout,
    axis_label,
    colorbar_style,
)

_AXIS_NAMES = {"cm-1": "Raman shift", "eV": "Energy"}


def axis_title(unit: str) -> str:
    return axis_label(_AXIS_NAMES.get(unit, "Axis"), unit.replace("cm-1", "cm^-1"))


def _marks(fig: go.Figure, spec: AnalysisSpec) -> None:
    for band in spec.bands:
        fig.add_vrect(x0=band.center[0], x1=band.center[1], fillcolor=AUX, opacity=0.15, line_width=0)
    for x in spec.guides:
        fig.add_vline(x=x, line_color=AUX, line_width=LINE_AUX, line_dash="dash")


def loadings_figure(analysis: PCAAnalysis, spec: AnalysisSpec, unit: str, components: list[int]) -> go.Figure:
    result = analysis.result
    fig = go.Figure()
    for i, k in enumerate(components):
        fig.add_trace(go.Scatter(
            x=result.axis, y=result.loadings[:, k - 1], mode="lines",
            name=f"PC{k} ({100 * result.explained[k - 1]:.1f}%)",
            line={"color": CATEGORICAL[i % len(CATEGORICAL)], "width": LINE_DATA},
        ))
    fig.add_hline(y=0, line_color=AUX, line_width=LINE_AUX)
    _marks(fig, spec)
    fig.update_layout(xaxis_title=axis_title(unit), yaxis_title="Loading (a.u.)")
    return apply_paper_layout(fig)


def explained_figure(analysis: PCAAnalysis) -> go.Figure:
    explained = analysis.result.explained
    fig = go.Figure(go.Bar(x=[f"PC{i + 1}" for i in range(len(explained))], y=100 * explained, marker_color=DATA))
    fig.update_layout(xaxis_title="Component", yaxis_title="Explained variance (%)")
    return apply_paper_layout(fig)


def map_figure(grid: np.ndarray, title: str, diverging: bool) -> go.Figure:
    limit = float(np.nanmax(np.abs(grid))) if diverging and np.isfinite(grid).any() else None
    fig = go.Figure(go.Heatmap(
        z=grid, x=np.arange(1, grid.shape[1] + 1), y=np.arange(1, grid.shape[0] + 1),
        colorscale=DIVERGING if diverging else SEQUENTIAL,
        zmin=-limit if limit else None, zmax=limit if limit else None,
        colorbar=colorbar_style(14, title),
    ))
    fig.update_layout(xaxis_title="map_x (point)", yaxis_title="map_y (point)")
    fig.update_yaxes(autorange="reversed", scaleanchor="x", scaleratio=1)
    return apply_paper_layout(fig)


def score_figure(analysis: PCAAnalysis, component: int) -> go.Figure:
    scores = analysis.result.scores[:, component - 1]
    data = analysis.data
    if data.is_map:
        return map_figure(data.to_grid(scores), f"PC{component} score", diverging=True)
    fig = go.Figure(go.Scatter(
        x=list(data.spectrum_ids), y=scores, mode="markers",
        marker={"color": DATA, "size": MARKER_RAW, "line": {"color": SURFACE, "width": OUTLINE_THIN}},
    ))
    fig.update_layout(xaxis_title="Spectrum", yaxis_title=f"PC{component} score (counts)")
    return apply_paper_layout(fig)


def value_figure(analysis: TargetAnalysis, column: str) -> go.Figure:
    values = analysis.table[column].to_numpy(dtype=float)
    data = analysis.data
    if data.is_map:
        return map_figure(data.to_grid(values), column, diverging=False)
    fig = go.Figure(go.Scatter(x=list(data.spectrum_ids), y=values, mode="markers",
                               marker={"color": DATA, "size": MARKER_RAW}))
    fig.update_layout(xaxis_title="Spectrum", yaxis_title=column)
    return apply_paper_layout(fig)


def pair_figure(analysis: TargetAnalysis, row: pd.Series) -> go.Figure:
    fig = go.Figure(go.Scatter(
        x=analysis.blocks[row["x"]], y=analysis.blocks[row["y"]], mode="markers",
        marker={"color": DATA, "size": MARKER_RAW, "line": {"color": SURFACE, "width": OUTLINE_THIN}},
    ))
    fig.update_layout(
        xaxis_title=f"{row['x']} (residual)", yaxis_title=f"{row['y']} (residual)",
        title=f"partial r = {row['partial_r']:.3f}, p = {row['p']:.2g}, n = {row['n_units']} ({row['unit']})",
    )
    return apply_paper_layout(fig)


def region_figure(analysis: TargetAnalysis, spec: AnalysisSpec, unit: str) -> go.Figure:
    frame = analysis.region_spectra
    fig = go.Figure()
    for i, name in enumerate(frame.columns[1:]):
        fig.add_trace(go.Scatter(x=frame.iloc[:, 0], y=frame[name], mode="lines", name=name,
                                 line={"color": CATEGORICAL[i % len(CATEGORICAL)], "width": LINE_DATA}))
    _marks(fig, spec)
    fig.update_layout(xaxis_title=axis_title(unit), yaxis_title=axis_label("Intensity", "counts"))
    return apply_paper_layout(fig)
