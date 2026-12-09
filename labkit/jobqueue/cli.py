"""Command line: python -m labkit.jobqueue <command>.

  install            register the daemon with Task Scheduler (starts at logon) and start it
  submit FILE        add a queue file's jobs (again with the same prefix = add new jobs only)
                     and open the monitor window if none is open (--no-monitor: don't)
  top                live monitor in this console;  monitor = open it in a new window
  status             one-shot overview (--prefix P lists that queue's jobs)
  stop --prefix P    cancel waiting jobs (--now also stops running ones; --job J for one job)
  pause / resume     hold or release a queue's waiting jobs
  config             show or set the machine budget (--cores N, --memory-gb G)
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

from labkit.jobqueue import paths, spec, store, winsys


def _console():
    from rich.console import Console
    return Console()


def ensure_daemon(con) -> str:
    daemon = store.get_meta(con, "daemon") or {}
    if time.time() - daemon.get("heartbeat", 0) < 30:
        return "daemon running"
    if winsys.task_installed():
        winsys.start_task()
        return "daemon was not running; started it via Task Scheduler"
    return "daemon NOT running: run  python -m labkit.jobqueue install  once"


def cmd_submit(args) -> int:
    settings = paths.load_settings()
    budget = int(settings.get("cores") or paths.default_cores())
    only = [x.strip() for x in args.only.split(",")] if args.only else None
    queue = spec.load_queue(args.file, prefix=args.prefix, only=only)
    con = store.connect()
    existing_queue = store.queue_by_prefix(con, queue["prefix"])
    known = {r["name"] for r in store.jobs(con, existing_queue["id"])} if existing_queue else set()
    new_jobs = [job for job in queue["jobs"] if job["name"] not in known]
    problems = spec.preflight(dict(queue, jobs=new_jobs), budget)
    skipped = {}
    for job in new_jobs:
        run_dir = Path(job["run_dir"])
        if not run_dir.exists():
            continue
        result = run_dir / "_jobqueue" / "result.json"
        if result.is_file() and json.loads(result.read_text(encoding="utf-8")).get("state") == "done":
            skipped[job["name"]] = "already done in an earlier submission"
        else:
            problems.append(f"job {job['name']}: {run_dir} already exists (use a new --prefix)")
    if problems:
        print("Not submitted:")
        for problem in problems:
            print("  -", problem)
        return 1
    print(f"queue {queue['prefix']} ({Path(queue['source']).name}), budget {budget} cores")
    for job in queue["jobs"]:
        mark = ("already queued" if job["name"] in known else
                "skip: " + skipped[job["name"]] if job["name"] in skipped else "new")
        steps = ", ".join(s["name"] for s in job["steps"])
        limit = f"{job['timeout_minutes']:.0f} min" if job["timeout_minutes"] else "no limit"
        after = f" after {','.join(job['after'])}" if job["after"] else ""
        print(f"  {job['name']:<28} {job['cores']} cores  {limit:<10} [{steps}]{after}  ({mark})")
    if args.dry_run:
        print("dry run: nothing submitted")
        return 0
    _, added = store.add_queue(con, queue, skipped)
    print(f"added {len(added)} job(s). {ensure_daemon(con)}")
    if added and not args.no_monitor:
        print("monitor window opened" if winsys.ensure_monitor() else "monitor window already open")
    return 0


def cmd_status(args) -> int:
    from labkit.jobqueue import monitor
    con = store.connect()
    console = _console()
    console.print(monitor.render(monitor.snapshot(con)))
    if args.prefix:
        queue = store.queue_by_prefix(con, args.prefix)
        if not queue:
            print(f"no queue {args.prefix}")
            return 1
        for row in store.jobs(con, queue["id"]):
            took = ""
            if row["started_at"]:
                end = row["finished_at"] or time.time()
                took = monitor.fmt_dt(end - row["started_at"])
            print(f"  {row['name']:<28} {row['state']:<9} {took:>8}  {row['reason'] or ''}")
    return 0


def _stop(args) -> int:
    con = store.connect()
    queue = store.queue_by_prefix(con, args.prefix)
    if not queue:
        print(f"no queue {args.prefix}")
        return 1
    with store.transaction(con):
        if args.job:
            row = con.execute("SELECT * FROM jobs WHERE queue_id=? AND name=?",
                              (queue["id"], args.job)).fetchone()
            if not row:
                print(f"no job {args.job} in {args.prefix}")
                return 1
            if row["state"] == "pending":
                con.execute("UPDATE jobs SET state='cancelled', reason='cancelled by user', "
                            "finished_at=? WHERE id=? AND state='pending'", (time.time(), row["id"]))
            elif row["state"] == "running":
                con.execute("UPDATE jobs SET stop_request='now' WHERE id=?", (row["id"],))
            print(f"{args.job}: {row['state']} -> stop requested")
            return 0
        n = con.execute("UPDATE jobs SET state='cancelled', reason='cancelled by user', "
                        "finished_at=? WHERE queue_id=? AND state='pending'",
                        (time.time(), queue["id"])).rowcount
        con.execute("UPDATE queues SET state='cancelled' WHERE id=?", (queue["id"],))
        m = 0
        if args.now:
            m = con.execute("UPDATE jobs SET stop_request='now' WHERE queue_id=? AND state='running'",
                            (queue["id"],)).rowcount
    print(f"{args.prefix}: {n} waiting job(s) cancelled"
          + (f", {m} running job(s) will be stopped" if args.now else
             "; running jobs finish normally (add --now to stop them)"))
    return 0


def _set_queue_state(prefix: str, state: str) -> int:
    con = store.connect()
    n = con.execute("UPDATE queues SET state=? WHERE prefix=?", (state, prefix)).rowcount
    print(f"{prefix}: {state}" if n else f"no queue {prefix}")
    return 0 if n else 1


def cmd_config(args) -> int:
    settings = paths.load_settings()
    if args.cores is not None:
        settings["cores"] = args.cores or None
    if args.memory_gb is not None:
        settings["memory_gb"] = args.memory_gb or None
    if args.cores is not None or args.memory_gb is not None:
        paths.save_settings(settings)
    cores = settings.get("cores") or f"{paths.default_cores()} (default: physical cores - 1)"
    memory = settings.get("memory_gb") or "90% of Docker memory (default)"
    print(f"cores budget : {cores}\nmemory budget: {memory} GB\nstate        : {paths.home()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m labkit.jobqueue", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("install")
    sub.add_parser("uninstall")
    sub.add_parser("daemon")
    p = sub.add_parser("submit")
    p.add_argument("file")
    p.add_argument("--prefix")
    p.add_argument("--only", help="comma-separated job names")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-monitor", action="store_true", help="do not open the monitor window")
    sub.add_parser("top")
    sub.add_parser("monitor")
    p = sub.add_parser("status")
    p.add_argument("--prefix")
    p = sub.add_parser("stop")
    p.add_argument("--prefix", required=True)
    p.add_argument("--job")
    p.add_argument("--now", action="store_true")
    for name in ("pause", "resume"):
        sub.add_parser(name).add_argument("--prefix", required=True)
    p = sub.add_parser("config")
    p.add_argument("--cores", type=int, help="0 = default")
    p.add_argument("--memory-gb", type=float, help="0 = default")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        if args.command == "daemon":
            from labkit.jobqueue import daemon
            return daemon.main()
        if args.command == "install":
            print("registered and started", winsys.install_task())
            return 0
        if args.command == "uninstall":
            winsys.uninstall_task()
            print("task removed (running jobs are not touched)")
            return 0
        if args.command == "submit":
            return cmd_submit(args)
        if args.command == "top":
            from labkit.jobqueue import monitor
            monitor.top()
            return 0
        if args.command == "monitor":
            winsys.open_console("Lab jobs", ["-m", "labkit.jobqueue", "top"])
            return 0
        if args.command == "status":
            return cmd_status(args)
        if args.command == "stop":
            return _stop(args)
        if args.command in ("pause", "resume"):
            return _set_queue_state(args.prefix, "paused" if args.command == "pause" else "active")
        if args.command == "config":
            return cmd_config(args)
    except spec.QueueError as exc:
        print(f"queue file problem: {exc}")
        return 1
    return 0
