"""Windows pieces: keep the PC awake, single-instance lock, Task Scheduler registration."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

from labkit.jobqueue import paths

TASK_PATH = "\\ResearchPrograms\\"
TASK_NAME = "labkit_jobqueue"
_ES_CONTINUOUS, _ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001


def keep_awake(on: bool) -> None:
    """Stop the PC from sleeping while jobs run (the screen may still turn off)."""
    if os.name != "nt":
        return
    import ctypes
    flags = _ES_CONTINUOUS | (_ES_SYSTEM_REQUIRED if on else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(flags)


class SingleInstance:
    """File lock held for the life of the daemon; released by the OS if it dies."""

    def __init__(self, path: Path):
        self.path = path
        self.handle = None

    def acquire(self) -> bool:
        self.handle = open(self.path, "a+")
        try:
            if os.name == "nt":
                import msvcrt
                self.handle.seek(0)
                msvcrt.locking(self.handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            self.handle.close()
            self.handle = None
            return False
        return True


def pythonw() -> str:
    exe = Path(sys.executable)
    candidate = exe.with_name("pythonw.exe")
    return str(candidate if candidate.is_file() else exe)


def _powershell(script: str) -> subprocess.CompletedProcess:
    return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")


def install_task() -> str:
    """Register the daemon to start at logon and to be restarted if it is not running."""
    exe, repo = pythonw(), str(paths.REPO_ROOT)
    script = f"""
$ErrorActionPreference = 'Stop'
$action = New-ScheduledTaskAction -Execute '{exe}' -Argument '-m labkit.jobqueue daemon' -WorkingDirectory '{repo}'
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$every = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew -StartWhenAvailable `
    -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskPath '{TASK_PATH}' -TaskName '{TASK_NAME}' -Action $action `
    -Trigger @($logon, $every) -Settings $settings -Principal $principal `
    -Description 'labkit job queue daemon (python -m labkit.jobqueue)' -Force | Out-Null
Start-ScheduledTask -TaskPath '{TASK_PATH}' -TaskName '{TASK_NAME}'
"""
    out = _powershell(script)
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or out.stdout.strip())
    return f"{TASK_PATH}{TASK_NAME}"


def task_installed() -> bool:
    out = _powershell(f"Get-ScheduledTask -TaskPath '{TASK_PATH}' -TaskName '{TASK_NAME}' "
                      "-ErrorAction SilentlyContinue | Select-Object -ExpandProperty State")
    return bool(out.stdout.strip())


def start_task() -> bool:
    out = _powershell(f"Start-ScheduledTask -TaskPath '{TASK_PATH}' -TaskName '{TASK_NAME}'")
    return out.returncode == 0


def uninstall_task() -> None:
    _powershell(f"Unregister-ScheduledTask -TaskPath '{TASK_PATH}' -TaskName '{TASK_NAME}' "
                "-Confirm:$false -ErrorAction SilentlyContinue")


def open_console(title: str, args: list[str], cols: int = 150, lines: int = 50) -> None:
    """Open a new console window running python with args (for the monitor)."""
    if os.name == "nt":
        inner = f'mode con cols={cols} lines={lines} & "{sys.executable}" ' + " ".join(args)
        subprocess.Popen(f'start "{title}" cmd /c "{inner}"', shell=True,
                         cwd=str(paths.REPO_ROOT))
    else:
        subprocess.Popen([sys.executable, *args], cwd=str(paths.REPO_ROOT))


def monitor_running() -> bool:
    """True if a monitor window (python -m labkit.jobqueue top) is already open."""
    import psutil
    for proc in psutil.process_iter(["cmdline"]):
        cmd = " ".join(proc.info.get("cmdline") or [])
        if "labkit.jobqueue" in cmd and cmd.rstrip().endswith(" top"):
            return True
    return False


def ensure_monitor() -> bool:
    """Open the monitor window unless one is open. Returns True if a window was opened."""
    if monitor_running():
        return False
    open_console("Lab jobs", ["-m", "labkit.jobqueue", "top"])
    return True

