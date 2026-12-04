"""Spectral PCA and target-band analysis for any set of Raman or PL spectra.

The package knows no peak names, samples or study windows. Everything a study chooses (analysis range,
excluded ranges, band windows, templates, covariates, regions) comes in through an ``AnalysisSpec``;
method parameters come from the ``spectral`` section of ``config.yaml`` (``SpectralSettings``).

Typical use::

    sets = {"A": load_input("A_report.json", "A"), "B": load_input("B_folder", "B")}
    run = run_analysis(sets, spec, settings, inputs)      # in memory, one PCA per set
    export.write_run(run, output_dir)                     # separate step (matplotlib figures)
"""

from .dataset import SpectralInputError, SpectralSet
from .pca import PCAAnalysis, PCAResult, run_pca, spectral_pca
from .settings import SpectralSettings, load_spectral_settings
from .spec import AnalysisSpec, Band, Template
from .run import SpectralRun, load_input, run_analysis
from .target import TargetAnalysis, run_target

__all__ = [
    "AnalysisSpec",
    "Band",
    "PCAAnalysis",
    "PCAResult",
    "SpectralInputError",
    "SpectralSet",
    "SpectralRun",
    "SpectralSettings",
    "TargetAnalysis",
    "Template",
    "load_input",
    "load_spectral_settings",
    "run_analysis",
    "run_pca",
    "run_target",
    "spectral_pca",
]
