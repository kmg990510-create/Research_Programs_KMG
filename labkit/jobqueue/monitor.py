"""Terminal monitor (``python -m labkit.jobqueue top``) and the one-shot ``status`` text.

Reads only the database the daemon fills, so it costs almost nothing to keep open.
"""

from __future__ import annotations

import json
import time

from rich.console import Group
from rich.live import Live
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from labkit.jobqueue import progress, store

ACTIVE = ("pending", "running")
STATE_STYLE = {"running": "bold cyan", "pending": "white", "done": "green", "failed": "bold red",
               "timeout": "red", "stopped": "yellow", "skipped": "dim", "cancelled": "dim"}
SPARK = " ▁▂▃▄▅▆▇█"


def fmt_dt(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    return f"{hours}h{rest // 60:02d}m" if hours else f"{rest // 60}m{rest % 60:02d}s"


def snapshot(con) -> dict:
    """Everything the monitor shows, as plain data."""
    now = time.time()
    daemon = store.get_meta(con, "daemon") or {}
    host = store.get_meta(con, "host") or {}
    budget = int(daemon.get("cores") or 0)
    rows = store.jobs(con)
    queues: dict[str, dict] = {}
    running, waiting, recent = [], [], []
    for row in rows:
        q = queues.setdefault(row["prefix"], {
            "prefix": row["prefix"], "state": row["queue_state"], "total": 0, "done": 0,
            "running": 0, "pending": 0, "bad": 0, "est_core_s": 0.0, "max_core_s": 0.0,
            "unknown_est": 0, "unknown_max": 0, "longest_est": 0.0, "longest_max": 0.0})
        q["total"] += 1
        hist = store.history(con, row["eta_key"]) if row["eta_key"] else []
        spec = json.loads(row["spec"])
        if row["state"] == "running":
            q["running"] += 1
            elapsed = now - row["started_at"]
            prog = json.loads(row["progress"]) if row["progress"] else None
            left = progress.estimate_left(elapsed, len(spec["steps"]), row["step_index"] or 0,
                                          prog, hist, row["timeout_s"])
            running.append({
                "id": row["id"], "queue": row["prefix"], "name": row["name"],
                "step": f"{(row['step_index'] or 0) + 1}/{len(spec['steps'])} "
                        f"{spec['steps'][row['step_index'] or 0]['name']}",
                "cores": row["cores"], "cpu_cores": row["cpu_cores"], "mem_gb": row["mem_gb"],
                "elapsed_s": elapsed, **left, "progress": prog,
                "fraction": progress.fraction(prog)})
            _add_left(q, row["cores"], left["est_s"], left["max_s"])
        elif row["state"] == "pending":
            q["pending"] += 1
            est = progress.estimate_job(hist, row["timeout_s"])
            waiting.append({"queue": row["prefix"], "name": row["name"], "cores": row["cores"],
                            "why": row["reason"] or "ready", "est_s": est["est_s"],
                            "max_s": est["max_s"]})
            _add_left(q, row["cores"], est["est_s"], est["max_s"])
        else:
            if row["state"] == "done":
                q["done"] += 1
            else:
                q["bad"] += 1
            if row["finished_at"]:
                recent.append({"queue": row["prefix"], "name": row["name"], "state": row["state"],
                               "reason": row["reason"], "finished": row["finished_at"],
                               "elapsed_s": (row["finished_at"] - row["started_at"])
                               if row["started_at"] else None})
    for q in queues.values():
        q["est_left_s"] = (max(q["est_core_s"] / budget, q["longest_est"])
                           if budget and q["running"] + q["pending"] else 0.0)
        q["max_left_s"] = (max(q["max_core_s"] / budget, q["longest_max"])
                           if budget and q["running"] + q["pending"] else 0.0)
    active = [q for q in queues.values() if q["running"] or q["pending"]]
    total = {
        "jobs": sum(q["total"] for q in active), "done": sum(q["done"] for q in active),
        "bad": sum(q["bad"] for q in active), "running": len(running), "pending": len(waiting),
        "est_left_s": (max(sum(q["est_core_s"] for q in active) / budget,
                           max([q["longest_est"] for q in active] or [0])) if budget and active else 0.0),
        "max_left_s": (max(sum(q["max_core_s"] for q in active) / budget,
                           max([q["longest_max"] for q in active] or [0])) if budget and active else 0.0),
        "unknown_est": sum(q["unknown_est"] for q in active),
        "unknown_max": sum(q["unknown_max"] for q in active),
    }
    recent.sort(key=lambda r: -r["finished"])
    return {"now": now, "daemon": daemon, "daemon_age_s": now - daemon.get("heartbeat", 0),
            "host": host, "budget": budget, "queues": list(queues.values()),
            "active_queues": active, "total": total, "running": running, "waiting": waiting,
            "recent": recent[:6],
            "allocated": sum(r["cores"] for r in running),
            "busy": sum(r["cpu_cores"] or 0 for r in running)}


def _add_left(q: dict, cores: int, est: float | None, mx: float | None) -> None:
    if est is None:
        q["unknown_est"] += 1
    else:
        q["est_core_s"] += est * cores
        q["longest_est"] = max(q["longest_est"], est)
    if mx is None:
        q["unknown_max"] += 1
    else:
        q["max_core_s"] += mx * cores
        q["longest_max"] = max(q["longest_max"], mx)


def _left_text(est: float, mx: float, unknown_est: int, unknown_max: int, n: int = 0) -> str:
    if n and unknown_est >= n:
        text = "est ?"
    else:
        text = f"est {fmt_dt(est)}" + (f" (+{unknown_est} without estimate)" if unknown_est else "")
    text += f" · max {fmt_dt(mx)}" + (f" (+{unknown_max} no limit)" if unknown_max else "")
    return text


def render(snap: dict) -> Group:
    parts = []
    age = snap["daemon_age_s"]
    head = Text()
    head.append("Lab jobs  ", style="bold")
    if snap["daemon"] and age < 30:
        head.append(f"daemon OK (pid {snap['daemon'].get('pid')})", style="green")
    else:
        head.append("daemon NOT RUNNING" + (f" (last seen {fmt_dt(age)} ago)" if snap["daemon"] else ""),
                    style="bold red")
    head.append(time.strftime("   %Y-%m-%d %H:%M:%S", time.localtime(snap["now"])), style="dim")
    parts.append(head)

    # cores and host
    budget, alloc = snap["budget"], snap["allocated"]
    bar = Text("Cores  ")
    for r in snap["running"]:
        bar.append("█" * r["cores"], style="cyan")
    bar.append("░" * max(0, budget - alloc), style="dim")
    bar.append(f"  {alloc}/{budget} allocated · jobs busy {snap['busy']:.1f} cores")
    parts.append(bar)
    host = snap["host"]
    if host:
        spark = "".join(SPARK[min(8, int(p / 12.5 + 0.5))] for p in host.get("percpu", []))
        line = Text("Host   ")
        line.append(spark, style="magenta")
        total_cpu = sum(host.get("percpu", [])) / max(1, len(host.get("percpu", [])))
        line.append(f"  CPU {total_cpu:.0f}% of {host.get('logical')} threads "
                    f"({host.get('physical')} cores) · RAM {host.get('mem_used_gb', 0):.1f}/"
                    f"{host.get('mem_total_gb', 0):.1f} GB")
        parts.append(line)

    tot = snap["total"]
    overall = Text("Overall  ", style="bold")
    if tot["jobs"]:
        frac = tot["done"] / tot["jobs"]
        overall.append("█" * int(frac * 30) + "░" * (30 - int(frac * 30)), style="green")
        overall.append(f"  {tot['done']}/{tot['jobs']} done · {tot['running']} running · "
                       f"{tot['pending']} waiting" + (f" · {tot['bad']} not ok" if tot["bad"] else ""))
        overall.append("   left: " + _left_text(tot["est_left_s"], tot["max_left_s"],
                                                tot["unknown_est"], tot["unknown_max"],
                                                tot["running"] + tot["pending"]))
    else:
        overall.append("no active queues", style="dim")
    parts.append(overall)

    if snap["active_queues"]:
        table = Table(title="Queues", title_justify="left", expand=True)
        for col in ("queue", "state", "done", "run", "wait", "time left"):
            table.add_column(col)
        for q in snap["active_queues"]:
            table.add_row(q["prefix"], q["state"], f"{q['done']}/{q['total']}"
                          + (f" ({q['bad']} not ok)" if q["bad"] else ""),
                          str(q["running"]), str(q["pending"]),
                          _left_text(q["est_left_s"], q["max_left_s"], q["unknown_est"],
                                     q["unknown_max"], q["running"] + q["pending"]))
        parts.append(table)

    if snap["running"]:
        table = Table(title="Running", title_justify="left", expand=True)
        for col in ("job", "step", "cores", "busy", "mem GB", "elapsed", "left"):
            table.add_column(col, overflow="fold", ratio=1 if col in ("job", "left") else None)
        table.add_column("progress", overflow="fold", ratio=3)
        for r in snap["running"]:
            prog = r["progress"] or {}
            text = prog.get("message") or ""
            if r["fraction"] is not None:
                text = f"{r['fraction'] * 100:.0f}% {prog.get('done')}/{prog.get('total')} " \
                       f"{prog.get('unit', '')} " + text
            if prog.get("stage"):
                text = f"[{prog['stage']}] " + text
            left = f"{fmt_dt(r['est_s'])} ({r['basis']})" if r["est_s"] is not None else "?"
            left += f" / max {fmt_dt(r['max_s'])}" if r["max_s"] is not None else ""
            table.add_row(f"{r['queue']}/{r['name']}", r["step"], str(r["cores"]),
                          f"{r['cpu_cores']:.1f}" if r["cpu_cores"] is not None else "-",
                          f"{r['mem_gb']:.1f}" if r["mem_gb"] is not None else "-",
                          fmt_dt(r["elapsed_s"]), left, Text(text))
        parts.append(table)

    if snap["waiting"]:
        table = Table(title=f"Waiting ({len(snap['waiting'])})", title_justify="left", expand=True)
        for col in ("job", "cores", "why", "expected", "max"):
            table.add_column(col)
        for w in snap["waiting"][:8]:
            table.add_row(f"{w['queue']}/{w['name']}", str(w["cores"]), Text(w["why"]),
                          fmt_dt(w["est_s"]) if w["est_s"] else "?", fmt_dt(w["max_s"]))
        if len(snap["waiting"]) > 8:
            table.add_row(f"... {len(snap['waiting']) - 8} more", "", "", "", "")
        parts.append(table)

    if host.get("top"):
        table = Table(title="Programs (whole PC)", title_justify="left", expand=True)
        for col in ("program", "cores busy", "mem GB", "processes"):
            table.add_column(col)
        for p in host["top"][:6]:
            table.add_row(p["name"], f"{p['cores']:.1f}", f"{p['mem_gb']:.1f}", str(p["count"]))
        for c in host.get("other_containers", [])[:4]:
            table.add_row(f"container {c['name']} (not a queue job)", f"{c['cores']:.1f}",
                          f"{c['mem_gb']:.1f}", "")
        parts.append(table)

    if snap["recent"]:
        table = Table(title="Finished", title_justify="left", expand=True)
        for col in ("job", "state", "took", "at", "reason"):
            table.add_column(col, overflow="fold")
        for r in snap["recent"]:
            table.add_row(f"{r['queue']}/{r['name']}", Text(r["state"], style=STATE_STYLE[r["state"]]),
                          fmt_dt(r["elapsed_s"]), time.strftime("%m-%d %H:%M", time.localtime(r["finished"])),
                          Text(r["reason"] or ""))
        parts.append(table)
    parts.append(Text("est = median of earlier jobs with the same eta_key, or extrapolated progress; "
                      "max = until timeouts; queue totals pack core-time into the budget.  Ctrl+C to close.",
                      style="dim"))
    return Group(*parts)


def top(refresh_s: float = 2.0) -> None:
    con = store.connect()
    try:
        with Live(Panel(render(snapshot(con))), auto_refresh=False, screen=True) as live:
            while True:
                time.sleep(refresh_s)
                live.update(Panel(render(snapshot(con))), refresh=True)
    except KeyboardInterrupt:
        pass
