#!/usr/bin/env python3
"""TrainPixels control center.

Reads commands written by the numpad controller and manages the TrainPixels services:
  *       restart all services
  **      reboot the system
Everything else is passed on to main.py, see commands.py:
  <code>  send a train off from the station with that code (network.json)
  + -     all trains one level faster / slower, +++ is three levels
  / +- -+ normal speed
  999     random colours on both strips for a while, then reset the board; again to stop
"""
import argparse
import logging
import signal
import subprocess
import sys
import time

import cache
import commands

logger = logging.getLogger(__name__)

# Restart order. The control center is last, since restarting it ends this process.
SERVICES = ["trainpixels-controller", "trainpixels-main", "trainpixels-controlcenter"]


def run_command(*cmd):
    """Run a system command. Returns True on success; failures are logged."""
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        logger.error(f"Error executing {' '.join(cmd)}: {e}")
        return False
    if result.returncode != 0:
        logger.error(f"Command failed: {' '.join(cmd)}: {result.stderr.strip()}")
        return False
    logger.info(f"Successfully executed: {' '.join(cmd)}")
    return True


def restart_all_services():
    for service in SERVICES:
        logger.info(f"Restarting service: {service}")
        run_command("systemctl", "restart", service)
        time.sleep(2)


def reboot_system():
    logger.critical("REBOOTING SYSTEM NOW!")
    if not (run_command("systemctl", "reboot") or run_command("reboot")):
        logger.critical("All reboot methods failed!")


COMMANDS = {"*": restart_all_services, "**": reboot_system}


def read_command():
    """Take the waiting command from the cache and release the lock. Returns "" if there is none."""
    try:
        with open(cache.CACHE_FILE) as f:
            command = f.read().strip()
    except FileNotFoundError:
        return ""
    if command:
        cache.remove_file(cache.CACHE_FILE)
        cache.remove_file(cache.LOCK_FILE)
    return command


def process_command(command):
    action = COMMANDS.get(command)
    if action:
        logger.info(f"Processing command: '{command}'")
        commands.show(commands.OK)
        time.sleep(1.5)  # let the lamp blink before the lights go out
        action()
        return
    try:
        commands.send(command)
        logger.info(f"Sent to the trains: '{command}'")
    except OSError as e:
        logger.error(f"Cannot send '{command}', are the trains running? ({e})")


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    cache.setup("controlcenter.log")
    signal.signal(signal.SIGTERM, lambda signum, frame: sys.exit(0))
    logger.info(f"Starting TrainPixels Control Center (monitoring {cache.CACHE_FILE})")
    try:
        while True:
            try:
                command = read_command()
                if command:
                    process_command(command)
            except Exception as e:
                logger.error(f"Error processing input: {e}")
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        logger.info("Control center stopping")


if __name__ == "__main__":
    main()
