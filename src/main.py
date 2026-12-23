#!/usr/bin/env python3
"""TrainPixels: several trains travelling between stations at the same time.

Configuration (first found wins: ~/.config/trainpixels/, then src/):
  config.json   strip setup, colours and engine settings (MAX_TRAINS, ...)
  network.json  stations/platforms, portals (off-board areas) and how LEDs connect
  trains.d/     one JSON per train (id, name, speed, start, dwell, ...)
  utils.d/      util LED groups; enabled_on_init ones run at start, arrows are used by the network

Options:
  --debug-ui[=PORT]   serve the debug web UI (live view) on PORT (default 8080).
                      Same as TRAINPIXELS_DEBUG_UI=1|PORT.
"""
import importlib.util
import os
import signal
import sys
import time

from config_loader import ConfigError, load_all
from engine import Engine
from network import NetworkError
from pixels import create_pixels, make_color_lookup

SCRIPT_ROOT = os.path.dirname(os.path.abspath(__file__))


def wheel(pos):
    if pos < 85:
        return (int(pos * 3), int(255 - pos * 3), 0)
    if pos < 170:
        pos -= 85
        return (int(255 - pos * 3), 0, int(pos * 3))
    pos -= 170
    return (0, int(pos * 3), int(255 - pos * 3))


def boot_animation(t_pixels, length, frames=40):
    for f in range(frames):
        for i in range(length):
            r, g, b = wheel(((i * 256 // length) + f * 8) & 255)
            t_pixels[i] = (int(r * 0.2), int(g * 0.2), int(b * 0.2))
        t_pixels.show()
        time.sleep(0.05)
    t_pixels.fill((0, 0, 0))
    t_pixels.show()


def debug_ui_port():
    value = os.environ.get("TRAINPIXELS_DEBUG_UI", "")
    for arg in sys.argv[1:]:
        if arg == "--debug-ui":
            value = "1"
        elif arg.startswith("--debug-ui="):
            value = arg.split("=", 1)[1]
    if value.lower() in ("", "0", "false", "no", "off"):
        return None
    return int(value) if value.isdigit() and value != "1" else 8080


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


def _stop_on_sigterm(signum, frame):
    # systemd stops the service with SIGTERM: treat it like Ctrl+C so the LEDs are turned off
    raise KeyboardInterrupt


def main():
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
    port = debug_ui_port()
    if port:
        start_debug_ui(port, t_pixels, u_pixels, backend, engine)
    print()

    try:
        engine.set_status("status_indicator_yellow")
        boot_animation(t_pixels, cfg["TRACK_PIXEL_LENGTH"])

        init = [u for u in data["utils"] if u.get("enabled_on_init")]
        print(f"\033[1mExecuting {len(init)} initialization utility functions...\033[0m")
        for u in init:
            engine.run_util(u["id"])
        engine.set_status("status_indicator_green")

        print("\n\033[1mPlacing trains\033[0m")
        engine.place_initial()
        print("\n\033[1mRunning\033[0m")
        engine.run()
    except KeyboardInterrupt:
        pass
    finally:
        t_pixels.fill((0, 0, 0))
        t_pixels.show()
        u_pixels.fill((0, 0, 0))
        u_pixels.show()
        print("\nLEDs turned off. Goodbye!")


if __name__ == "__main__":
    main()
