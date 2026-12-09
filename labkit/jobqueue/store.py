"""SQLite state shared by the daemon (writer of job states) and the CLI/monitor."""

from __future__ import annotations

from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
import time
from typing import Iterator

from labkit.jobqueue import paths

# pending -> running -> done | failed | timeout | stopped ; pending -> skipped | cancelled
FINAL_STATES = ("done", "failed", "timeout", "stopped", "skipped", "cancelled")
BAD_STATES = ("failed", "timeout", "stopped", "skipped", "cancelled")

SCHEMA = """
CREATE TABLE IF NOT EXISTS queues (
    id INTEGER PRIMARY KEY, prefix TEXT UNIQUE NOT NULL, name TEXT, source TEXT, root TEXT,
    priority INTEGER DEFAULT 0, state TEXT DEFAULT 'active', python_path TEXT,
    submitted_at REAL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY, queue_id INTEGER NOT NULL, name TEXT NOT NULL, seq INTEGER,
    state TEXT NOT NULL, reason TEXT, cores INTEGER, memory_gb REAL, timeout_s REAL,
    after TEXT, spec TEXT, run_dir TEXT, eta_key TEXT,
    step_index INTEGER DEFAULT 0, step_started_at REAL, handle TEXT,
    started_at REAL, finished_at REAL, exit_code INTEGER, stop_request TEXT,
    progress TEXT, cpu_cores REAL, mem_gb REAL, sampled_at REAL,
    UNIQUE(queue_id, name)
);
CREATE TABLE IF NOT EXISTS job_samples (ts REAL, job_id INTEGER, cpu_cores REAL, mem_gb REAL);
CREATE TABLE IF NOT EXISTS host_samples (ts REAL, cpu_pct REAL, mem_used_gb REAL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS job_samples_ts ON job_samples(ts);
CREATE INDEX IF NOT EXISTS host_samples_ts ON host_samples(ts);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    con = sqlite3.connect(str(path or paths.db_path()), timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=30000")
    con.executescript(SCHEMA)
    return con


@contextmanager
def transaction(con: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


def set_meta(con: sqlite3.Connection, key: str, value) -> None:
    con.execute("INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, json.dumps(value)))


def get_meta(con: sqlite3.Connection, key: str, default=None):
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default


def add_queue(con: sqlite3.Connection, queue: dict, skipped: dict[str, str]) -> tuple[int, list[str]]:
    """Insert a queue, or append its new jobs to an existing queue with the same prefix.

    Returns (queue id, names of jobs added). Jobs already in the queue are left alone.
    """
    now = time.time()
    with transaction(con):
        row = con.execute("SELECT id FROM queues WHERE prefix=?", (queue["prefix"],)).fetchone()
        if row:
            queue_id = row["id"]
            con.execute("UPDATE queues SET source=?, priority=?, python_path=?, "
                        "state=CASE WHEN state='cancelled' THEN 'active' ELSE state END WHERE id=?",
                        (queue["source"], queue["priority"], json.dumps(queue["python_path"]),
                         queue_id))
        else:
            queue_id = con.execute(
                "INSERT INTO queues(prefix, name, source, root, priority, python_path, submitted_at)"
                " VALUES(?,?,?,?,?,?,?)",
                (queue["prefix"], queue["name"], queue["source"], queue["root"],
                 queue["priority"], json.dumps(queue["python_path"]), now)).lastrowid
        existing = {r["name"] for r in con.execute("SELECT name FROM jobs WHERE queue_id=?",
                                                    (queue_id,))}
        seq0 = con.execute("SELECT COALESCE(MAX(seq), -1) FROM jobs WHERE queue_id=?",
                           (queue_id,)).fetchone()[0] + 1
        added = []
        for job in queue["jobs"]:
            if job["name"] in existing:
                continue
            state, reason = ("skipped", skipped[job["name"]]) if job["name"] in skipped else ("pending", None)
            timeout_s = job["timeout_minutes"] * 60 if job["timeout_minutes"] else None
            con.execute(
                "INSERT INTO jobs(queue_id, name, seq, state, reason, cores, memory_gb, timeout_s,"
                " after, spec, run_dir, eta_key, finished_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (queue_id, job["name"], seq0 + len(added), state, reason, job["cores"],
                 job["memory_gb"], timeout_s, json.dumps(job["after"]), json.dumps(job),
                 job["run_dir"], job["eta_key"], now if state == "skipped" else None))
            added.append(job["name"])
    return queue_id, added


def queues(con: sqlite3.Connection) -> list[sqlite3.Row]:
    return con.execute("SELECT * FROM queues ORDER BY priority DESC, submitted_at").fetchall()


def jobs(con: sqlite3.Connection, queue_id: int | None = None) -> list[sqlite3.Row]:
    sql = ("SELECT jobs.*, queues.prefix, queues.priority, queues.state AS queue_state, "
           "queues.submitted_at FROM jobs JOIN queues ON queues.id = jobs.queue_id")
    if queue_id is not None:
        return con.execute(sql + " WHERE queue_id=? ORDER BY seq", (queue_id,)).fetchall()
    return con.execute(sql + " ORDER BY queues.priority DESC, queues.submitted_at, seq").fetchall()


def queue_by_prefix(con: sqlite3.Connection, prefix: str) -> sqlite3.Row | None:
    return con.execute("SELECT * FROM queues WHERE prefix=?", (prefix,)).fetchone()


def update_job(con: sqlite3.Connection, job_id: int, **fields) -> None:
    if not fields:
        return
    cols = ", ".join(f"{key}=?" for key in fields)
    values = [json.dumps(v) if isinstance(v, (dict, list)) else v for v in fields.values()]
    con.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*values, job_id))


def history(con: sqlite3.Connection, eta_key: str) -> list[float]:
    rows = con.execute("SELECT finished_at - started_at AS dt FROM jobs WHERE eta_key=? AND "
                       "state='done' AND started_at IS NOT NULL ORDER BY finished_at DESC LIMIT 20",
                       (eta_key,)).fetchall()
    return [row["dt"] for row in rows if row["dt"] and row["dt"] > 0]


def prune(con: sqlite3.Connection, keep_hours: float) -> None:
    cutoff = time.time() - keep_hours * 3600
    con.execute("DELETE FROM job_samples WHERE ts < ?", (cutoff,))
    con.execute("DELETE FROM host_samples WHERE ts < ?", (cutoff,))
