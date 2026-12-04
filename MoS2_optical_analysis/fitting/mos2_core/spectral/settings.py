"""Method parameters of the spectral analysis, read strictly from the ``spectral`` config section."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Mapping

from ..io import config_access as cfgx

COVARIANCE_MODELS = ("ledoit_wolf", "ppca")


@dataclass(frozen=True)
class SpectralSettings:
    axis_units: Mapping[str, str]
    n_components: int
    detrend_order: int
    despike_width: int
    despike_mad_multiplier: float
    mad_scale: float
    smoothing_width: int
    block_width: int
    null_shuffles: int
    null_seed: int
    min_shift_px: int
    split_quantile: float
    covariance: str
    ppca_components: int
    osp_polynomial_order: int
    raman_highpass_width: float

    def axis_unit(self, modality: str) -> str:
        if modality not in self.axis_units:
            raise cfgx.ConfigKeyError(f"config.yaml: missing required key 'spectral.axis_units.{modality}'")
        return self.axis_units[modality]

    def snapshot(self) -> dict[str, Any]:
        out = asdict(self)
        out["axis_units"] = dict(self.axis_units)
        return out


def load_spectral_settings(config: Mapping[str, Any]) -> SpectralSettings:
    """Read every ``spectral.*`` key once. A missing or mistyped key raises ``ConfigKeyError``."""
    root = cfgx.section(config, "spectral", "")
    units = cfgx.section(root, "axis_units", "spectral")
    pca = cfgx.section(root, "pca", "spectral")
    noise = cfgx.section(root, "noise", "spectral")
    despike = cfgx.section(root, "despike", "spectral")
    robust = cfgx.section(root, "robust", "spectral")
    spatial = cfgx.section(root, "spatial", "spectral")
    null = cfgx.section(root, "null_test", "spectral")
    target = cfgx.section(root, "target", "spectral")
    settings = SpectralSettings(
        axis_units={key: cfgx.text(units, key, "spectral.axis_units") for key in ("raman", "pl")},
        n_components=cfgx.integer(pca, "n_components", "spectral.pca"),
        detrend_order=cfgx.integer(noise, "detrend_order", "spectral.noise"),
        despike_width=cfgx.integer(despike, "spatial_width", "spectral.despike"),
        despike_mad_multiplier=cfgx.number(despike, "mad_multiplier", "spectral.despike"),
        mad_scale=cfgx.number(robust, "mad_scale", "spectral.robust"),
        smoothing_width=cfgx.integer(spatial, "smoothing_width", "spectral.spatial"),
        block_width=cfgx.integer(spatial, "block_width", "spectral.spatial"),
        null_shuffles=cfgx.integer(null, "shuffles", "spectral.null_test"),
        null_seed=cfgx.integer(null, "seed", "spectral.null_test"),
        min_shift_px=cfgx.integer(null, "min_shift_px", "spectral.null_test"),
        split_quantile=cfgx.number(null, "split_quantile", "spectral.null_test"),
        covariance=cfgx.text(target, "covariance", "spectral.target"),
        ppca_components=cfgx.integer(target, "ppca_components", "spectral.target"),
        osp_polynomial_order=cfgx.integer(target, "osp_polynomial_order", "spectral.target"),
        raman_highpass_width=cfgx.number(target, "raman_highpass_width", "spectral.target"),
    )
    checks = {
        "spectral.pca.n_components": settings.n_components >= 1,
        "spectral.noise.detrend_order": settings.detrend_order >= 0,
        "spectral.despike.spatial_width": settings.despike_width >= 1 and settings.despike_width % 2 == 1,
        "spectral.despike.mad_multiplier": settings.despike_mad_multiplier > 0,
        "spectral.robust.mad_scale": settings.mad_scale > 0,
        "spectral.spatial.smoothing_width": settings.smoothing_width >= 1,
        "spectral.spatial.block_width": settings.block_width >= 1,
        "spectral.null_test.shuffles": settings.null_shuffles >= 1,
        "spectral.null_test.min_shift_px": settings.min_shift_px >= 1,
        "spectral.null_test.split_quantile": 0 < settings.split_quantile < 0.5,
        "spectral.target.covariance": settings.covariance in COVARIANCE_MODELS,
        "spectral.target.ppca_components": settings.ppca_components >= 1,
        "spectral.target.osp_polynomial_order": settings.osp_polynomial_order >= 0,
        "spectral.target.raman_highpass_width": settings.raman_highpass_width > 0,
    }
    bad = [key for key, ok in checks.items() if not ok]
    if bad:
        raise cfgx.ConfigKeyError(f"config.yaml: invalid value for {', '.join(bad)}")
    return settings
