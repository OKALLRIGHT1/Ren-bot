"""Keep device operations on the desktop that owns the session."""
import sys


def independent_brain() -> bool:
    return "--brain-server" in sys.argv[1:]


def local_capture_allowed() -> bool:
    return not independent_brain()
