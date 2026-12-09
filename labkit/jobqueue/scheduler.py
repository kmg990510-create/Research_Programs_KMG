"""Which waiting jobs may start now. Pure functions, no I/O."""

from __future__ import annotations

from labkit.jobqueue.store import BAD_STATES


def dependency_state(after: list[str], states: dict[str, str]) -> tuple[str, str | None]:
    """'ready', 'wait', or 'blocked' (with the dependency that ended badly)."""
    for dep in after:
        state = states.get(dep)
        if state in BAD_STATES:
            return "blocked", dep
    if all(states.get(dep) == "done" for dep in after):
        return "ready", None
    return "wait", None


def plan_starts(budget_cores: int, budget_mem_gb: float | None, used_cores: int,
                used_mem_gb: float, candidates: list[dict]) -> tuple[list[int], dict[int, str]]:
    """Pick jobs to start from ready candidates in queue order.

    The first ready job that does not fit reserves the machine: nothing after it starts,
    so small jobs cannot keep a large one waiting forever.
    candidates: dicts with id, cores, memory_gb (None = not counted).
    Returns (ids to start, {id: why it waits}).
    """
    free_cores = budget_cores - used_cores
    free_mem = None if budget_mem_gb is None else budget_mem_gb - used_mem_gb
    starts: list[int] = []
    waiting: dict[int, str] = {}
    blocked_by = None
    for job in candidates:
        if blocked_by is not None:
            waiting[job["id"]] = f"behind {blocked_by}"
            continue
        mem = job.get("memory_gb") or 0.0
        fits_cores = job["cores"] <= free_cores
        fits_mem = free_mem is None or mem <= free_mem
        if fits_cores and fits_mem:
            starts.append(job["id"])
            free_cores -= job["cores"]
            if free_mem is not None:
                free_mem -= mem
        else:
            waiting[job["id"]] = "cores" if not fits_cores else "memory"
            blocked_by = job.get("name", job["id"])
    return starts, waiting
