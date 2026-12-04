"""Command line: ``python -m fitting.mos2_core.spectral.cli --spec run.yaml --input A=path --output-dir out``.

``--input`` repeats, one per set: ``label=folder of Raman TXT spectra`` or ``label=fit report JSON``.
Each set gets its own PCA; ``reference_group`` in the spec names the label the others are compared to.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

import yaml

from ..io import load_pipeline_config
from .export import write_run
from .run import load_input, run_analysis
from .settings import load_spectral_settings
from .spec import AnalysisSpec

CONFIG_DIR = Path(__file__).resolve().parents[2] / "mos2_raman" / "config"


def _parse_inputs(values: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for value in values:
        label, sep, path = value.partition("=")
        if not sep or not label or not path:
            raise SystemExit(f"--input needs label=path, got {value!r}")
        if label in out:
            raise SystemExit(f"--input label {label!r} given twice")
        out[label] = path
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PCA and target analysis of Raman/PL spectral sets.")
    parser.add_argument("--spec", required=True, help="run YAML with the analysis spec (range, bands, templates, ...)")
    parser.add_argument("--input", action="append", required=True, help="label=path; repeat for each set")
    parser.add_argument("--output-dir", required=True, help="new results folder (must not hold files)")
    parser.add_argument("--modality", choices=("raman", "pl"), help="override the modality read from the inputs")
    parser.add_argument("--no-pca", action="store_true")
    parser.add_argument("--no-target", action="store_true")
    parser.add_argument("--no-figures", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    spec = AnalysisSpec.from_mapping(yaml.safe_load(Path(args.spec).read_text(encoding="utf-8")))
    settings = load_spectral_settings(load_pipeline_config(CONFIG_DIR))
    inputs = _parse_inputs(args.input)
    sets = {label: load_input(path, label, args.modality) for label, path in inputs.items()}
    run = run_analysis(sets, spec, settings, inputs, pca=not args.no_pca, target=not args.no_target)
    out = write_run(run, args.output_dir, with_figures=not args.no_figures)
    for warning in run.warnings:
        logging.warning(warning)
    logging.info("wrote %s", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
