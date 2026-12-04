"""Page for PCA and band / template analysis of the raw spectra embedded in fit reports."""

from __future__ import annotations

import sys
from pathlib import Path

import streamlit as st

BOOTSTRAP_ROOT = Path(__file__).resolve().parents[2]
if str(BOOTSTRAP_ROOT) not in sys.path:
    sys.path.append(str(BOOTSTRAP_ROOT))

from fitting.mos2_core.core.runtime_paths import runtime_project_root  # noqa: E402

ROOT = runtime_project_root(__file__, 2)
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from labkit.chrome import panel_title  # noqa: E402
from mos2_gui.components import spectral_panel as panel  # noqa: E402
from mos2_gui.components.chrome import render_mos2_chrome  # noqa: E402
from mos2_gui.components.figure_sizes import figure_settings_popover  # noqa: E402
from mos2_gui.components.report_loader import list_report_json_files  # noqa: E402

render_mos2_chrome("Compare", "Spectral Analysis · MoS2 Optical Analysis", compare_sub="Spectral")

h_left, h_right = st.columns([4, 1], vertical_alignment="bottom")
h_left.header("Spectral Analysis")
h_left.caption("PCA and band / template analysis of the raw spectra in each report. Each report gets its own PCA.")
figure_settings_popover(["spectral_line", "spectral_map"], container=h_right)

reports = {panel.report_label(p): p for p in list_report_json_files()}
if not reports:
    st.info("No fit reports found. Run an analysis first (Run stage).")
    st.stop()

with st.container(border=True):
    panel_title("Inputs")
    selected = st.multiselect("Reports (same modality)", list(reports), default=list(reports)[:1], key="spectral_reports")
    uploaded = st.file_uploader("Load spec YAML (optional)", type=["yaml", "yml"], key="spectral_spec_file")
    spec_text = st.text_area(
        "Analysis spec (YAML)",
        value=uploaded.getvalue().decode("utf-8") if uploaded else panel.SPEC_TEMPLATE,
        height=280,
        key=f"spectral_spec_text_{uploaded.file_id if uploaded else 'template'}",
    )
    c_pca, c_target, c_run = st.columns([1, 1, 1], vertical_alignment="bottom")
    do_pca = c_pca.toggle("PCA", value=True, key="spectral_do_pca")
    do_target = c_target.toggle("Bands / templates", value=True, key="spectral_do_target")
    if c_run.button("Run", type="primary", disabled=not selected, key="spectral_run"):
        run = panel.run_from_inputs({label: reports[label] for label in selected}, spec_text, do_pca, do_target)
        if run is not None:
            st.session_state[panel.RESULT_KEY] = run

run = st.session_state.get(panel.RESULT_KEY)
if run is None:
    st.info("Choose reports, write the spec, and press Run.")
    st.stop()

if list(run.sets) != list(selected):
    st.caption("Results below are from the last Run.")
for warning in run.warnings:
    st.warning(warning)

labels = list(run.sets)
for tab, label in zip(st.tabs(labels), labels):
    with tab:
        data = run.sets[label]
        shape = f"{data.map_shape[0]} x {data.map_shape[1]} map" if data.is_map else "not a map"
        st.caption(f"{data.n_spectra} spectra · {data.modality} · {shape}")
        if label in run.pca:
            panel.render_pca(run, label)
        if label in run.target:
            panel.render_target(run, label)

panel.render_comparison(run)
panel.render_export(run)
