"""Queue files: defaults + jobs + per-job steps, resolved into plain dicts.

A queue file (YAML)::

    name: wp0_spin                 # default prefix
    root: ../..                    # base for relative paths (relative to this file)
    run_dir: dft/{prefix}_{job}    # one result folder per job (relative to root)
    priority: 0                    # higher starts first across queues
    python_path: [../..]           # extra import paths for progress parsers (relative to root)
    vars: {config_dir: configs}    # extra placeholders
    defaults:                      # merged into every job, then every step
      kind: docker                 # docker | local
      image: dft-gpaw:24.04
      cores: 5
      memory_gb: 8
      timeout_minutes: 120
      mounts: [{src: "{root}", dst: /topic, readonly: true}, {src: "{run_dir}", dst: /run_data}]
      env: {OMP_NUM_THREADS: "1"}
      command: [mpirun, -np, "{cores}", python, /topic/worker.py]
      inputs: ["{root}/worker.py"]  # hashed into metadata.json
      progress: {parser: "pkg.module:function", args: {}}
      eta_key: gpaw_3x3_k3
    jobs:
      - name: gas
        after: [other_job]
        steps:
          - {name: prep, kind: local, command: ["{python}", prep.py]}
          - {name: run, env: {STAGE: gas}}

Also: ``extends: base.yaml`` takes everything but jobs from a base file (this file wins);
``templates: {name: {...step keys}}`` fills any step with that name; a step may be written
as just its name. {step_names} is the comma-joined step names of the job.

Dicts merge key by key (defaults < job < template < step); lists and scalars replace.
Step ``timeout_minutes`` limits each step; the job's value (merged into steps) limits the whole job.
Strings may use {root} {prefix} {job} {run_dir} {cores} {queue} {python} {step} and
anything in ``vars``; write {{ and }} for literal braces.
"""

from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import re
import sys
from typing import Any

import yaml

NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
KINDS = ("docker", "local")
STEP_KEYS = {"name", "kind", "image", "mounts", "env", "command", "workdir", "timeout_minutes",
             "memory_limit_gb", "docker_args"}
TOP_KEYS = {"name", "description", "root", "run_dir", "priority", "python_path", "vars",
            "defaults", "templates", "jobs"}
JOB_KEYS = STEP_KEYS | {"after", "cores", "memory_gb", "inputs", "progress", "eta_key", "steps",
                        "vars"}


class QueueError(ValueError):
    """The queue file cannot be run as written."""


def merge(base: Any, over: Any) -> Any:
    if isinstance(base, dict) and isinstance(over, dict):
        out = deepcopy(base)
        for key, value in over.items():
            out[key] = merge(out.get(key), value) if key in out else deepcopy(value)
        return out
    return deepcopy(over)


def substitute(value: Any, names: dict[str, str], where: str) -> Any:
    if isinstance(value, str):
        try:
            return value.format_map(names)
        except KeyError as exc:
            raise QueueError(f"{where}: unknown placeholder {{{exc.args[0]}}}") from None
        except (ValueError, IndexError) as exc:
            raise QueueError(f"{where}: bad placeholder in {value!r} ({exc})") from None
    if isinstance(value, list):
        return [substitute(item, names, where) for item in value]
    if isinstance(value, dict):
        return {key: substitute(item, names, where) for key, item in value.items()}
    return value


def load_queue(path: str | Path, prefix: str | None = None, only: list[str] | None = None) -> dict:
    """Read and resolve a queue file. Returns {name, prefix, root, priority, python_path, jobs}."""
    path = Path(path).resolve()
    raw = _read_with_extends(path)
    if not isinstance(raw, dict) or not isinstance(raw.get("jobs"), list) or not raw["jobs"]:
        raise QueueError(f"{path.name}: needs a non-empty 'jobs' list")
    unknown = set(raw) - TOP_KEYS
    if unknown:
        raise QueueError(f"{path.name}: unknown top-level keys {sorted(unknown)}")
    name = str(raw.get("name") or path.stem)
    prefix = prefix or name
    if not NAME_RE.match(prefix):
        raise QueueError(f"prefix {prefix!r}: use letters, digits, _ . -")
    root = (path.parent / str(raw.get("root", "."))).resolve()
    if not root.is_dir():
        raise QueueError(f"root {root} does not exist")
    base_names = {"root": str(root), "prefix": prefix, "queue": name, "python": sys.executable}
    for key, value in (raw.get("vars") or {}).items():
        base_names[key] = substitute(str(value), base_names, f"vars.{key}")
    defaults = raw.get("defaults") or {}
    unknown = set(defaults) - JOB_KEYS
    if unknown:
        raise QueueError(f"defaults: unknown keys {sorted(unknown)}")
    run_dir_template = str(raw.get("run_dir", "runs/{prefix}_{job}"))
    templates = raw.get("templates") or {}
    for key, template in templates.items():
        unknown = set(template or {}) - STEP_KEYS
        if unknown:
            raise QueueError(f"templates.{key}: unknown keys {sorted(unknown)}")

    jobs, seen = [], set()
    for index, entry in enumerate(raw["jobs"]):
        if not isinstance(entry, dict) or not entry.get("name"):
            raise QueueError(f"jobs[{index}]: needs a name")
        job_name = str(entry["name"])
        where = f"job {job_name}"
        if not NAME_RE.match(job_name):
            raise QueueError(f"{where}: name must use letters, digits, _ . -")
        if job_name in seen:
            raise QueueError(f"{where}: duplicate name")
        seen.add(job_name)
        unknown = set(entry) - JOB_KEYS - {"name"}
        if unknown:
            raise QueueError(f"{where}: unknown keys {sorted(unknown)}")
        job = merge(defaults, {k: v for k, v in entry.items() if k != "steps"})
        cores = int(job.get("cores", 1))
        if cores < 1:
            raise QueueError(f"{where}: cores must be >= 1")
        names = dict(base_names, job=job_name, cores=str(cores))
        for key, value in (job.get("vars") or {}).items():
            names[key] = substitute(str(value), names, f"{where} vars.{key}")
        run_dir = (root / substitute(run_dir_template, names, f"{where} run_dir")).resolve()
        names["run_dir"] = str(run_dir)

        steps_raw = [{"name": s} if isinstance(s, str) else s for s in (entry.get("steps") or [{}])]
        names["step_names"] = ",".join(str(s.get("name", "")) for s in steps_raw)
        steps = []
        for number, step_entry in enumerate(steps_raw):
            unknown = set(step_entry) - STEP_KEYS
            if unknown:
                raise QueueError(f"{where} step {number}: unknown keys {sorted(unknown)}")
            template = templates.get(step_entry.get("name")) or {}
            step = merge(merge({k: v for k, v in job.items() if k in STEP_KEYS - {"name"}},
                               template), step_entry)
            step_name = str(step.get("name") or (job_name if len(steps_raw) == 1 else f"step{number}"))
            step = substitute(step, dict(names, step=step_name), f"{where} step {step_name}")
            step["name"] = step_name
            steps.append(_check_step(step, f"{where} step {step_name}", root))

        progress = job.get("progress")
        jobs.append({
            "name": job_name,
            "after": [str(x) for x in (job.get("after") or [])],
            "cores": cores,
            "memory_gb": float(job["memory_gb"]) if job.get("memory_gb") is not None else None,
            "timeout_minutes": (float(job["timeout_minutes"])
                                if job.get("timeout_minutes") is not None else None),
            "run_dir": str(run_dir),
            "inputs": [str(Path(p) if Path(p).is_absolute() else root / p)
                       for p in substitute(job.get("inputs") or [], names, where)],
            "progress": substitute(progress, names, where) if progress else None,
            "eta_key": substitute(job.get("eta_key"), names, where) if job.get("eta_key") else None,
            "steps": steps,
        })

    names_set = {job["name"] for job in jobs}
    for job in jobs:
        missing = [dep for dep in job["after"] if dep not in names_set]
        if missing:
            raise QueueError(f"job {job['name']}: 'after' names unknown jobs {missing}")
    _check_cycles(jobs)
    if only:
        wanted = set(only)
        missing = wanted - names_set
        if missing:
            raise QueueError(f"--only names unknown jobs {sorted(missing)}")
        jobs = [job for job in jobs if job["name"] in wanted]
        for job in jobs:
            job["after"] = [dep for dep in job["after"] if dep in wanted]
    python_path = [str((root / p).resolve()) for p in (raw.get("python_path") or [])]
    return {"name": name, "prefix": prefix, "root": str(root), "source": str(path),
            "priority": int(raw.get("priority", 0)), "python_path": python_path, "jobs": jobs}


def _read_with_extends(path: Path, depth: int = 0) -> dict:
    """A queue file may name a base file (``extends: base.yaml``) whose settings it overrides."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict) or "extends" not in raw:
        return raw
    if depth > 5:
        raise QueueError(f"{path.name}: 'extends' nested too deeply")
    base = _read_with_extends((path.parent / str(raw.pop("extends"))).resolve(), depth + 1)
    base.pop("jobs", None)
    base.pop("name", None)
    return merge(base, raw)


def _check_step(step: dict, where: str, root: Path) -> dict:
    kind = step.get("kind", "docker")
    if kind not in KINDS:
        raise QueueError(f"{where}: kind must be one of {KINDS}")
    step["kind"] = kind
    command = step.get("command")
    if not isinstance(command, list) or not command:
        raise QueueError(f"{where}: command must be a non-empty list")
    step["command"] = [str(part) for part in command]
    step["env"] = {str(k): "" if v is None else str(v) for k, v in (step.get("env") or {}).items()}
    if kind == "docker":
        if not step.get("image"):
            raise QueueError(f"{where}: docker steps need an image")
        mounts = []
        for mount in step.get("mounts") or []:
            if not isinstance(mount, dict) or not mount.get("src") or not mount.get("dst"):
                raise QueueError(f"{where}: each mount needs src and dst")
            src = Path(mount["src"])
            src = src if src.is_absolute() else root / src
            mounts.append({"src": str(src.resolve()), "dst": str(mount["dst"]),
                           "readonly": bool(mount.get("readonly", False))})
        step["mounts"] = mounts
    else:
        for key in ("image", "mounts", "docker_args", "memory_limit_gb"):
            step.pop(key, None)
        workdir = Path(step.get("workdir") or root)
        step["workdir"] = str(workdir if workdir.is_absolute() else root / workdir)
    return step


def _check_cycles(jobs: list[dict]) -> None:
    after = {job["name"]: job["after"] for job in jobs}
    state: dict[str, int] = {}

    def visit(name: str, trail: list[str]) -> None:
        if state.get(name) == 2:
            return
        if state.get(name) == 1:
            raise QueueError(f"'after' forms a cycle: {' -> '.join(trail + [name])}")
        state[name] = 1
        for dep in after[name]:
            visit(dep, trail + [name])
        state[name] = 2

    for name in after:
        visit(name, [])


def preflight(queue: dict, budget_cores: int) -> list[str]:
    """Problems that would stop jobs later: missing paths, jobs larger than the budget."""
    problems = []
    run_dirs = [Path(job["run_dir"]) for job in queue["jobs"]]
    for job in queue["jobs"]:
        where = f"job {job['name']}"
        if job["cores"] > budget_cores:
            problems.append(f"{where}: needs {job['cores']} cores, budget is {budget_cores}")
        for path in job["inputs"]:
            if not Path(path).is_file():
                problems.append(f"{where}: input not found: {path}")
        for step in job["steps"]:
            for mount in step.get("mounts", []):
                src = Path(mount["src"])
                inside_run = any(src == d or d in src.parents for d in run_dirs)
                if not inside_run and not src.exists():
                    problems.append(f"{where} step {step['name']}: mount source not found: {src}")
            if step["kind"] == "local" and not Path(step["workdir"]).is_dir():
                problems.append(f"{where} step {step['name']}: workdir not found")
    return problems
