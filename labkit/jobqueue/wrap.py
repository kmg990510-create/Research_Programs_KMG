"""Runs a local step detached from the daemon and records its exit code in a file.

The daemon may restart while the step runs; the exit file lets it learn the result later.
Usage: python -m labkit.jobqueue.wrap EXIT_FILE LOG_FILE WORKDIR -- command...
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import time


def main(argv: list[str]) -> int:
    split = argv.index("--")
    exit_file, log_file, workdir = (Path(p) for p in argv[:split])
    command = argv[split + 1:]
    started = time.time()
    with open(log_file, "ab") as log:
        try:
            code = subprocess.run(command, cwd=workdir, stdout=log, stderr=subprocess.STDOUT,
                                  stdin=subprocess.DEVNULL).returncode
        except OSError as exc:
            log.write(f"jobqueue: cannot start {command[0]}: {exc}\n".encode())
            code = 127
    tmp = exit_file.with_suffix(".tmp")
    tmp.write_text(json.dumps({"exit_code": code, "started": started, "finished": time.time()}),
                   encoding="utf-8")
    tmp.replace(exit_file)
    return code


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
