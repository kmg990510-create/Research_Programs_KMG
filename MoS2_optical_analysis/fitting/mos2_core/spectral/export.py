"""Write a spectral run to a new results folder.

Layout (one folder per run; an existing non-empty folder is refused, never overwritten)::

    <output_dir>/
      run_metadata.json            git commit at run time, spec, settings, inputs with SHA-256, warnings
      group_comparison.csv         robust z of every group against reference_group (when given)
      <label>/pca_loadings.csv     axis + PC1..PCk loadings (sign: positive sum over the PCA channels,
                                   or the dominant set positive with pca_sets)
      <label>/pca_scores.csv       spectrum_id, map_y, map_x, PC1..PCk scores (counts)
      <label>/pca_explained.csv    component, explained_variance_ratio
      <label>/pca_band_sigma.csv   component, band, loading_height, loading_noise, loading_sigma
      <label>/pca_null.csv         pixel-shuffle null per band (when pca_null)
      <label>/pca_orientation.csv  component, dominant_set, dominant_mean_sigma, flipped (when pca_sets)
      <label>/pca_set_signal.csv   spectrum_id, map_y, map_x, PC<k>_<set> set signal in counts (when pca_sets)
      <label>/target_values.csv    per-spectrum band areas, template amplitudes, detector scores, sets
      <label>/target_pairs.csv     partial r per pair; target_blocks.csv the block residuals
      <label>/region_spectra.csv   mean spectrum per region
      figures/<label>_*.png        matplotlib figures

CSV files are UTF-8 with BOM so Excel and Origin read non-ASCII names.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd

from ..core.build_info import collect_git_build_info
from . import figures
from .dataset import SpectralInputError
from .run import SpectralRun, value_columns

METADATA_FILE = "run_metadata.json"
COMPARISON_FILE = "group_comparison.csv"
FIGURES_DIR = "figures"
_ENCODING = "utf-8-sig"
_REPO_DIR = Path(__file__).resolve().parents[3]


def sha256(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_metadata(run: SpectralRun) -> dict:
    git = collect_git_build_info(_REPO_DIR)
    git.pop("built_at", None)
    inputs = []
    for label, data in run.sets.items():
        inputs.append({
            "label": label, "path": run.inputs.get(label), "modality": data.modality, "n_spectra": data.n_spectra,
            "map_shape": list(data.map_shape) if data.is_map else None,
            "axis_first": float(data.axis[0]), "axis_last": float(data.axis[-1]), "channels": int(data.axis.size),
            "files": [{"path": s, "sha256": sha256(s)} for s in data.sources if Path(s).is_file()],
        })
    return {
        "analysis": "spectral_pca_target",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "git": git,
        "per_set_pca": True,
        "spec": run.spec.to_mapping(),
        "settings": run.settings.snapshot(),
        "inputs": inputs,
        "warnings": run.warnings,
        "pca_notes": {label: a.prepared.notes for label, a in run.pca.items()},
        "target_notes": {label: a.notes for label, a in run.target.items()},
    }


def _csv(frame: pd.DataFrame, path: Path) -> None:
    frame.to_csv(path, index=False, encoding=_ENCODING)


def _ids(data) -> pd.DataFrame:
    frame = pd.DataFrame({"spectrum_id": list(data.spectrum_ids)})
    if data.is_map:
        frame["map_y"] = data.grid[:, 0]
        frame["map_x"] = data.grid[:, 1]
    return frame


def write_run(run: SpectralRun, output_dir: str | Path, *, with_figures: bool = True) -> Path:
    out = Path(output_dir)
    if out.exists() and any(out.iterdir()):
        raise SpectralInputError("output_exists", f"{out} already holds files; choose a new run folder")
    out.mkdir(parents=True, exist_ok=True)
    unit_of = run.settings.axis_unit
    for label, analysis in run.pca.items():
        folder = out / label
        folder.mkdir(exist_ok=True)
        result = analysis.result
        names = [f"PC{i + 1}" for i in range(result.n_components)]
        unit = unit_of(analysis.data.modality)
        loadings = pd.DataFrame(result.loadings, columns=names)
        loadings.insert(0, f"axis_{unit}", result.axis)
        _csv(loadings, folder / "pca_loadings.csv")
        _csv(_ids(analysis.data).join(pd.DataFrame(result.scores, columns=names)), folder / "pca_scores.csv")
        _csv(pd.DataFrame({"component": range(1, len(names) + 1), "explained_variance_ratio": result.explained}),
             folder / "pca_explained.csv")
        if not analysis.band_sigma.empty:
            _csv(analysis.band_sigma, folder / "pca_band_sigma.csv")
        if analysis.null is not None:
            _csv(analysis.null, folder / "pca_null.csv")
        if analysis.orientation is not None:
            _csv(analysis.orientation, folder / "pca_orientation.csv")
        if analysis.set_signal is not None:
            _csv(_ids(analysis.data).join(analysis.set_signal), folder / "pca_set_signal.csv")
    for label, analysis in run.target.items():
        folder = out / label
        folder.mkdir(exist_ok=True)
        _csv(analysis.table, folder / "target_values.csv")
        if not analysis.pairs.empty:
            _csv(analysis.pairs, folder / "target_pairs.csv")
            _csv(analysis.blocks, folder / "target_blocks.csv")
        if not analysis.region_spectra.empty:
            _csv(analysis.region_spectra, folder / "region_spectra.csv")
    if not run.comparison.empty:
        _csv(run.comparison, out / COMPARISON_FILE)
    if with_figures:
        _write_figures(run, out / FIGURES_DIR)
    (out / METADATA_FILE).write_text(json.dumps(run_metadata(run), indent=2, ensure_ascii=False), encoding="utf-8")
    return out


def _write_figures(run: SpectralRun, folder: Path) -> None:
    folder.mkdir(exist_ok=True)
    made = []
    for label, analysis in run.pca.items():
        unit = run.settings.axis_unit(analysis.data.modality)
        made += [(f"{label}_pca_loadings", figures.loadings_figure(analysis, run.spec, unit)),
                 (f"{label}_pca_score_maps", figures.score_maps_figure(analysis))]
    for label, analysis in run.target.items():
        unit = run.settings.axis_unit(analysis.data.modality)
        columns = [c for c in value_columns(analysis.table) if not c.startswith("set_")]
        made += [(f"{label}_target_maps", figures.value_maps_figure(analysis, columns)),
                 (f"{label}_target_pairs", figures.pairs_figure(analysis)),
                 (f"{label}_region_spectra", figures.region_spectra_figure(analysis, run.spec, unit))]
    for name, fig in made:
        if fig is not None:
            fig.savefig(folder / f"{name}.png", dpi=200)
            plt.close(fig)
