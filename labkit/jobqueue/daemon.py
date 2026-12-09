"""The resident job manager: starts jobs within the budget, follows them, samples resources.

Run with ``python -m labkit.jobqueue daemon`` (Task Scheduler does this at logon; see
``install``). Only one daemon runs per user. Jobs run detached, so stopping or crashing
the daemon does not stop them; the next daemon picks them up from the database.
"""

from __future__ import annotations

import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import subprocess
import time

import psutil

from labkit.jobqueue import launch, paths, progress, scheduler, store, winsys

log = logging.getLogger("labkit.jobqueue")
VM_PROCESSES = {"vmmem", "vmmemwsl", "vmmem.exe", "vmmemwsl.exe"}
TICK_S = 3.0


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _git(root: str, *args: str) -> str | None:
    try:
        out = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True,
                             timeout=30, creationflags=launch._NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return out.stdout.strip() if out.returncode == 0 else None


def write_metadata(job: dict, queue_row, cores_budget: int) -> None:
    jdir = launch.job_dir(job["run_dir"])
    (jdir / "job.json").write_text(json.dumps(job, indent=2), encoding="utf-8")
    images = {}
    for step in job["steps"]:
        if step["kind"] == "docker" and step["image"] not in images:
            out = launch._run(["docker", "image", "inspect", step["image"], "--format", "{{.Id}}"])
            images[step["image"]] = out.stdout.strip() if out.returncode == 0 else None
    inputs = []
    for path in job["inputs"]:
        p = Path(path)
        inputs.append({"path": path, "sha256": sha256(p) if p.is_file() else None})
    root = queue_row["root"]
    meta = {
        "queue": queue_row["prefix"], "queue_file": queue_row["source"], "job": job["name"],
        "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "host": platform.node(), "cores": job["cores"], "cores_budget": cores_budget,
        "git_commit": _git(root, "rev-parse", "HEAD"),
        "git_dirty": bool(_git(root, "status", "--porcelain", "--untracked-files=no")),
        "images": images, "inputs": inputs,
    }
    (jdir / "metadata.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")


def write_result(row, state: str, reason: str | None, code: int | None, finished: float) -> None:
    job = json.loads(row["spec"])
    result = {"state": state, "reason": reason, "exit_code": code,
              "step": job["steps"][row["step_index"] or 0]["name"],
              "steps_done": (row["step_index"] or 0) + (1 if state == "done" else 0),
              "steps_total": len(job["steps"]),
              "started_unix": row["started_at"], "finished_unix": finished,
              "elapsed_s": finished - row["started_at"] if row["started_at"] else None}
    path = launch.job_dir(job["run_dir"]) / "result.json"
    path.write_text(json.dumps(result, indent=2), encoding="utf-8")


class Daemon:
    def __init__(self, con=None, check_docker: bool = True):
        self.con = con or store.connect()
        self.settings = paths.load_settings()
        self.check_docker = check_docker
        self._docker_ok: tuple[float, bool] = (0.0, False)
        self._docker_mem = paths.docker_memory_gb() if check_docker else None
        self._proc_cache: dict[int, psutil.Process] = {}
        self._local_cache: dict = {}
        self._docker_stats: tuple[float, dict] = (0.0, {})
        self._last_sample = 0.0
        self._last_prune = 0.0
        self._awake = False
        psutil.cpu_percent(percpu=True)

    # budget -----------------------------------------------------------------
    def budget(self) -> tuple[int, float | None]:
        self.settings = paths.load_settings()
        cores = int(self.settings.get("cores") or paths.default_cores())
        mem = self.settings.get("memory_gb")
        if mem is None and self._docker_mem:
            mem = round(self._docker_mem * 0.9, 1)
        return cores, mem

    def docker_ok(self) -> bool:
        if not self.check_docker:
            return True
        checked, ok = self._docker_ok
        if time.time() - checked > 30:
            ok = launch.docker_ready()
            self._docker_ok = (time.time(), ok)
            if ok and not self._docker_mem:
                self._docker_mem = paths.docker_memory_gb()
        return ok

    # one scheduling pass ------------------------------------------------------
    def tick(self) -> None:
        now = time.time()
        cores, mem = self.budget()
        store.set_meta(self.con, "daemon", {"pid": os.getpid(), "heartbeat": now,
                                            "cores": cores, "memory_gb": mem})
        rows = store.jobs(self.con)
        for row in rows:
            if row["state"] == "running":
                self._follow(row, now)
        self._start_ready(cores, mem)
        running = self.con.execute("SELECT COUNT(*) FROM jobs WHERE state='running'").fetchone()[0]
        if bool(running) != self._awake:
            winsys.keep_awake(bool(running))
            self._awake = bool(running)

    def _finish(self, row, state: str, reason: str | None, code: int | None) -> None:
        now = time.time()
        store.update_job(self.con, row["id"], state=state, reason=reason, exit_code=code,
                         finished_at=now, handle=None, cpu_cores=None)
        write_result(row, state, reason, code, now)
        launch.log_line(json.loads(row["spec"])["run_dir"],
                        f"job {state}" + (f": {reason}" if reason else ""))
        log.info("%s/%s %s %s", row["prefix"], row["name"], state, reason or "")

    def _follow(self, row, now: float) -> None:
        job = json.loads(row["spec"])
        handle = json.loads(row["handle"]) if row["handle"] else None
        if handle is None:  # daemon died between marking running and starting the step
            self._finish(row, "failed", "lost before the step started", None)
            return
        if row["stop_request"] == "now":
            launch.stop_step(handle)
            launch.finish_step(handle, None, job["run_dir"])
            self._finish(row, "stopped", "stopped by user", None)
            return
        if row["timeout_s"] and now - row["started_at"] > row["timeout_s"]:
            launch.stop_step(handle)
            launch.finish_step(handle, None, job["run_dir"])
            self._finish(row, "timeout", f"timeout after {row['timeout_s'] / 60:.0f} min", None)
            return
        index = row["step_index"] or 0
        step_limit = job["steps"][index].get("timeout_minutes")
        if step_limit and now - (row["step_started_at"] or row["started_at"]) > float(step_limit) * 60:
            launch.stop_step(handle)
            launch.finish_step(handle, None, job["run_dir"])
            self._finish(row, "timeout", f"step {job['steps'][index]['name']} timeout after "
                                         f"{float(step_limit):.0f} min", None)
            return
        status, code = launch.poll_step(handle)
        if status == "running":
            return
        if status == "lost":
            self._finish(row, "failed", "step process vanished without an exit code", None)
            return
        launch.finish_step(handle, code, job["run_dir"])
        step_name = job["steps"][index]["name"]
        if code != 0:
            self._finish(row, "failed", f"step {step_name} exited with {code}", code)
            return
        if index + 1 >= len(job["steps"]):
            self._finish(row, "done", None, 0)
            return
        try:
            new_handle = launch.start_step(row, job, index + 1)
        except Exception as exc:
            store.update_job(self.con, row["id"], step_index=index + 1)
            row = self.con.execute("SELECT jobs.*, queues.prefix FROM jobs JOIN queues ON "
                                   "queues.id=jobs.queue_id WHERE jobs.id=?", (row["id"],)).fetchone()
            self._finish(row, "failed", f"cannot start step {index + 2}: {exc}", None)
            return
        store.update_job(self.con, row["id"], step_index=index + 1, step_started_at=time.time(),
                         handle=new_handle, progress=None)

    def _start_ready(self, cores: int, mem: float | None) -> None:
        rows = store.jobs(self.con)
        states: dict[int, dict[str, str]] = {}
        for row in rows:
            states.setdefault(row["queue_id"], {})[row["name"]] = row["state"]
        used_cores = sum(r["cores"] for r in rows if r["state"] == "running")
        used_mem = sum(r["memory_gb"] or 0 for r in rows if r["state"] == "running")
        candidates, notes = [], {}
        for row in rows:
            if row["state"] != "pending":
                continue
            if row["queue_state"] == "cancelled" or row["stop_request"] == "cancel":
                store.update_job(self.con, row["id"], state="cancelled", reason="cancelled by user",
                                 finished_at=time.time())
                continue
            dep_state, dep = scheduler.dependency_state(json.loads(row["after"]),
                                                        states[row["queue_id"]])
            if dep_state == "blocked":
                store.update_job(self.con, row["id"], state="skipped",
                                 reason=f"{dep} ended {states[row['queue_id']][dep]}",
                                 finished_at=time.time())
                states[row["queue_id"]][row["name"]] = "skipped"
                continue
            if row["queue_state"] == "paused":
                notes[row["id"]] = "queue paused"
                continue
            if dep_state == "wait":
                notes[row["id"]] = "after " + ", ".join(
                    d for d in json.loads(row["after"]) if states[row["queue_id"]].get(d) != "done")
                continue
            job = json.loads(row["spec"])
            if any(s["kind"] == "docker" for s in job["steps"]) and not self.docker_ok():
                notes[row["id"]] = "Docker not running"
                continue
            candidates.append({"id": row["id"], "name": row["name"], "cores": row["cores"],
                               "memory_gb": row["memory_gb"]})
        starts, waiting = scheduler.plan_starts(cores, mem, used_cores, used_mem, candidates)
        for job_id, why in waiting.items():
            notes[job_id] = "waiting for " + why if why in ("cores", "memory") else why
        for row in rows:
            if row["id"] in notes and row["state"] == "pending" and row["reason"] != notes[row["id"]]:
                store.update_job(self.con, row["id"], reason=notes[row["id"]])
        by_id = {row["id"]: row for row in rows}
        for job_id in starts:
            self._start(by_id[job_id], cores)

    def _start(self, row, cores_budget: int) -> None:
        now = time.time()
        claimed = self.con.execute(
            "UPDATE jobs SET state='running', reason=NULL, started_at=?, step_index=0, "
            "step_started_at=? WHERE id=? AND state='pending'", (now, now, row["id"])).rowcount
        if not claimed:  # cancelled by the CLI a moment ago
            return
        row = self.con.execute("SELECT jobs.*, queues.prefix FROM jobs JOIN queues ON "
                               "queues.id=jobs.queue_id WHERE jobs.id=?", (row["id"],)).fetchone()
        job = json.loads(row["spec"])
        queue_row = self.con.execute("SELECT * FROM queues WHERE id=?", (row["queue_id"],)).fetchone()
        try:
            Path(job["run_dir"]).mkdir(parents=True, exist_ok=True)
            write_metadata(job, queue_row, cores_budget)
            handle = launch.start_step(row, job, 0)
        except Exception as exc:
            log.exception("start failed")
            self._finish(row, "failed", f"cannot start: {exc}", None)
            return
        store.update_job(self.con, row["id"], handle=handle)
        log.info("%s/%s started (%d cores)", row["prefix"], row["name"], row["cores"])

    # sampling -----------------------------------------------------------------
    def sample(self) -> None:
        now = time.time()
        percpu = psutil.cpu_percent(percpu=True)
        vm = psutil.virtual_memory()
        top = self._top_processes()
        running = [r for r in store.jobs(self.con) if r["state"] == "running"]
        stats = {}
        if any(json.loads(r["handle"] or "{}").get("kind") == "docker" for r in running) or \
                now - self._docker_stats[0] > 60:
            if self.check_docker and now - self._docker_stats[0] >= self.settings.get("docker_stats_s", 10):
                self._docker_stats = (now, launch.docker_stats())
        stats = self._docker_stats[1]
        ours = set()
        python_paths = {q["id"]: json.loads(q["python_path"] or "[]") for q in store.queues(self.con)}
        with store.transaction(self.con):
            for row in running:
                handle = json.loads(row["handle"] or "{}")
                usage = None
                if handle.get("kind") == "docker":
                    usage = stats.get(handle["name"])
                    ours.add(handle["name"])
                elif handle.get("kind") == "local":
                    usage = launch.local_usage(handle, self._local_cache)
                job = json.loads(row["spec"])
                prog = progress.read_progress(job, python_paths.get(row["queue_id"], []))
                fields = {"progress": prog, "sampled_at": now}
                if usage:
                    fields.update(cpu_cores=usage[0], mem_gb=usage[1])
                    self.con.execute("INSERT INTO job_samples VALUES(?,?,?,?)",
                                     (now, row["id"], usage[0], usage[1]))
                store.update_job(self.con, row["id"], **fields)
            self.con.execute("INSERT INTO host_samples VALUES(?,?,?)",
                             (now, sum(percpu) / max(1, len(percpu)), vm.used / 2**30))
            other = [{"name": name, "cores": c, "mem_gb": m} for name, (c, m) in stats.items()
                     if name not in ours]
            store.set_meta(self.con, "host", {
                "ts": now, "percpu": percpu, "mem_used_gb": vm.used / 2**30,
                "mem_total_gb": vm.total / 2**30, "logical": psutil.cpu_count(),
                "physical": psutil.cpu_count(logical=False), "top": top,
                "other_containers": other, "docker_stats_age_s": now - self._docker_stats[0],
            })
        if now - self._last_prune > 3600:
            store.prune(self.con, self.settings.get("history_hours", 24))
            self._last_prune = now

    def _top_processes(self, n: int = 8) -> list[dict]:
        groups: dict[str, list[float]] = {}
        alive = set()
        for proc in psutil.process_iter(["name"]):
            alive.add(proc.pid)
            cached = self._proc_cache.setdefault(proc.pid, proc)
            try:
                cpu = cached.cpu_percent(None) / 100.0
                rss = cached.memory_info().rss / 2**30
            except psutil.Error:
                continue
            name = (proc.info.get("name") or "?")
            if name.lower() in VM_PROCESSES:
                name = "Docker/WSL VM (all containers)"
            group = groups.setdefault(name, [0.0, 0.0, 0])
            group[0] += cpu
            group[1] += rss
            group[2] += 1
        for pid in list(self._proc_cache):
            if pid not in alive:
                del self._proc_cache[pid]
        ranked = sorted(groups.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))[:n]
        return [{"name": name, "cores": g[0], "mem_gb": g[1], "count": g[2]} for name, g in ranked
                if name != "System Idle Process"]

    # main loop ------------------------------------------------------------------
    def run_forever(self) -> None:
        log.info("daemon started (pid %d)", os.getpid())
        while True:
            try:
                self.tick()
                if time.time() - self._last_sample >= self.settings.get("sample_s", 5):
                    self._last_sample = time.time()
                    self.sample()
            except Exception:
                log.exception("daemon pass failed; continuing")
            time.sleep(TICK_S)


def main() -> int:
    home = paths.home()
    handler = RotatingFileHandler(home / "daemon.log", maxBytes=2_000_000, backupCount=3,
                                  encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler])
    lock = winsys.SingleInstance(home / "daemon.lock")
    if not lock.acquire():
        log.info("another daemon is running; exiting")
        return 0
    try:
        Daemon().run_forever()
    finally:
        winsys.keep_awake(False)
    return 0
