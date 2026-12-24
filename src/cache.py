"""Shared by the numpad controller, the control center and main.py: cache files and logging.

The controller writes a command to CACHE_FILE and creates LOCK_FILE; the control center removes
both when it has read the command. These two run as root, so files are handed back to the user in
SUDO_USER (set by sudo and by the systemd units).
"""
import logging
import logging.handlers
import os
import pwd
import sys

SUDO_USER = os.environ.get("SUDO_USER") if os.geteuid() == 0 else None
CACHE_DIR = os.path.join(os.path.expanduser(f"~{SUDO_USER or ''}"), ".cache", "trainpixels")
CACHE_FILE = os.path.join(CACHE_DIR, "numpad_input")
LOCK_FILE = os.path.join(CACHE_DIR, "numpad_input.lock")
SPEED_FILE = os.path.join(CACHE_DIR, "speed")          # global train speed, kept between runs
MAIN_SOCKET = os.path.join(CACHE_DIR, "main.sock")  # commands for main.py, see commands.py

logger = logging.getLogger(__name__)


def fix_ownership(path):
    """Give a file created as root to the user who started the program."""
    if not SUDO_USER:
        return
    try:
        user = pwd.getpwnam(SUDO_USER)
        os.chown(path, user.pw_uid, user.pw_gid)
    except (KeyError, OSError) as e:
        logger.warning(f"Could not set ownership of {path}: {e}")


def remove_file(path):
    """Delete a file; it is fine if it does not exist."""
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        logger.error(f"Error removing {path}: {e}")


def make_dir():
    os.makedirs(CACHE_DIR, exist_ok=True)
    fix_ownership(CACHE_DIR)


def load_speed():
    """The saved speed, or None if there is none (or it cannot be read)."""
    try:
        with open(SPEED_FILE) as f:
            return float(f.read())
    except (OSError, ValueError):
        return None


def save_speed(speed):
    """Written to a new file first, so a power cut cannot leave half a file."""
    try:
        make_dir()
        new = SPEED_FILE + ".new"
        with open(new, "w") as f:
            f.write(str(speed))
            f.flush()
            os.fsync(f.fileno())
        fix_ownership(new)
        os.replace(new, SPEED_FILE)
    except OSError as e:
        logger.warning(f"Could not save the speed: {e}")


def setup(log_name):
    """Create the cache directory and log to stdout and CACHE_DIR/log_name."""
    make_dir()
    log_file = os.path.join(CACHE_DIR, log_name)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[logging.handlers.RotatingFileHandler(log_file, maxBytes=1_000_000, backupCount=1), logging.StreamHandler(sys.stdout)],
    )
    fix_ownership(log_file)
