"""Spectral PCA and target-band analysis for any set of Raman or PL spectra.

The package knows no peak names, samples or study windows. Everything a study chooses (analysis range,
excluded ranges, band windows, templates, covariates, regions) comes in through an ``AnalysisSpec``;
method parameters come from the ``spectral`` section of ``config.yaml`` (``SpectralSettings``).

Typical use::

    data = SpectralSet.from_records(records, label="sample A")
    pca = run_pca(data, spec, settings)
    target = run_target(data, spec, settings)
    write_outputs(output_dir, {"sample A": pca}, {"sample A": target}, spec, settings)
"""

from .dataset import SpectralInputError, SpectralSet
from .pca import PCAAnalysis, PCAResult, run_pca, spectral_pca
from .settings import SpectralSettings, load_spectral_settings
from .spec import AnalysisSpec, Band, Template
from .target import TargetAnalysis, run_target

__all__ = [
    "AnalysisSpec",
    "Band",
    "PCAAnalysis",
    "PCAResult",
    "SpectralInputError",
    "SpectralSet",
    "SpectralSettings",
    "TargetAnalysis",
    "Template",
    "load_spectral_settings",
    "run_pca",
    "run_target",
    "spectral_pca",
]
