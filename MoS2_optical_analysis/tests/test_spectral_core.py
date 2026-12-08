"""Synthetic tests of the shared spectral analysis (data model, spec, bands, PCA, statistics, target)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from fitting.mos2_core.io import load_pipeline_config
from fitting.mos2_core.spectral import (
    AnalysisSpec, SpectralInputError, SpectralSet, load_spectral_settings, run_pca, run_target,
)
from fitting.mos2_core.spectral.bands import band_area, window_mask
from fitting.mos2_core.spectral.pca import spectral_pca
from fitting.mos2_core.spectral.spatial import block_means, spatial_despike
from fitting.mos2_core.spectral.spec import Band, SpecError, Template
from fitting.mos2_core.spectral.stats import neighbor_shift_null, partial_r_test, robust_z
from fitting.mos2_core.spectral.target import (
    ledoit_wolf_covariance, lorentzian_template, matched_filter_scores, ppca_covariance, template_amplitude,
)

CONFIG_DIR = Path(__file__).resolve().parents[1] / "fitting" / "mos2_raman" / "config"


@pytest.fixture(scope="module")
def settings():
    return load_spectral_settings(load_pipeline_config(CONFIG_DIR))


def _lorentz(x, center, fwhm):
    half = fwhm / 2
    return half**2 / ((x - center) ** 2 + half**2)


def _map(ny=12, nx=12, seed=1, signal=None):
    """Map with a sloped background, a broad host peak, and an optional per-pixel weak band at 600."""
    rng = np.random.default_rng(seed)
    axis = np.linspace(400.0, 800.0, 401)
    n = ny * nx
    host = rng.normal(1.0, 0.1, n)
    weak = rng.normal(0.0, 1.0, n) if signal is None else signal
    values = (
        100 + 0.05 * axis[None, :]
        + 500 * host[:, None] * _lorentz(axis, 500, 20)[None, :]
        + 20 * weak[:, None] * _lorentz(axis, 600, 8)[None, :]
        + rng.normal(0, 1.0, (n, axis.size))
    )
    yy, xx = np.meshgrid(np.arange(1, ny + 1), np.arange(1, nx + 1), indexing="ij")
    grid = np.column_stack([yy.ravel(), xx.ravel()])
    extra = pd.DataFrame({"host": host})
    return SpectralSet(axis, values, [f"s{i}" for i in range(n)], "raman", "synthetic", grid, extra), host, weak


# --- data model ----------------------------------------------------------------------------------
def test_set_rejects_bad_input():
    axis = np.array([1.0, 2.0, 3.0])
    with pytest.raises(SpectralInputError, match="axis_not_increasing"):
        SpectralSet(axis[::-1], np.ones((1, 3)), ["a"], "raman")
    with pytest.raises(SpectralInputError, match="non_finite_values"):
        SpectralSet(axis, np.array([[1, np.nan, 1]]), ["a"], "raman")
    with pytest.raises(SpectralInputError, match="incomplete_grid"):
        SpectralSet(axis, np.ones((3, 3)), ["a", "b", "c"], "raman", grid=np.array([[1, 1], [1, 2], [2, 1]]))
    with pytest.raises(SpectralInputError, match="duplicate_coordinates"):
        SpectralSet(axis, np.ones((2, 3)), ["a", "b"], "raman", grid=np.array([[1, 1], [1, 1]]))


def test_from_report_rows_orders_row_major_and_checks_axis():
    rows = [
        {"spectrum_id": "b", "raw_x": [1, 2, 3], "raw_y": [2, 2, 2], "map_y": 1, "map_x": 2, "modality": "raman", "fit": 2.0},
        {"spectrum_id": "a", "raw_x": [1, 2, 3], "raw_y": [1, 1, 1], "map_y": 1, "map_x": 1, "modality": "raman", "fit": 1.0},
    ]
    data = SpectralSet.from_report_rows(rows, "t")
    assert data.spectrum_ids == ("a", "b") and data.map_shape == (1, 2)
    assert data.extra_column("fit").tolist() == [1.0, 2.0]
    rows[1]["raw_x"] = [1, 2, 4]
    with pytest.raises(SpectralInputError, match="axis_mismatch"):
        SpectralSet.from_report_rows(rows, "t")
    del rows[0]["map_x"]
    rows[1]["raw_x"] = [1, 2, 3]
    with pytest.raises(SpectralInputError, match="partial_coordinates"):
        SpectralSet.from_report_rows(rows, "t")


def test_non_map_set_refuses_spatial_steps(settings):
    data = SpectralSet(np.linspace(0, 1, 50), np.random.default_rng(0).normal(size=(5, 50)), list("abcde"), "raman")
    with pytest.raises(SpectralInputError, match="not_a_map"):
        run_pca(data, AnalysisSpec(despike=True), settings)


# --- spec ----------------------------------------------------------------------------------------
def test_spec_is_strict():
    with pytest.raises(SpecError, match="unknown key"):
        AnalysisSpec.from_mapping({"rnage": [1, 2]})
    with pytest.raises(SpecError, match="ordered"):
        AnalysisSpec.from_mapping({"bands": {"x": [[10, 20], [15, 25], [30, 40]]}})
    with pytest.raises(SpecError, match="detector"):
        AnalysisSpec.from_mapping({"detectors": ["XYZ"]})
    spec = AnalysisSpec.from_mapping({"range": [1, 5], "bands": {"x": [[1, 2], [4, 5], [2.5, 3.5]]}, "pairs": [["x", "y"]]})
    assert AnalysisSpec.from_mapping(spec.to_mapping()) == spec


# --- bands ---------------------------------------------------------------------------------------
def test_windows_are_closed():
    axis = np.array([1.0, 2.0, 3.0])
    assert window_mask(axis, (1.0, 3.0)).tolist() == [True, True, True]


def test_band_area_of_triangle_above_slope():
    axis = np.linspace(0, 10, 101)
    peak = np.clip(1 - np.abs(axis - 5), 0, None)
    spectrum = 3 + 0.5 * axis + peak
    area = band_area(axis, spectrum[None], Band("p", (0, 2), (8, 10), (3, 7)))
    assert area[0] == pytest.approx(1.0, abs=1e-6)


# --- PCA -----------------------------------------------------------------------------------------
def test_pca_sign_rule_and_reconstruction():
    rng = np.random.default_rng(3)
    matrix = rng.normal(size=(30, 20)) + np.linspace(0, 1, 20)
    result = spectral_pca(matrix, 20)
    assert (result.loadings.sum(axis=0) > 0).all()
    assert np.allclose(result.mean_spectrum + result.scores @ result.loadings.T, matrix)
    flipped = spectral_pca(-matrix + 2 * matrix.mean(axis=0), 3)
    assert (flipped.loadings.sum(axis=0) > 0).all()


def test_pca_finds_weak_band_in_noise_units(settings):
    data, _, _ = _map()
    spec = AnalysisSpec.from_mapping({
        "range": [450, 750], "n_components": 3,
        "bands": {"weak": [[575, 585], [615, 625], [596, 604]], "empty": [[655, 665], [695, 705], [676, 684]]},
        "noise_window": [640, 720],
    })
    analysis = run_pca(data, spec, settings)
    sigma = analysis.band_sigma.pivot(index="component", columns="band", values="loading_sigma")
    assert sigma["weak"].abs().max() > 10
    assert sigma["empty"].abs().max() < 5
    assert len(analysis.band_sigma) == 3 * 2  # every component × band in one pass


def test_pca_null_needs_map_and_bands(settings):
    data, _, _ = _map(ny=9, nx=9)
    with pytest.raises(SpecError, match="needs bands"):
        run_pca(data, AnalysisSpec(pca_null=True), settings)
    spec = AnalysisSpec.from_mapping({
        "range": [450, 750], "n_components": 2, "smoothing_width": 3, "pca_null": True,
        "bands": {"weak": [[575, 585], [615, 625], [596, 604]]}, "noise_window": [640, 720],
    })
    null = run_pca(data, spec, replace(settings, null_shuffles=3)).null
    assert list(null.band) == ["weak"] and null.shuffles.iloc[0] == 3
    assert 0 < null.null_tail.iloc[0] <= 1


def _two_band_map(ny=12, nx=12, seed=4):
    """Per-pixel weak bands at 600 and 650 that move together, and an independent one at 700."""
    rng = np.random.default_rng(seed)
    axis = np.linspace(400.0, 800.0, 401)
    n = ny * nx
    shared = rng.normal(0.0, 1.0, n)
    other = rng.normal(0.0, 1.0, n)
    values = (100 + 0.05 * axis[None, :]
              + 30 * shared[:, None] * (_lorentz(axis, 600, 8) + _lorentz(axis, 650, 8))[None, :]
              + 10 * other[:, None] * _lorentz(axis, 700, 8)[None, :]
              + rng.normal(0, 0.5, (n, axis.size)))
    yy, xx = np.meshgrid(np.arange(1, ny + 1), np.arange(1, nx + 1), indexing="ij")
    return SpectralSet(axis, values, [f"s{i}" for i in range(n)], "raman", "synthetic",
                       np.column_stack([yy.ravel(), xx.ravel()]))


_SET_SPEC = {
    "range": [450, 780], "n_components": 3, "noise_window": [740, 780],
    "bands": {"a": [[575, 585], [615, 625], [596, 604]], "b": [[625, 635], [665, 675], [646, 654]],
              "c": [[680, 688], [712, 720], [696, 704]]},
    "sets": {"ab": ["a", "b"], "c": ["c"]},
}


def test_set_signal_is_score_times_height_and_sign_invariant(settings):
    from fitting.mos2_core.spectral.pca import PCAResult, band_signal, loading_heights, set_signal

    analysis = run_pca(_two_band_map(), AnalysisSpec.from_mapping(_SET_SPEC), settings)
    result, sigma = analysis.result, analysis.band_sigma
    expected = np.mean([result.scores[:, 0] * sigma[(sigma.component == 1) & (sigma.band == b)].loading_height.iloc[0]
                        for b in ("a", "b")], axis=0)
    assert np.allclose(set_signal(result, sigma, 1, ["a", "b"]), expected)
    assert np.allclose(band_signal(result, sigma, 1, "a"), result.scores[:, 0] * sigma.loading_height.iloc[0])
    flipped = PCAResult(result.axis, result.mean_spectrum, -result.loadings, -result.scores, result.explained)
    flipped_sigma = sigma.assign(loading_height=-sigma.loading_height, loading_sigma=-sigma.loading_sigma)
    for k in (1, 2, 3):
        assert np.allclose(set_signal(flipped, flipped_sigma, k, ["a", "b"]), set_signal(result, sigma, k, ["a", "b"]))
    # units: counts. PC1 carries the shared pair, so its signal in band a is the band's own height above the
    # side-window line in each spectrum (counts), minus the mean spectrum's height
    data = analysis.data
    direct = loading_heights(data.axis, data.values.T, (AnalysisSpec.from_mapping(_SET_SPEC).band("a"),))[0]
    slope = np.polyfit(direct - direct.mean(), set_signal(result, sigma, 1, ["a"]), 1)[0]
    assert slope == pytest.approx(1.0, abs=0.05)


def test_pca_sets_orient_each_component_by_its_dominant_set(settings):
    from fitting.mos2_core.spectral.pca import orient_by_sets

    data = _two_band_map()
    plain = run_pca(data, AnalysisSpec.from_mapping(_SET_SPEC), settings)
    analysis = run_pca(data, AnalysisSpec.from_mapping({**_SET_SPEC, "pca_sets": True}), settings)
    orientation = analysis.orientation.set_index("component")
    sigma = analysis.band_sigma.pivot(index="component", columns="band", values="loading_sigma")
    for k in (1, 2, 3):
        means = {"ab": sigma.loc[k, ["a", "b"]].mean(), "c": sigma.loc[k, "c"]}
        dominant = max(means, key=lambda n: abs(means[n]))
        assert orientation.loc[k, "dominant_set"] == dominant and means[dominant] > 0
        assert orientation.loc[k, "dominant_mean_sigma"] == pytest.approx(means[dominant])
    assert orientation.loc[1, "dominant_set"] == "ab"  # the strong shared pair drives PC1
    # flipping a component flips loading, scores, heights and σ together; explained variance does not change
    sign = np.where(orientation.flipped.to_numpy(), -1.0, 1.0)
    assert np.allclose(analysis.result.loadings, plain.result.loadings * sign)
    assert np.allclose(analysis.result.scores, plain.result.scores * sign)
    assert np.allclose(analysis.result.explained, plain.result.explained)
    # the set signal is the same whichever way the components point
    assert np.allclose(analysis.set_signal["PC1_ab"],
                       np.mean([plain.result.scores[:, 0] * plain.band_sigma.query("component == 1 and band == @b").loading_height.iloc[0]
                                for b in ("a", "b")], axis=0))
    assert list(analysis.set_signal.columns) == [f"PC{k}_{n}" for k in (1, 2, 3) for n in ("ab", "c")]
    # a forced flip of the input gives the same orientation
    again, _, table = orient_by_sets(
        replace(plain.result, loadings=-plain.result.loadings, scores=-plain.result.scores),
        plain.band_sigma.assign(loading_height=-plain.band_sigma.loading_height, loading_sigma=-plain.band_sigma.loading_sigma),
        AnalysisSpec.from_mapping(_SET_SPEC).sets)
    assert np.allclose(again.loadings, analysis.result.loadings)
    assert list(table.dominant_set) == list(orientation.dominant_set)


def test_pca_sets_needs_band_members(settings):
    data = _two_band_map(ny=6, nx=6)
    with pytest.raises(SpecError, match="needs bands and sets"):
        run_pca(data, AnalysisSpec.from_mapping({**_SET_SPEC, "sets": {}, "pca_sets": True}), settings)
    with pytest.raises(SpecError, match="not in the PCA bands"):
        run_pca(data, AnalysisSpec.from_mapping({**_SET_SPEC, "sets": {"x": ["a", "tmpl"]}, "pca_sets": True}), settings)


# --- spatial / stats -----------------------------------------------------------------------------
def test_block_means_keep_complete_blocks_only():
    grid = np.arange(7 * 7, dtype=float).reshape(7, 7)
    grid[0, 0] = np.nan
    index, means = block_means(grid, 3)
    assert len(index) == 3 and [0, 0] not in index.tolist()


def test_spatial_despike_replaces_a_spike_only():
    rng = np.random.default_rng(0)
    cube = rng.normal(100, 1, (8, 8, 5))
    cube[4, 4, 2] += 200
    cleaned, replaced = spatial_despike(cube, 3, 8.0, 1.4826)
    assert replaced.sum() == 1 and replaced[4, 4, 2]
    assert cleaned[4, 4, 2] < 110


def test_partial_r_dof_includes_covariates():
    rng = np.random.default_rng(0)
    x = rng.normal(size=50)
    r, p, dof = partial_r_test(x, x + rng.normal(size=50), 2)
    assert dof == 46 and r > 0.5 and p < 1e-3


def test_neighbor_shift_null_detects_spatial_coupling():
    rng = np.random.default_rng(0)
    yy, xx = np.mgrid[0:16, 0:16]
    field = np.sin(yy / 3) + np.cos(xx / 4)
    observed, tail, shifts = neighbor_shift_null(field + rng.normal(0, 0.1, field.shape), field, 0.25, 4)
    assert observed > 0 and tail < 0.05 and shifts > 0


def test_robust_z():
    out = robust_z(np.full(20, 5.0), np.array([0.0, 1.0, -1.0, 0.5, -0.5]), 1.4826)
    assert out["delta"] == 5.0 and out["z_vs_reference"] > 5


# --- target --------------------------------------------------------------------------------------
def test_template_amplitude_recovers_scale():
    axis = np.linspace(400, 800, 401)
    template = Template("t", (600.0,), (8.0,), (1.0,))
    spectra = np.array([a * _lorentz(axis, 600, 8) + 50.0 for a in (0.0, 1.0, 3.0)])
    amp = template_amplitude(axis, spectra, template, 90.0, (450, 750))
    assert amp == pytest.approx([0.0, 1.0, 3.0], abs=1e-9)  # running median commutes with scale + offset


def test_ledoit_wolf_matches_reference_formula():
    rng = np.random.default_rng(0)
    x = rng.normal(size=(40, 6))
    cov, shrink = ledoit_wolf_covariance(x)
    assert 0 <= shrink <= 1 and np.allclose(cov, cov.T)
    sklearn = pytest.importorskip("sklearn.covariance")
    reference = sklearn.LedoitWolf().fit(x)
    assert shrink == pytest.approx(reference.shrinkage_, rel=1e-9)
    assert np.allclose(cov, reference.covariance_)


def test_matched_filters_rank_true_signal(settings):
    data, _, weak = _map(seed=4)
    axis = data.axis
    template = lorentzian_template(axis, Template("t", (600.0,), (8.0,), (1.0,)))
    cov = ppca_covariance(data.values, 5)
    scores = matched_filter_scores(axis, data.values, template, ("AMF", "ACE", "OSP"), cov, 3)
    for name, score in scores.items():
        assert np.corrcoef(score, weak)[0, 1] > 0.8, name


def test_run_target_tables_and_pairs(settings):
    data, host, weak = _map(seed=5)
    spec = AnalysisSpec.from_mapping({
        "range": [450, 750],
        "bands": {"weak": [[575, 585], [615, 625], [592, 608]], "host": [[440, 450], [550, 560], [480, 520]]},
        "templates": {"t600": {"centers": [600], "fwhms": [8], "weights": [1]}},
        "decoy_shifts": [-120], "detectors": ["AMF", "OSP"],
        "covariates": ["log:host"], "pairs": [["weak", "t600"]],
        "regions": {"top": {"rows": [1, 6], "columns": [1, 12]}},
    })
    out = run_target(data, spec, settings)
    assert {"weak_area_counts_cm-1", "t600_amplitude", "t600 decoy -120_amplitude", "t600_AMF", "t600_OSP",
            "covariate_log:host"} <= set(out.table.columns)
    assert np.corrcoef(out.table["t600_amplitude"], weak)[0, 1] > 0.9
    assert abs(np.corrcoef(out.table["t600 decoy -120_amplitude"], weak)[0, 1]) < 0.5
    assert out.pairs.unit.iloc[0] == "3x3 block" and out.pairs.n_units.iloc[0] == 16
    assert out.pairs.partial_r.iloc[0] > 0.8
    assert list(out.region_spectra.columns) == ["axis_cm-1", "top"]


def test_target_blocked_for_pl(settings):
    data, _, _ = _map(ny=4, nx=4)
    pl = data.replace(modality="pl")
    spec = AnalysisSpec.from_mapping({"templates": {"t": {"centers": [600], "fwhms": [8], "weights": [1]}}})
    with pytest.raises(SpectralInputError, match="template_unsupported_for_pl"):
        run_target(pl, spec, settings)
    bands_only = AnalysisSpec.from_mapping({"bands": {"weak": [[575, 585], [615, 625], [592, 608]]}})
    assert "weak_area_counts_eV" in run_target(pl, bands_only, settings).table.columns


def test_unknown_pair_name_is_an_error(settings):
    data, _, _ = _map(ny=6, nx=6)
    spec = AnalysisSpec.from_mapping({"bands": {"weak": [[575, 585], [615, 625], [592, 608]]}, "pairs": [["weak", "nope"]]})
    with pytest.raises(SpecError, match="nope"):
        run_target(data, spec, settings)


# --- adjust, covariate source, normalized sets ----------------------------------------------------
def test_adjust_removes_the_covariate_and_keeps_the_mean(settings):
    data, host, weak = _map(seed=7)
    spec = AnalysisSpec.from_mapping({
        "range": [450, 750], "templates": {"t600": {"centers": [600], "fwhms": [8], "weights": [1]}},
        "adjust": {"targets": ["t600"], "by": ["host"]},
    })
    shifted = data.replace(values=data.values + 400 * (host - 1)[:, None] * _lorentz(data.axis, 600, 8)[None, :])
    table = run_target(shifted, spec, settings).table
    assert abs(np.corrcoef(table["t600_amplitude"], host)[0, 1]) > 0.3
    assert abs(np.corrcoef(table["adjusted_t600"], host)[0, 1]) < 1e-6
    assert table["adjusted_t600"].mean() == pytest.approx(table["t600_amplitude"].mean())
    with pytest.raises(SpecError, match="itself"):
        AnalysisSpec.from_mapping({"adjust": {"targets": ["a"], "by": ["a"]}})


def test_covariates_are_read_before_the_row_reference(settings):
    data, _, _ = _map(seed=8)
    bands = {"host": [[440, 450], [550, 560], [480, 520]], "weak": [[575, 585], [615, 625], [592, 608]]}
    raw = run_target(data, AnalysisSpec.from_mapping({"bands": bands}), settings).table
    base = {"bands": bands, "row_reference": [[1, 2], [11, 12]], "covariates": ["host"]}
    default = run_target(data, AnalysisSpec.from_mapping(base), settings)
    after = run_target(data, AnalysisSpec.from_mapping({**base, "covariates_after_row_reference": True}), settings)
    assert np.allclose(default.table["covariate_host"], raw["host_area_counts_cm-1"])
    assert np.allclose(after.table["covariate_host"], after.table["host_area_counts_cm-1"])
    assert not np.allclose(default.table["host_area_counts_cm-1"], raw["host_area_counts_cm-1"])


def test_set_members_weigh_the_same(settings):
    data, _, _ = _map(seed=9)
    spec = AnalysisSpec.from_mapping({
        "bands": {"weak": [[575, 585], [615, 625], [592, 608]], "wide": [[440, 450], [550, 560], [460, 540]]},
        "sets": {"both": ["weak", "wide"]},
    })
    out = run_target(data, spec, settings)
    z = {}
    for name in ("weak", "wide"):
        v = out.table[f"{name}_area_counts_cm-1"].to_numpy()
        z[name] = (v - np.median(v)) / (settings.mad_scale * np.median(np.abs(v - np.median(v))))
    assert np.allclose(out.table["set_both"], (z["weak"] + z["wide"]) / 2)
    assert out.notes["set_scales"]["source"] == "synthetic"


def test_sets_use_the_reference_group_scale(settings):
    from fitting.mos2_core.spectral import run_analysis

    a, _, _ = _map(seed=10)
    b, _, _ = _map(seed=11)
    spec = AnalysisSpec.from_mapping({
        "bands": {"weak": [[575, 585], [615, 625], [592, 608]]}, "sets": {"s": ["weak"]}, "reference_group": "A",
    })
    run = run_analysis({"B": b, "A": a}, spec, settings, pca=False)
    assert list(run.target) == ["B", "A"]
    assert run.target["B"].notes["set_scales"] == run.target["A"].notes["set_scales"] | {"source": "A"}
    assert run.target["A"].table["set_s"].median() == pytest.approx(0.0)
