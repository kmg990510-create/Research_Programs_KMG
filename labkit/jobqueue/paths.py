"""Where the job queue keeps its state (outside the repository: it holds private paths)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess

import psutil

REPO_ROOT = Path(__file__).resolve().parents[2]


def home() -> Path:
    base = os.environ.get("LABKIT_JOBQUEUE_HOME")
    if base:
        path = Path(base)
    else:
        # Not %LOCALAPPDATA%: packaged apps see a private copy of it, so a daemon started by
        # Task Scheduler and a CLI run from such an app would read different databases.
        path = Path.home() / ".labkit" / "jobqueue"
    path.mkdir(parents=True, exist_ok=True)
    return path


def db_path() -> Path:
    return home() / "state.sqlite"


def settings_path() -> Path:
    return home() / "settings.json"


def default_cores() -> int:
    physical = psutil.cpu_count(logical=False) or psutil.cpu_count() or 2
    return max(1, physical - 1)


def docker_memory_gb() -> float | None:
    try:
        out = subprocess.run(["docker", "info", "--format", "{{.MemTotal}}"],
                             capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return None
    try:
        return int(out.stdout.strip()) / 2**30
    except ValueError:
        return None


def load_settings() -> dict:
    """Machine budget. cores: physical cores minus one unless set; memory_gb: None = from Docker."""
    settings = {"cores": None, "memory_gb": None, "sample_s": 5.0, "docker_stats_s": 10.0,
                "history_hours": 24.0}
    path = settings_path()
    if path.is_file():
        settings.update(json.loads(path.read_text(encoding="utf-8")))
    return settings


def save_settings(settings: dict) -> None:
    settings_path().write_text(json.dumps(settings, indent=2), encoding="utf-8")
