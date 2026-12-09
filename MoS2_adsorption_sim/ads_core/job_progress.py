"""Progress of running GPAW / ASE calculations, read from their text logs.

Used by the job queue monitor (``labkit.jobqueue``) through a queue file entry such as::

    progress: {parser: "ads_core.job_progress:gpaw_ase", args: {fmax_target: 0.03}}

Only log tails are read, so calling this every few seconds is cheap. SCF and geometry
optimisation have no known end, so no percentage is given: the message states where
the calculation is (SCF iteration of the maximum, density change against its target,
optimiser step and largest force).
"""

from __future__ import annotations

import math
from pathlib import Path
import re

_ITER = re.compile(r"^iter:\s+(\d+)\s+(\S+)\s+(.*)$", re.M)
_MAXITER = re.compile(r"Maximum number of scf \[iter\]ations:\s*(\d+)")
_DENS = re.compile(r"Maximum integral of absolute \[dens\]ity change:\s*([0-9.eE+-]+)")
_CONVERGED = re.compile(r"Converged after (\d+) iterations")
_OPT = re.compile(r"^(\w+):\s+(\d+)\s+(\S+)\s+(-?[\d.]+)\*?\s+([\d.]+)\s*$", re.M)


def _tail(path: Path, size: int = 65536) -> str:
    with path.open("rb") as stream:
        stream.seek(max(0, path.stat().st_size - size))
        return stream.read().decode(errors="replace")


def _head(path: Path, size: int = 16384) -> str:
    with path.open("rb") as stream:
        return stream.read(size).decode(errors="replace")


def _number(token: str) -> tuple[float | None, bool]:
    converged = token.endswith("c")
    try:
        return float(token.rstrip("c")), converged
    except ValueError:
        return None, False


def gpaw_scf(path: Path) -> dict:
    """State of the last SCF cycle in a GPAW text log."""
    head, tail = _head(path), _tail(path)
    info: dict = {"file": path.name}
    match = _MAXITER.search(head) or re.search(r"maxiter:\s*(\d+)", head)
    if match:
        info["max_iter"] = int(match.group(1))
    match = _DENS.search(head)
    if match:
        info["dens_target_log10"] = math.log10(float(match.group(1)))
    rows = _ITER.findall(tail)
    if rows:
        number, clock, rest = rows[-1]
        tokens = rest.split()
        energy, _ = _number(tokens[0]) if tokens else (None, False)
        info.update(iter=int(number), time=clock, energy_eV=energy)
        if len(tokens) >= 4:  # energy, log10 eigst, log10 dens, magmom
            info["dens_log10"], info["dens_converged"] = _number(tokens[2])
        last_iter_at = tail.rfind("iter:")
        done = _CONVERGED.search(tail[last_iter_at:])
        info["converged"] = bool(done)
    return info


def ase_optimizer(path: Path) -> dict:
    """Last line of an ASE optimizer log (BFGS, FIRE, ... including NEB bands)."""
    rows = _OPT.findall(_tail(path, 16384))
    if not rows:
        return {"file": path.name}
    name, step, clock, energy, fmax = rows[-1]
    return {"file": path.name, "optimizer": name, "step": int(step), "time": clock,
            "energy_eV": float(energy), "fmax_eV_per_A": float(fmax)}


def gpaw_ase(run_dir: Path, gpaw_glob: str = "*_gpaw.txt", optimizer_glob: str = "*_bfgs.txt",
             fmax_target: float | None = None, max_steps: int | None = None) -> dict | None:
    """Progress dict for the job queue: newest GPAW log plus its optimizer log, if any."""
    run_dir = Path(run_dir)
    logs = list(run_dir.glob(gpaw_glob))
    if not logs:
        return None
    gpaw_log = max(logs, key=lambda p: p.stat().st_mtime)
    stage = gpaw_log.name.replace(gpaw_glob.replace("*", ""), "") or gpaw_log.stem
    scf = gpaw_scf(gpaw_log)
    parts = []
    if "iter" in scf:
        text = f"SCF {scf['iter']}"
        if scf.get("max_iter"):
            text += f"/{scf['max_iter']}"
        if scf.get("converged"):
            text += " converged"
        elif scf.get("dens_log10") is not None:
            text += f" dens 10^{scf['dens_log10']:.2f}"
            if scf.get("dens_target_log10") is not None:
                text += f" (target 10^{scf['dens_target_log10']:.1f})"
        parts.append(text)
    else:
        parts.append("SCF starting")
    opt_logs = sorted(run_dir.glob(optimizer_glob), key=lambda p: p.stat().st_mtime)
    same_stage = [p for p in opt_logs if p.name.startswith(stage)]
    opt = ase_optimizer(same_stage[-1]) if same_stage else None
    if opt and "step" in opt:
        text = f"{opt['optimizer']} step {opt['step']}"
        if max_steps:
            text += f" (max {max_steps})"
        text += f" fmax {opt['fmax_eV_per_A']:.3f} eV/A"
        if fmax_target:
            text += f" (target {fmax_target})"
        parts.append(text)
    return {"stage": stage, "message": " | ".join(parts),
            "metrics": {"scf": scf, "optimizer": opt}}
