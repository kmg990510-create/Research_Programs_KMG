"""Spectral run end to end on synthetic fit reports: CLI, output files, metadata."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import yaml

from fitting.mos2_core.spectral import SpectralInputError, load_input
from fitting.mos2_core.spectral.cli import main


def _report(path: Path, seed: int, modality: str = "raman", shift: float = 0.0) -> Path:
    rng = np.random.default_rng(seed)
    axis = np.linspace(400.0, 800.0, 201)
    rows = []
    for y in range(1, 7):
        for x in range(1, 7):
            weak = rng.normal()
            spectrum = 100 + 30 * (1 + shift + 0.3 * weak) * 16 / ((axis - 600) ** 2 + 16) + rng.normal(0, 0.5, axis.size)
            rows.append({"spectrum_id": f"p{y}_{x}", "map_y": y, "map_x": x, "modality": modality,
                         "raw_x": axis.tolist(), "raw_y": spectrum.tolist(), "e2g_area": float(rng.uniform(1, 2))})
    path.write_text(json.dumps({"spectra": rows}), encoding="utf-8")
    return path


SPEC = {
    "range": [450, 750], "n_components": 3,
    "bands": {"weak": [[570, 580], [620, 630], [592, 608]]}, "noise_window": [650, 740],
    "templates": {"t600": {"centers": [600], "fwhms": [4], "weights": [1]}}, "detectors": ["AMF"],
    "covariates": ["log:e2g_area"], "pairs": [["weak", "t600"]],
    "regions": {"left": {"rows": [1, 6], "columns": [1, 3]}}, "reference_group": "A", "guides": [600],
}


def test_cli_writes_the_output_contract(tmp_path: Path) -> None:
    a, b = _report(tmp_path / "a.json", 1), _report(tmp_path / "b.json", 2, shift=1.0)
    spec = tmp_path / "spec.yaml"
    spec.write_text(yaml.safe_dump(SPEC), encoding="utf-8")
    out = tmp_path / "run"
    assert main(["--spec", str(spec), "--input", f"A={a}", "--input", f"B={b}", "--output-dir", str(out)]) == 0
    for label in ("A", "B"):
        for name in ("pca_loadings", "pca_scores", "pca_explained", "pca_band_sigma", "target_values",
                     "target_pairs", "target_blocks", "region_spectra"):
            assert (out / label / f"{name}.csv").is_file(), (label, name)
    assert (out / "figures" / "A_pca_loadings.png").is_file()
    meta = json.loads((out / "run_metadata.json").read_text(encoding="utf-8"))
    assert meta["spec"]["bands"]["weak"] == [[570.0, 580.0], [620.0, 630.0], [592.0, 608.0]]
    assert meta["settings"]["block_width"] >= 1 and meta["per_set_pca"] is True
    assert meta["inputs"][0]["files"][0]["sha256"] and "commit" in meta["git"]
    comparison = pd.read_csv(out / "group_comparison.csv")
    weak_b = comparison[(comparison.group == "B") & (comparison.column == "weak_area_counts_cm-1")]
    assert weak_b.z_vs_reference.iloc[0] > 3
    with pytest.raises(SpectralInputError, match="output_exists"):
        main(["--spec", str(spec), "--input", f"A={a}", "--output-dir", str(out)])


def test_pca_sets_writes_orientation_and_set_signal(tmp_path: Path) -> None:
    a = _report(tmp_path / "a.json", 3)
    spec = tmp_path / "spec.yaml"
    spec.write_text(yaml.safe_dump({"range": [450, 750], "n_components": 2, "noise_window": [650, 740],
                                    "bands": {"weak": [[570, 580], [620, 630], [592, 608]]},
                                    "sets": {"s": ["weak"]}, "pca_sets": True}), encoding="utf-8")
    out = tmp_path / "run"
    assert main(["--spec", str(spec), "--input", f"A={a}", "--output-dir", str(out), "--no-target", "--no-figures"]) == 0
    orientation = pd.read_csv(out / "A" / "pca_orientation.csv")
    assert list(orientation.columns) == ["component", "dominant_set", "dominant_mean_sigma", "flipped"]
    assert (orientation.dominant_mean_sigma > 0).all()
    signal = pd.read_csv(out / "A" / "pca_set_signal.csv")
    assert list(signal.columns) == ["spectrum_id", "map_y", "map_x", "PC1_s", "PC2_s"] and len(signal) == 36


def test_pl_report_axis_is_put_in_increasing_order(tmp_path: Path) -> None:
    path = _report(tmp_path / "pl.json", 3, modality="pl")
    payload = json.loads(path.read_text(encoding="utf-8"))
    for row in payload["spectra"]:
        row["raw_x"], row["raw_y"] = row["raw_x"][::-1], row["raw_y"][::-1]
    path.write_text(json.dumps(payload), encoding="utf-8")
    data = load_input(path, "pl")
    assert data.modality == "pl" and np.all(np.diff(data.axis) > 0)
    assert data.values[0, 0] == payload["spectra"][0]["raw_y"][-1]
