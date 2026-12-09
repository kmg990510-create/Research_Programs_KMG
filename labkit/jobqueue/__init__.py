"""Job queue for long calculations on one PC.

A resident daemon runs queued jobs (Docker containers or local commands) within a
machine-wide core and memory budget, keeps their state in SQLite, and records
resource use and progress for the terminal monitor (``python -m labkit.jobqueue top``).
It knows nothing about any calculation method: what a job runs and how its
progress is read are given by the queue file.
"""
