"""What one analysis looks at: the choices a study makes, given as input on every run.

Nothing here has a scientific default. Ranges, excluded ranges, band windows, templates, covariates and
regions are written by the user (GUI inputs or a run YAML) and copied whole into the output metadata.
``AnalysisSpec.from_mapping`` rejects unknown keys and malformed windows instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping

Window = tuple[float, float]

DETECTORS = ("AMF", "ACE", "OSP")


class SpecError(ValueError):
    """The analysis spec is malformed; the message names the key."""


@dataclass(frozen=True)
class Band:
    """A band read above a straight baseline drawn through the means of a left and a right window."""

    name: str
    left: Window
    right: Window
    center: Window

    def to_mapping(self) -> list[list[float]]:
        return [list(self.left), list(self.right), list(self.center)]


@dataclass(frozen=True)
class Template:
    """A sum of Lorentzians: centers and FWHM in axis units, relative weights."""

    name: str
    centers: tuple[float, ...]
    fwhms: tuple[float, ...]
    weights: tuple[float, ...]

    def shifted(self, shift: float) -> "Template":
        sign = "+" if shift >= 0 else "-"
        return Template(f"{self.name} decoy {sign}{abs(shift):g}", tuple(c + shift for c in self.centers), self.fwhms, self.weights)

    def to_mapping(self) -> dict[str, list[float]]:
        return {"centers": list(self.centers), "fwhms": list(self.fwhms), "weights": list(self.weights)}


@dataclass(frozen=True)
class Region:
    """A rectangle (or several column ranges on the same rows) of a map, 1-based inclusive."""

    rows: Window
    columns: tuple[Window, ...]

    def to_mapping(self) -> dict[str, Any]:
        return {"rows": list(self.rows), "columns": [list(c) for c in self.columns]}


@dataclass(frozen=True)
class Adjust:
    """Per-spectrum regression of ``targets`` on [1, ``by``] keeping the mean (e.g. a host-peak or substrate correction)."""

    targets: tuple[str, ...]
    by: tuple[str, ...]

    def to_mapping(self) -> dict[str, list[str]]:
        return {"targets": list(self.targets), "by": list(self.by)}


@dataclass(frozen=True)
class AnalysisSpec:
    """Inputs of ``run_pca`` / ``run_target``. Empty means "not used", never "use a hidden value"."""

    range: Window | None = None
    exclude: tuple[Window, ...] = ()
    n_components: int | None = None
    despike: bool = False
    smoothing_width: int | None = None
    row_reference: tuple[Window, Window] | None = None
    bands: tuple[Band, ...] = ()
    noise_window: Window | None = None
    pca_null: bool = False
    pca_sets: bool = False
    templates: tuple[Template, ...] = ()
    decoy_shifts: tuple[float, ...] = ()
    detectors: tuple[str, ...] = ()
    covariates: tuple[str, ...] = ()
    covariates_after_row_reference: bool = False
    adjust: Adjust | None = None
    normalize_by: str | None = None
    pairs: tuple[tuple[str, str], ...] = ()
    sets: Mapping[str, tuple[str, ...]] = field(default_factory=dict)
    regions: Mapping[str, Region] = field(default_factory=dict)
    reference_group: str | None = None
    guides: tuple[float, ...] = ()

    def band(self, name: str) -> Band:
        for band in self.bands:
            if band.name == name:
                return band
        raise SpecError(f"spec: band {name!r} is not defined in 'bands'")

    def to_mapping(self) -> dict[str, Any]:
        return {
            "range": list(self.range) if self.range else None,
            "exclude": [list(w) for w in self.exclude],
            "n_components": self.n_components,
            "despike": self.despike,
            "smoothing_width": self.smoothing_width,
            "row_reference": [list(w) for w in self.row_reference] if self.row_reference else None,
            "bands": {b.name: b.to_mapping() for b in self.bands},
            "noise_window": list(self.noise_window) if self.noise_window else None,
            "pca_null": self.pca_null,
            "pca_sets": self.pca_sets,
            "templates": {t.name: t.to_mapping() for t in self.templates},
            "decoy_shifts": list(self.decoy_shifts),
            "detectors": list(self.detectors),
            "covariates": list(self.covariates),
            "covariates_after_row_reference": self.covariates_after_row_reference,
            "adjust": self.adjust.to_mapping() if self.adjust else None,
            "normalize_by": self.normalize_by,
            "pairs": [list(p) for p in self.pairs],
            "sets": {k: list(v) for k, v in self.sets.items()},
            "regions": {k: r.to_mapping() for k, r in self.regions.items()},
            "reference_group": self.reference_group,
            "guides": list(self.guides),
        }

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any] | None) -> "AnalysisSpec":
        data = dict(data or {})
        known = set(cls.__dataclass_fields__)
        unknown = sorted(set(data) - known)
        if unknown:
            raise SpecError(f"spec: unknown key(s) {unknown} (allowed: {sorted(known)})")
        bands = tuple(_band(name, value) for name, value in (_mapping(data, "bands") or {}).items())
        templates = tuple(_template(name, value) for name, value in (_mapping(data, "templates") or {}).items())
        detectors = tuple(str(d).upper() for d in (data.get("detectors") or ()))
        bad = sorted(set(detectors) - set(DETECTORS))
        if bad:
            raise SpecError(f"spec.detectors: unknown detector(s) {bad} (allowed: {list(DETECTORS)})")
        row_reference = data.get("row_reference")
        if row_reference is not None:
            if not isinstance(row_reference, (list, tuple)) or len(row_reference) != 2:
                raise SpecError("spec.row_reference: give [[left first, left last], [right first, right last]] columns")
            row_reference = (_window(row_reference[0], "row_reference[0]", True), _window(row_reference[1], "row_reference[1]", True))
        spec = cls(
            range=_window(data["range"], "range") if data.get("range") is not None else None,
            exclude=tuple(_window(w, f"exclude[{i}]") for i, w in enumerate(data.get("exclude") or ())),
            n_components=_positive_int(data.get("n_components"), "n_components"),
            despike=_flag(data.get("despike", False), "despike"),
            smoothing_width=_positive_int(data.get("smoothing_width"), "smoothing_width"),
            row_reference=row_reference,
            bands=bands,
            noise_window=_window(data["noise_window"], "noise_window") if data.get("noise_window") is not None else None,
            pca_null=_flag(data.get("pca_null", False), "pca_null"),
            pca_sets=_flag(data.get("pca_sets", False), "pca_sets"),
            templates=templates,
            decoy_shifts=tuple(float(v) for v in (data.get("decoy_shifts") or ())),
            detectors=detectors,
            covariates=tuple(str(v) for v in (data.get("covariates") or ())),
            covariates_after_row_reference=_flag(data.get("covariates_after_row_reference", False),
                                                 "covariates_after_row_reference"),
            adjust=_adjust(data["adjust"]) if data.get("adjust") is not None else None,
            normalize_by=str(data["normalize_by"]) if data.get("normalize_by") else None,
            pairs=tuple(_pair(p, i) for i, p in enumerate(data.get("pairs") or ())),
            sets={str(k): tuple(str(v) for v in members) for k, members in (_mapping(data, "sets") or {}).items()},
            regions={str(k): _region(k, v) for k, v in (_mapping(data, "regions") or {}).items()},
            reference_group=str(data["reference_group"]) if data.get("reference_group") else None,
            guides=tuple(float(v) for v in (data.get("guides") or ())),
        )
        names = [b.name for b in spec.bands] + [t.name for t in spec.templates]
        if len(set(names)) != len(names):
            raise SpecError("spec: band and template names must be unique")
        return spec


def _mapping(data: Mapping[str, Any], key: str) -> Mapping[str, Any] | None:
    value = data.get(key)
    if value is not None and not isinstance(value, Mapping):
        raise SpecError(f"spec.{key}: must be a mapping of name → value")
    return value


def _window(value: Any, where: str, allow_equal: bool = False) -> Window:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SpecError(f"spec.{where}: a window is [low, high], got {value!r}")
    try:
        lo, hi = float(value[0]), float(value[1])
    except (TypeError, ValueError):
        raise SpecError(f"spec.{where}: window values must be numbers, got {value!r}") from None
    if not (lo < hi or (allow_equal and lo == hi)):
        raise SpecError(f"spec.{where}: low must be below high, got {value!r}")
    return (lo, hi)


def _band(name: Any, value: Any) -> Band:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise SpecError(f"spec.bands.{name}: give [left window, right window, center window]")
    left, right, center = (_window(w, f"bands.{name}[{i}]") for i, w in enumerate(value))
    if not (left[1] <= center[0] and center[1] <= right[0]):
        raise SpecError(f"spec.bands.{name}: windows must be ordered left < center < right without overlap")
    return Band(str(name), left, right, center)


def _template(name: Any, value: Any) -> Template:
    if not isinstance(value, Mapping) or set(value) != {"centers", "fwhms", "weights"}:
        raise SpecError(f"spec.templates.{name}: give centers, fwhms and weights")
    centers, fwhms, weights = (tuple(float(v) for v in value[k]) for k in ("centers", "fwhms", "weights"))
    if not centers or not (len(centers) == len(fwhms) == len(weights)):
        raise SpecError(f"spec.templates.{name}: centers, fwhms and weights need the same non-zero length")
    if any(w <= 0 for w in fwhms):
        raise SpecError(f"spec.templates.{name}: FWHM must be positive")
    return Template(str(name), centers, fwhms, weights)


def _adjust(value: Any) -> Adjust:
    if not isinstance(value, Mapping) or set(value) != {"targets", "by"}:
        raise SpecError("spec.adjust: give targets: [names] and by: [names]")
    targets, by = (tuple(str(v) for v in (value[k] or ())) for k in ("targets", "by"))
    if not targets or not by:
        raise SpecError("spec.adjust: targets and by must both name at least one value")
    if set(targets) & set(by):
        raise SpecError("spec.adjust: a value cannot be adjusted by itself")
    return Adjust(targets, by)


def _region(name: Any, value: Any) -> Region:
    if not isinstance(value, Mapping) or set(value) != {"rows", "columns"}:
        raise SpecError(f"spec.regions.{name}: give rows: [first, last] and columns: [[first, last], ...]")
    columns = value["columns"]
    if columns and not isinstance(columns[0], (list, tuple)):
        columns = [columns]
    return Region(_window(value["rows"], f"regions.{name}.rows", True),
                  tuple(_window(c, f"regions.{name}.columns[{i}]", True) for i, c in enumerate(columns)))


def _pair(value: Any, index: int) -> tuple[str, str]:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise SpecError(f"spec.pairs[{index}]: give [name, name]")
    return (str(value[0]), str(value[1]))


def _flag(value: Any, where: str) -> bool:
    if not isinstance(value, bool):
        raise SpecError(f"spec.{where}: must be true or false")
    return value


def _positive_int(value: Any, where: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value or value < 1:
        raise SpecError(f"spec.{where}: must be a positive integer")
    return int(value)
