"""Streamlit panels of the Spectral Analysis page: inputs, per-report results, comparison, export."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import streamlit as st
import yaml

from fitting.mos2_core.io import load_pipeline_config
from fitting.mos2_core.spectral import (
    AnalysisSpec, SpectralInputError, SpectralRun, load_input, load_spectral_settings, run_analysis,
)
from fitting.mos2_core.spectral.run import value_columns
from fitting.mos2_core.spectral.spec import SpecError
from labkit.chrome import panel_title
from mos2_gui.components import spectral_figures as figs
from mos2_gui.components.figure_sizes import show
from mos2_gui.components.report_loader import raman_config_dir, results_dir

RESULT_KEY = "spectral_run_result"
SPEC_TEMPLATE = """\
# Analysis spec (YAML). Empty = PCA on the whole axis with the config defaults.
# Windows are closed [low, high] in axis units (Raman cm-1, PL eV). See protocols/spectral_pca_target.md.
# range: [low, high]
# exclude: [[a, b]]
# n_components: 5
# smoothing_width: 1
# bands:
#   name: [[left low, left high], [right low, right high], [center low, center high]]
# noise_window: [low, high]
# templates:
#   name: {centers: [x], fwhms: [w], weights: [1]}
# detectors: [AMF, ACE, OSP]
# adjust: {targets: [template], by: [band, band]}
# sets: {name: [band, band]}
# pca_sets: true   # PCA: dominant set positive, per-spectrum set signal
# pairs: [[band, template]]
# reference_group: <report label>
"""


def report_label(path: Path) -> str:
    return path.name.removesuffix("_fit_report.json")


@st.cache_resource(show_spinner=False)
def _settings():
    return load_spectral_settings(load_pipeline_config(raman_config_dir()))


@st.cache_resource(show_spinner=False, max_entries=16)
def _load(path_str: str, mtime_ns: int, label: str):
    _ = mtime_ns
    return load_input(path_str, label)


def run_from_inputs(paths: dict[str, Path], spec_text: str, pca: bool, target: bool) -> SpectralRun | None:
    """Parse the spec, load the reports and run; show the reason and return None on bad input."""
    try:
        spec = AnalysisSpec.from_mapping(yaml.safe_load(spec_text) or {})
        sets = {label: _load(str(p), p.stat().st_mtime_ns, label) for label, p in paths.items()}
        with st.spinner("Running spectral analysis..."):
            return run_analysis(sets, spec, _settings(), {k: str(v) for k, v in paths.items()}, pca=pca, target=target)
    except yaml.YAMLError as exc:
        st.error(f"Spec is not valid YAML: {exc}")
    except (SpecError, SpectralInputError) as exc:
        st.error(str(exc))
    return None


def render_pca(run: SpectralRun, label: str) -> None:
    analysis = run.pca[label]
    unit = run.settings.axis_unit(analysis.data.modality)
    k = analysis.result.n_components
    with st.container(border=True):
        panel_title("PCA loadings")
        chosen = st.multiselect("Components", list(range(1, k + 1)), default=list(range(1, min(k, 3) + 1)),
                                format_func=lambda c: f"PC{c}", key=f"spectral_pcs_{label}")
        show(figs.loadings_figure(analysis, run.spec, unit, chosen), "spectral_line",
             filename=f"{label}_loadings", key=f"spectral_loadings_{label}")
        left, right = st.columns(2)
        with left:
            show(figs.explained_figure(analysis), "spectral_line", filename=f"{label}_explained",
                 key=f"spectral_explained_{label}")
        with right:
            component = st.selectbox("Score of", list(range(1, k + 1)), format_func=lambda c: f"PC{c}",
                                     key=f"spectral_score_pc_{label}")
            show(figs.score_figure(analysis, component), "spectral_map", filename=f"{label}_PC{component}_score",
                 key=f"spectral_score_{label}")
    if not analysis.band_sigma.empty:
        with st.container(border=True):
            panel_title("Band heights on the loadings (noise units)")
            st.dataframe(analysis.band_sigma.pivot(index="component", columns="band", values="loading_sigma"),
                         use_container_width=True)
            if analysis.null is not None:
                st.caption("Pixel-shuffle null")
                st.dataframe(analysis.null, use_container_width=True, hide_index=True)


def render_target(run: SpectralRun, label: str) -> None:
    analysis = run.target[label]
    unit = run.settings.axis_unit(analysis.data.modality)
    columns = value_columns(analysis.table)
    with st.container(border=True):
        panel_title("Band and template values")
        if columns:
            column = st.selectbox("Value", columns, key=f"spectral_value_{label}")
            show(figs.value_figure(analysis, column), "spectral_map", filename=f"{label}_{column}",
                 key=f"spectral_value_fig_{label}")
        with st.expander("Per-spectrum table", expanded=False):
            st.dataframe(analysis.table, use_container_width=True, hide_index=True)
    if not analysis.pairs.empty:
        with st.container(border=True):
            panel_title("Pairs (covariates regressed out)")
            st.dataframe(analysis.pairs, use_container_width=True, hide_index=True)
            pair = st.selectbox("Pair", list(analysis.pairs.pair), key=f"spectral_pair_{label}")
            row = analysis.pairs[analysis.pairs.pair == pair].iloc[0]
            show(figs.pair_figure(analysis, row), "spectral_line", filename=f"{label}_pair", key=f"spectral_pair_fig_{label}")
    if not analysis.region_spectra.empty:
        with st.container(border=True):
            panel_title("Region mean spectra")
            show(figs.region_figure(analysis, run.spec, unit), "spectral_line", filename=f"{label}_regions",
                 key=f"spectral_regions_{label}")


def render_comparison(run: SpectralRun) -> None:
    if run.comparison.empty:
        return
    with st.container(border=True):
        panel_title(f"Groups against {run.spec.reference_group}")
        table = run.comparison.pivot(index="column", columns="group", values="z_vs_reference")
        st.dataframe(table, use_container_width=True)
        st.caption("Median shift from the reference group in units of its robust σ.")


def render_export(run: SpectralRun) -> None:
    from fitting.mos2_core.spectral.export import write_run  # matplotlib only when exporting

    with st.container(border=True):
        panel_title("Write results")
        default = f"spectral_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        name = st.text_input("Run name (new folder)", value=default, key="spectral_run_name")
        target = results_dir() / "spectral" / name
        st.caption(f"Folder: {target}")
        if st.button("Write results folder", key="spectral_write"):
            try:
                out = write_run(run, target)
            except SpectralInputError as exc:
                st.error(str(exc))
            else:
                st.success(f"Wrote {out}")
