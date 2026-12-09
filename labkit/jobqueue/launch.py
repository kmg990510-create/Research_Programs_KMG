"""Start, poll and stop one step, detached so it outlives the daemon.

Docker steps run with ``docker run -d`` and labels; the container itself appends its
output to ``<run_dir>/_jobqueue/stdout.log``. Local steps run under ``wrap.py``, which
records the exit code in a file. A handle (container id, or pid + create time) is kept
in the database so a restarted daemon can find the step again.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import psutil

from labkit.jobqueue import paths

JOB_DIR = "_jobqueue"
LABEL = "labkit.jobqueue"
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def job_dir(run_dir: str | Path) -> Path:
    path = Path(run_dir) / JOB_DIR
    path.mkdir(parents=True, exist_ok=True)
    return path


def log_line(run_dir: str | Path, text: str) -> None:
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    with open(job_dir(run_dir) / "stdout.log", "a", encoding="utf-8") as log:
        log.write(f"[jobqueue {stamp}] {text}\n")


def _run(args: list[str], timeout: float = 60) -> subprocess.CompletedProcess:
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)


def docker_ready() -> bool:
    try:
        return _run(["docker", "info", "--format", "{{.ServerVersion}}"], 30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def container_name(job_id: int, step_index: int) -> str:
    return f"ljq-{job_id}-{step_index}"


def standard_env(job: dict, job_row) -> dict[str, str]:
    """Variables every step gets, so workers can size themselves and stop in time."""
    env = {"JOBQUEUE_JOB": job["name"], "JOBQUEUE_CORES": str(job["cores"])}
    if job_row["timeout_s"] and job_row["started_at"]:
        env["JOBQUEUE_DEADLINE_UNIX"] = f"{job_row['started_at'] + job_row['timeout_s']:.0f}"
    return env


def start_step(job_row, job: dict, step_index: int) -> dict:
    step = job["steps"][step_index]
    run_dir = Path(job["run_dir"])
    run_dir.mkdir(parents=True, exist_ok=True)
    jdir = job_dir(run_dir)
    env = dict(step["env"], **standard_env(job, job_row))
    log_line(run_dir, f"step {step_index + 1}/{len(job['steps'])} {step['name']} ({step['kind']})")
    if step["kind"] == "docker":
        return _start_docker(job_row["id"], step_index, step, env, jdir, job["cores"])
    return _start_local(step, env, jdir, step_index)


def _start_docker(job_id: int, step_index: int, step: dict, env: dict, jdir: Path,
                  cores: int) -> dict:
    name = container_name(job_id, step_index)
    _run(["docker", "rm", "-f", name])  # leftover from an earlier daemon crash mid-start
    args = ["docker", "run", "-d", "--pull", "never", "--name", name,
            "--label", f"{LABEL}=1", "--label", f"{LABEL}.job_id={job_id}",
            "--cpus", str(cores)]
    if step.get("memory_limit_gb"):
        args += ["--memory", f"{float(step['memory_limit_gb']):.2f}g"]
    args += ["--mount", f"type=bind,source={jdir},target=/_jobqueue"]
    for mount in step["mounts"]:
        spec = f"type=bind,source={mount['src']},target={mount['dst']}"
        args += ["--mount", spec + (",readonly" if mount["readonly"] else "")]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    args += [str(a) for a in step.get("docker_args") or []]
    # The container writes its own log, so output survives a daemon restart.
    args += [step["image"], "sh", "-c", 'exec "$@" >>/_jobqueue/stdout.log 2>&1', "sh",
             *step["command"]]
    out = _run(args, 300)
    if out.returncode != 0:
        raise RuntimeError(f"docker run failed: {out.stderr.strip()[-500:]}")
    return {"kind": "docker", "container": out.stdout.strip(), "name": name}


def _start_local(step: dict, env: dict, jdir: Path, step_index: int) -> dict:
    exit_file = jdir / f"exit_{step_index}.json"
    exit_file.unlink(missing_ok=True)
    full_env = dict(os.environ, **env)
    full_env["PYTHONPATH"] = os.pathsep.join(
        [str(paths.REPO_ROOT)] + ([full_env["PYTHONPATH"]] if full_env.get("PYTHONPATH") else []))
    args = [sys.executable, "-m", "labkit.jobqueue.wrap", str(exit_file),
            str(jdir / "stdout.log"), step["workdir"], "--", *step["command"]]
    flags = 0
    if os.name == "nt":
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
                 | _NO_WINDOW)
        try:
            proc = subprocess.Popen(args, env=full_env, cwd=step["workdir"], close_fds=True,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                    creationflags=flags | 0x01000000)  # BREAKAWAY_FROM_JOB
        except OSError:
            proc = None
        if proc is None:
            proc = subprocess.Popen(args, env=full_env, cwd=step["workdir"], close_fds=True,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, creationflags=flags)
    else:
        proc = subprocess.Popen(args, env=full_env, cwd=step["workdir"], close_fds=True,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    return {"kind": "local", "pid": proc.pid,
            "create_time": psutil.Process(proc.pid).create_time(), "exit_file": str(exit_file)}


def poll_step(handle: dict) -> tuple[str, int | None]:
    """('running', None) | ('exited', code) | ('lost', None)."""
    if handle["kind"] == "docker":
        try:
            out = _run(["docker", "inspect", "-f", "{{.State.Status}} {{.State.ExitCode}}",
                        handle["container"]], 30)
        except subprocess.TimeoutExpired:
            return "running", None
        if out.returncode != 0:
            return ("running", None) if not docker_ready() else ("lost", None)
        status, code = out.stdout.split()
        if status in ("running", "created", "restarting", "paused"):
            return "running", None
        return "exited", int(code)
    exit_file = Path(handle["exit_file"])
    if exit_file.is_file():
        return "exited", int(json.loads(exit_file.read_text(encoding="utf-8"))["exit_code"])
    if _local_process(handle) is not None:
        return "running", None
    time.sleep(0.5)  # the wrapper may be writing the exit file right now
    if exit_file.is_file():
        return "exited", int(json.loads(exit_file.read_text(encoding="utf-8"))["exit_code"])
    return "lost", None


def finish_step(handle: dict, code: int | None, run_dir: str | Path) -> None:
    """Clean up after an exited step; keep the container's own messages on failure."""
    if handle["kind"] != "docker":
        return
    if code:
        tail = _run(["docker", "logs", "--tail", "40", handle["container"]])
        text = (tail.stdout + tail.stderr).strip()
        if text:
            log_line(run_dir, "docker logs (tail):\n" + text)
    _run(["docker", "rm", handle["container"]])


def stop_step(handle: dict, grace_s: int = 30) -> None:
    if handle["kind"] == "docker":
        _run(["docker", "stop", "-t", str(grace_s), handle["container"]], grace_s + 60)
        return
    proc = _local_process(handle)
    if proc is None:
        return
    family = proc.children(recursive=True) + [proc]
    for member in family:
        try:
            member.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(family, timeout=grace_s)
    for member in alive:
        try:
            member.kill()
        except psutil.Error:
            pass


def _local_process(handle: dict) -> psutil.Process | None:
    try:
        proc = psutil.Process(handle["pid"])
        if abs(proc.create_time() - handle["create_time"]) < 1 and proc.is_running():
            return proc
    except psutil.Error:
        pass
    return None


def local_usage(handle: dict, cache: dict) -> tuple[float, float] | None:
    """(cores busy, GB resident) of a local step's process tree. cache keeps Process objects."""
    proc = _local_process(handle)
    if proc is None:
        return None
    cpu, mem = 0.0, 0.0
    try:
        members = [proc] + proc.children(recursive=True)
    except psutil.Error:
        return None
    for member in members:
        key = (member.pid, handle["pid"])
        member = cache.setdefault(key, member)
        try:
            cpu += member.cpu_percent(None) / 100.0
            mem += member.memory_info().rss / 2**30
        except psutil.Error:
            pass
    return cpu, mem


_SIZE = re.compile(r"([\d.]+)\s*([KMGT]?i?B)", re.I)
_UNITS = {"b": 1, "kb": 1e3, "kib": 2**10, "mb": 1e6, "mib": 2**20, "gb": 1e9, "gib": 2**30,
          "tb": 1e12, "tib": 2**40}


def docker_stats() -> dict[str, tuple[float, float]]:
    """{container name: (cores busy, GB used)} for all running containers."""
    try:
        out = _run(["docker", "stats", "--no-stream", "--format", "{{json .}}"], 60)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    stats = {}
    for line in out.stdout.splitlines():
        try:
            row = json.loads(line)
            cpu = float(row["CPUPerc"].rstrip("%")) / 100.0
            match = _SIZE.match(row["MemUsage"].split("/")[0].strip())
            mem = float(match.group(1)) * _UNITS[match.group(2).lower()] / 2**30 if match else 0.0
            stats[row["Name"]] = (cpu, mem)
        except (ValueError, KeyError, AttributeError):
            continue
    return stats
