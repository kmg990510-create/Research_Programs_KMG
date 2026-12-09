"""ads_core.job_progress on synthetic GPAW / ASE logs."""

from __future__ import annotations

import os
import time

from ads_core import job_progress

GPAW_HEAD = """
Input parameters:
  maxiter: 300

Convergence criteria:
 Maximum [total energy] change in last 3 cyles: 0.0005 eV / valence electron
 Maximum integral of absolute [dens]ity change: 0.0001 electrons / valence electron
 Maximum number of scf [iter]ations: 300

     iter     time        total  log10-change:  magmom
                         energy   eigst   dens
iter:   1 21:51:18  -139.078448                   +0.0000
iter:   2 21:51:51  -138.334071   -0.94  -1.30    +0.0000
"""


def test_gpaw_scf_running(tmp_path):
    log = tmp_path / "slab_gpaw.txt"
    log.write_text(GPAW_HEAD + "iter:  34 22:49:35  -140.658373c  -7.78c -4.60c   -0.0003\n")
    info = job_progress.gpaw_scf(log)
    assert info["iter"] == 34 and info["max_iter"] == 300
    assert info["dens_log10"] == -4.60 and info["dens_converged"]
    assert abs(info["dens_target_log10"] + 4.0) < 1e-9
    assert info["converged"] is False


def test_gpaw_scf_converged_then_new_cycle(tmp_path):
    log = tmp_path / "slab_gpaw.txt"
    log.write_text(GPAW_HEAD + "Converged after 2 iterations.\n")
    assert job_progress.gpaw_scf(log)["converged"] is True
    log.write_text(GPAW_HEAD + "Converged after 2 iterations.\n"
                   "iter:   1 22:00:00  -139.0                   +0.0000\n")
    info = job_progress.gpaw_scf(log)
    assert info["iter"] == 1 and info["converged"] is False


def test_gpaw_ase_combines_newest_logs(tmp_path):
    old = tmp_path / "gas_gpaw.txt"
    old.write_text(GPAW_HEAD + "Converged after 2 iterations.\n")
    past = time.time() - 100
    os.utime(old, (past, past))
    (tmp_path / "molecular_gpaw.txt").write_text(GPAW_HEAD)
    (tmp_path / "molecular_bfgs.txt").write_text(
        "      Step     Time          Energy         fmax\n"
        "BFGS:    0 17:09:14     -133.081254        6.9493\n"
        "BFGS:    1 17:12:36     -132.898293        2.5670\n")
    result = job_progress.gpaw_ase(tmp_path, fmax_target=0.03)
    assert result["stage"] == "molecular"
    assert "SCF 2/300" in result["message"]
    assert "BFGS step 1" in result["message"] and "fmax 2.567" in result["message"]
    assert "done" not in result  # no made-up percentage


def test_gpaw_ase_without_logs(tmp_path):
    assert job_progress.gpaw_ase(tmp_path) is None
