"""Process contract shared by the launcher, watchdog and core."""
import os
from pathlib import Path

RESTART_EXIT_CODE = 100
CORE_ALREADY_RUNNING_EXIT_CODE = 101
WATCHDOG_PID_ENV = "SUZU_WATCHDOG_PID"


def background_python(executable: str) -> str:
    """With CREATE_NO_WINDOW, console Python gives ordinary children a windowless console."""
    path = Path(executable)
    if os.name == "nt" and path.name.lower() == "pythonw.exe":
        console_python = path.with_name("python.exe")
        if console_python.is_file():
            return str(console_python)
    return executable
