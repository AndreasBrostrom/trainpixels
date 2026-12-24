#!/usr/bin/env python3
"""TrainPixels: several trains travelling between stations at the same time.

Configuration (first found wins: ~/.config/trainpixels/, then src/):
  config.json   strip setup, colours and engine settings (MAX_TRAINS, ...)
  network.json  stations/platforms, portals (off-board areas) and how LEDs connect
  trains.d/     one JSON per train (id, name, speed, start, dwell, ...)
  utils.d/      util LED groups; enabled_on_init ones run at start, arrows are used by the network
"""
import argparse
import importlib.util
import os
import signal
import sys
import time

import cache
import commands
from config_loader import ConfigError, load_all
from engine import SPEED_LEVELS, Engine
from network import NetworkError
from pixels import create_pixels, make_color_lookup, rainbow, turn_off

SCRIPT_ROOT = os.path.dirname(os.path.abspath(__file__))


def boot_animation(*strips, frames=40):
    for f in range(frames):
        for pixels in strips:
            rainbow(pixels, f * 8, 0.2)
        time.sleep(0.05)
    turn_off(*strips)


def debug_ui_port(value):
    """Port for a --debug-ui / TRAINPIXELS_DEBUG_UI value, None when it is off."""
    if value.lower() in ("", "0", "false", "no", "off"):
        return None
    return int(value) if value.isdigit() and value != "1" else 8080


def parse_args():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--debug-ui", metavar="PORT", nargs="?", const="1", default=os.environ.get("TRAINPIXELS_DEBUG_UI", ""),
                    help="serve the debug web UI (live view) on PORT, default 8080; same as TRAINPIXELS_DEBUG_UI=1 or =PORT")
    return ap.parse_args()


def start_debug_ui(port, t_pixels, u_pixels, backend, engine):
    """Optional, read-only. A failure here never stops the trains."""
    try:
        server_path = os.path.join(os.path.dirname(SCRIPT_ROOT), "tools", "debug_ui", "server.py")
        spec = importlib.util.spec_from_file_location("trainpixels_debug_ui", server_path)
        debug_ui = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(debug_ui)
        debug_ui.start_server(t_pixels, u_pixels, backend=backend, engine=engine, port=port)
        print(f"  Debug UI: http://0.0.0.0:{port} (live view, {backend} LEDs)")
    except Exception as e:
        print(f"\033[93mWARNING: Debug UI could not start: {e}\033[0m")


def restore_speed(engine):
    """Go on with the speed from the last run, and save it when it changes."""
    speed = cache.load_speed()
    if speed in SPEED_LEVELS:
        engine.set_speed(speed)
    engine.save_speed = cache.save_speed


def start_commands(engine):
    """Numpad commands. A failure here never stops the trains."""
    try:
        commands.start_listener(engine)
    except OSError as e:
        print(f"\033[93mWARNING: Numpad commands not available: {e}\033[0m")


def _stop_on_sigterm(signum, frame):
    # systemd stops the service with SIGTERM: treat it like Ctrl+C so the LEDs are turned off
    raise KeyboardInterrupt


def main():
    args = parse_args()
    signal.signal(signal.SIGTERM, _stop_on_sigterm)
    print("\033[1mStarting TrainPixels\033[0m")
    try:
        data = load_all()
    except ConfigError as e:
        print(f"\033[91mERROR: {e}\033[0m")
        sys.exit(1)
    cfg = data["config"]
    for key, path in data["paths"].items():
        print(f"  {key:8} {path or '-'}")

    t_pixels, u_pixels, backend = create_pixels(cfg)
    color = make_color_lookup(cfg["COLOR_TABLE"])

    try:
        engine = Engine(data, t_pixels, u_pixels, color)
    except (NetworkError, ValueError, KeyError) as e:
        print(f"\033[91mERROR: invalid network/trains configuration: {e}\033[0m")
        sys.exit(1)
    if not engine.trains:
        print("\033[91mERROR: no trains found in trains.d\033[0m")
        sys.exit(1)
    if engine.network.unreachable:
        print(f"\033[93mWARNING: not connected to the rest of the network: {engine.network.unreachable}\033[0m")

    print(f"  Pixels: {cfg['TRACK_PIXEL_LENGTH']} on track, {cfg['UTIL_PIXEL_LENGTH']} on utils ({backend})")
    print(f"  Trains: {len(engine.trains)} defined, max {engine.max_trains} on the board")
    port = debug_ui_port(args.debug_ui)
    if port:
        start_debug_ui(port, t_pixels, u_pixels, backend, engine)
    print()

    try:
        boot_animation(t_pixels, u_pixels)

        print("\033[1mExecuting initialization utility functions...\033[0m")
        engine.lamps.run_init_utils()
        engine.lamps.set_status("status_indicator_green")

        print("\n\033[1mPlacing trains\033[0m")
        restore_speed(engine)
        engine.place_initial()
        start_commands(engine)
        print("\n\033[1mRunning\033[0m")
        engine.run()
    except KeyboardInterrupt:
        pass
    finally:
        turn_off(t_pixels, u_pixels)
        print("\nLEDs turned off. Goodbye!")


if __name__ == "__main__":
    main()
