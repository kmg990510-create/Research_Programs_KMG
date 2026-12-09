"""Job progress and time-left estimates.

A job reports progress in one of two ways:

1. Its worker writes ``<run_dir>/progress.json`` (see ``write_progress``; copy the few lines
   into a worker that cannot import labkit)::

       {"stage": "relax", "done": 12, "total": 40, "unit": "images",
        "message": "fmax 0.12 eV/A", "updated": 1765000000.0}

2. The queue file names a parser, ``progress: {parser: "package.module:function", args: {...}}``.
   It is called as ``function(run_dir: Path, **args)`` and returns the same kind of dict.

``done``/``total`` are only given when the total is known in advance (images, frames,
files). Iterative work with an unknown end (SCF, geometry optimisation) reports its
state in ``message`` and ``metrics`` instead, and the time left then comes from the
durations of earlier jobs with the same ``eta_key``.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import statistics
import sys
import time
from typing import Callable

_parsers: dict[str, Callable] = {}


def write_progress(run_dir: str | Path, stage: str = "", done: int | None = None,
                   total: int | None = None, unit: str = "", message: str = "",
                   metrics: dict | None = None) -> None:
    payload = {"stage": stage, "done": done, "total": total, "unit": unit, "message": message,
               "metrics": metrics or {}, "updated": time.time()}
    path = Path(run_dir) / "progress.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


def load_parser(spec: str, python_path: list[str]) -> Callable:
    if spec not in _parsers:
        for entry in python_path:
            if entry not in sys.path:
                sys.path.append(entry)
        module, _, name = spec.partition(":")
        _parsers[spec] = getattr(importlib.import_module(module), name)
    return _parsers[spec]


def read_progress(job: dict, python_path: list[str]) -> dict | None:
    """Progress dict for a job, or None. Parser errors are reported, not raised."""
    run_dir = Path(job["run_dir"])
    conf = job.get("progress")
    if conf and conf.get("parser"):
        try:
            result = load_parser(conf["parser"], python_path)(run_dir, **(conf.get("args") or {}))
        except Exception as exc:  # a broken parser must not stop the daemon
            return {"message": f"progress parser error: {type(exc).__name__}: {exc}"}
        if result:
            return result
    path = run_dir / "progress.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return None
    return None


def fraction(progress: dict | None) -> float | None:
    if not progress:
        return None
    done, total = progress.get("done"), progress.get("total")
    if isinstance(done, (int, float)) and isinstance(total, (int, float)) and total > 0:
        return max(0.0, min(1.0, done / total))
    return None


def estimate_left(elapsed_s: float, n_steps: int, step_index: int, progress: dict | None,
                  history_s: list[float], timeout_s: float | None) -> dict:
    """Time left for a running job.

    est_s: best estimate (None when there is nothing to base it on);
    basis: 'history' (median of earlier same-key jobs) or 'progress' (extrapolated);
    max_s: time until the job's timeout stops it.
    """
    est, basis = None, None
    frac = fraction(progress)
    if frac and frac > 0.02 and n_steps == 1:
        est, basis = elapsed_s * (1 - frac) / frac, "progress"
    elif history_s:
        est, basis = max(0.0, statistics.median(history_s) - elapsed_s), "history"
    max_s = max(0.0, timeout_s - elapsed_s) if timeout_s else None
    if est is not None and max_s is not None:
        est = min(est, max_s)
    return {"est_s": est, "basis": basis, "max_s": max_s}


def estimate_job(history_s: list[float], timeout_s: float | None) -> dict:
    """Expected and longest duration of a job that has not started."""
    return {"est_s": statistics.median(history_s) if history_s else None, "max_s": timeout_s}
