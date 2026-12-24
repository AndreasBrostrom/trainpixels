#!/usr/bin/env python3
"""TrainPixels numpad controller.

Collects numpad keys and, on ENTER, writes them to the cache file for the control center.
Runs as a systemd service.
"""
import argparse
import logging
import os
import signal
import sys
import threading
import time


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--debug", action="store_true", help="verbose logging")
    return ap.parse_args()


if __name__ == "__main__":
    ARGS = parse_args()  # before evdev is needed, so --help always works

try:
    import evdev
    from evdev import InputDevice, ecodes
except ImportError as e:
    print(f"ERROR: Failed to import evdev: {e}")
    print("Install it in the virtual environment (pip install evdev) or system-wide (sudo apt-get install python3-evdev)")
    sys.exit(1)

import cache
import commands

logger = logging.getLogger(__name__)

ENTER = "ENTER"
NUMPAD_KEYS = {
    ecodes.KEY_KP0: "0",
    ecodes.KEY_KP1: "1",
    ecodes.KEY_KP2: "2",
    ecodes.KEY_KP3: "3",
    ecodes.KEY_KP4: "4",
    ecodes.KEY_KP5: "5",
    ecodes.KEY_KP6: "6",
    ecodes.KEY_KP7: "7",
    ecodes.KEY_KP8: "8",
    ecodes.KEY_KP9: "9",
    ecodes.KEY_KPSLASH: "/",
    ecodes.KEY_KPASTERISK: "*",
    ecodes.KEY_KPMINUS: "-",
    ecodes.KEY_KPPLUS: "+",
    ecodes.KEY_KPCOMMA: ",",
    ecodes.KEY_KPDOT: ".",
    ecodes.KEY_KPENTER: ENTER,
}


def find_numpad_devices():
    """All input devices that have at least one numpad key."""
    devices = []
    for path in evdev.list_devices():
        try:
            device = InputDevice(path)
            keys = device.capabilities().get(ecodes.EV_KEY, [])
        except PermissionError:
            logger.warning(f"Permission denied for device: {path}")
            continue
        except OSError as e:
            logger.debug(f"Error checking device {path}: {e}")
            continue
        if any(key in keys for key in NUMPAD_KEYS):
            logger.info(f"Found numpad device: {device.name} ({path})")
            devices.append(device)
        else:
            device.close()
    return devices


def write_command(command):
    """Hand a command to the control center, unless it still has to read the previous one. Returns True if written."""
    try:
        with open(cache.LOCK_FILE, "x") as f:
            f.write(str(os.getpid()))
    except FileExistsError:
        logger.warning(f"Cannot write input '{command}': the previous command has not been processed yet")
        return False
    except OSError as e:
        logger.error(f"Error creating lock file: {e}")
        return False
    cache.fix_ownership(cache.LOCK_FILE)

    try:
        with open(cache.CACHE_FILE, "w") as f:
            f.write(command)
    except OSError as e:
        logger.error(f"Error writing to cache file: {e}")
        cache.remove_file(cache.LOCK_FILE)
        return False
    cache.fix_ownership(cache.CACHE_FILE)
    # the lock stays: the control center removes it when it has read the command
    logger.info(f"Cache updated with input: '{command}'")
    return True


class NumpadController:
    def __init__(self):
        self.running = True
        self.current_input = ""
        self.devices = []
        self.lock = threading.Lock()

    def handle_key(self, key):
        with self.lock:
            if key != ENTER:
                self.current_input += key
                commands.show(commands.TYPING)
                logger.info(f"Key entered: '{key}', current input: '{self.current_input}'")
            elif self.current_input:
                if not write_command(self.current_input):
                    commands.show(commands.ERROR)
                self.current_input = ""

    def monitor_device(self, device):
        logger.info(f"Monitoring device: {device.name}")
        try:
            for event in device.read_loop():
                if not self.running:
                    break
                if event.type == ecodes.EV_KEY and event.value == 1 and event.code in NUMPAD_KEYS:  # 1 = pressed
                    self.handle_key(NUMPAD_KEYS[event.code])
        except OSError as e:
            if self.running:
                logger.warning(f"Device {device.name} disconnected: {e}")
        except Exception as e:
            if self.running:
                logger.error(f"Error monitoring device {device.name}: {e}")

    def start(self):
        """Start one thread per numpad device. Returns the threads (empty if there is no numpad)."""
        self.devices = find_numpad_devices()
        threads = [threading.Thread(target=self.monitor_device, args=(d,), daemon=True) for d in self.devices]
        for thread in threads:
            thread.start()
        return threads

    def run(self):
        """Returns False when no numpad is (or remains) connected."""
        while threads := self.start():
            time.sleep(1)
            while any(t.is_alive() for t in threads):
                time.sleep(1)
            logger.warning("All monitoring threads stopped, restarting...")
        logger.error("No input devices found with numpad support!")
        return False

    def stop(self):
        self.running = False
        for device in self.devices:
            try:
                device.close()
            except Exception as e:
                logger.debug(f"Error closing {device.path}: {e}")
        cache.remove_file(cache.LOCK_FILE)
        logger.info("Monitoring stopped")


def main(args):
    cache.setup("controller.log")
    if args.debug:
        logger.setLevel(logging.DEBUG)
    if os.geteuid() != 0:
        logger.warning("Not running as root, input devices may not be accessible. Use sudo ./start-controller.sh "
                       "or add your user to the input group: sudo usermod -a -G input $USER")

    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    logger.info(f"Starting TrainPixels Numpad Controller (cache: {cache.CACHE_DIR})")
    controller = NumpadController()
    try:
        if not controller.run():
            sys.exit(1)
    except KeyboardInterrupt:
        pass
    finally:
        controller.stop()


if __name__ == "__main__":
    main(ARGS)
