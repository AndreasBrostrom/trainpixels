#!/usr/bin/env python3
"""
TrainPixels debug web UI server (standard library only).

Two ways to run it:

  1. Simulation (no LEDs needed):
         python3 tools/debug_ui/server.py [--port 8080] [--host 127.0.0.1]
     Runs the real train engine (src/engine.py) with dummy LEDs. The UI can pause it, change
     the speed and the number of trains, and reload the config files (network.json, trains.d, ...).

  2. Live, inside main.py (read-only):
         ./start.sh --debug-ui            (port 8080)
         ./start.sh --debug-ui=9000
     or TRAINPIXELS_DEBUG_UI=1 / TRAINPIXELS_DEBUG_UI=9000. Shows the real LED buffers and train
     state, on hardware or with dummy LEDs. Without the flag main.py does not start this server.

Endpoints:
  GET  /               the UI
  GET  /api/layout     layout.json (built from Spårplan.xlsx by build_layout.py)
  GET  /api/network    network.json, train definitions and config in use
  GET  /api/state      LED buffers + engine snapshot (trains, stations, reservations, log)
  POST /api/control    simulation only: {"action": "pause"|"resume"|"speed"|"max_trains"|"numpad"|"reset", "value": ...}
"""
import argparse
import json
import mimetypes
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(REPO_ROOT, "src")
STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css"}


def _read_pixels(pixels):
    if pixels is None:
        return []
    out = []
    try:
        n = len(pixels)
    except TypeError:
        n = getattr(pixels, "num_pixels", 0)
    for i in range(n):
        try:
            v = pixels[i]
        except Exception:
            v = (0, 0, 0)
        if isinstance(v, int):  # packed 0xRRGGBB
            v = ((v >> 16) & 255, (v >> 8) & 255, v & 255)
        out.append([int(v[0]), int(v[1]), int(v[2])])
    return out


class _State:
    """What the HTTP handler serves. `sim` is set when this server runs its own engine."""
    def __init__(self):
        self.track_pixels = None
        self.util_pixels = None
        self.backend = None
        self.engine = None
        self.data = None
        self.sim = None
        self.started = time.time()


def _make_handler(state: _State):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # keep main.py console clean
            pass

        def _send(self, code, body, ctype="application/json; charset=utf-8"):
            if isinstance(body, (dict, list)):
                body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            elif isinstance(body, str):
                body = body.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            try:
                if path in STATIC_FILES:
                    fp = os.path.join(HERE, STATIC_FILES[path])
                    with open(fp, "rb") as f:
                        ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
                        if ctype.startswith("text") or ctype.endswith("javascript"):
                            ctype += "; charset=utf-8"
                        self._send(200, f.read(), ctype)
                elif path == "/api/layout":
                    with open(os.path.join(HERE, "layout.json"), "rb") as f:
                        self._send(200, f.read())
                elif path == "/api/network":
                    data = state.data or {}
                    self._send(200, {
                        "network": data.get("network"),
                        "trains": data.get("trains", []),
                        "config": data.get("config", {}),
                        "paths": data.get("paths", {}),
                    })
                elif path == "/api/state":
                    engine = state.engine
                    self._send(200, {
                        "mode": "simulation" if state.sim else "live",
                        "backend": state.backend,
                        "controls": bool(state.sim),
                        "uptime": time.time() - state.started,
                        "track": _read_pixels(state.track_pixels),
                        "util": _read_pixels(state.util_pixels),
                        "engine": engine.snapshot() if engine else None,
                        "error": state.sim.error if state.sim else None,
                    })
                else:
                    self._send(404, {"error": "not found"})
            except FileNotFoundError as e:
                self._send(500, {"error": f"missing file: {os.path.basename(e.filename or '')}"})
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            if self.path.split("?", 1)[0] != "/api/control":
                return self._send(404, {"error": "not found"})
            if not state.sim:
                return self._send(403, {"error": "read-only: controls only work in the simulation"})
            try:
                length = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(length) or b"{}")
                self._send(200, state.sim.control(req.get("action"), req.get("value")))
            except (ValueError, KeyError) as e:
                self._send(400, {"error": str(e)})
    return Handler


def start_server(track_pixels=None, util_pixels=None, backend=None, engine=None, port=8080, host="0.0.0.0", state=None):
    """Start the UI in a daemon thread. Returns the server (call .shutdown() to stop)."""
    if state is None:
        state = _State()
        state.track_pixels, state.util_pixels, state.backend, state.engine = track_pixels, util_pixels, backend, engine
        if engine is not None:
            state.data = engine.source_data
    httpd = ThreadingHTTPServer((host, port), _make_handler(state))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="trainpixels-debug-ui", daemon=True).start()
    return httpd


class Simulation:
    """Runs src/engine.py with dummy LEDs in a background thread."""

    def __init__(self, state: _State):
        if SRC_DIR not in sys.path:
            sys.path.insert(0, SRC_DIR)
        self.state = state
        self.error = None
        self.stop_event = None
        self.thread = None
        self.speed = 1.0
        self.max_trains = None
        self.load()

    def load(self):
        from config_loader import load_all
        from engine import Engine
        from pixels import create_pixels, make_color_lookup

        self.stop()
        self.error = None
        try:
            data = load_all()
            t, u, backend = create_pixels(data["config"], force_dummy=True, quiet=True)
            color = make_color_lookup(data["config"]["COLOR_TABLE"])
            engine = Engine(data, t, u, color, log=lambda m: None)
            engine.time_scale = self.speed
            if self.state.engine:
                engine.speed = self.state.engine.speed   # kept, as on the Pi
            if self.max_trains:
                engine.max_trains = self.max_trains
            engine.lamps.set_status("status_indicator_yellow")
            engine.lamps.run_init_utils()
            engine.lamps.set_status("status_indicator_green")
            engine.place_initial()
        except Exception as e:  # show config mistakes in the UI instead of crashing
            self.error = f"{type(e).__name__}: {e}"
            print(f"ERROR: {self.error}")
            return
        st = self.state
        st.track_pixels, st.util_pixels, st.backend, st.engine, st.data = t, u, "dummy", engine, data
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=engine.run, kwargs={"stop_event": self.stop_event}, daemon=True)
        self.thread.start()

    def stop(self):
        if self.stop_event:
            self.stop_event.set()
            self.thread.join(timeout=2)
        self.stop_event = None

    def control(self, action, value=None):
        engine = self.state.engine
        if action == "reset":
            self.load()
            return {"ok": self.error is None, "error": self.error}
        if engine is None:
            raise ValueError("engine not running (fix the config and reset)")
        with engine.lock:
            if action == "pause":
                engine.paused = True
            elif action == "resume":
                engine.paused = False
            elif action == "speed":
                self.speed = max(0.1, min(100.0, float(value)))
                engine.time_scale = self.speed
            elif action == "numpad":   # a command, or "typing" for the lamp
                import commands
                if value in ("*", "**"):   # restart and reboot: the control center's job on the Pi
                    engine.reset()
                    value = commands.OK
                commands.handle(engine, str(value))
            elif action == "max_trains":
                self.max_trains = max(0, int(value))
                engine.max_trains = self.max_trains
            else:
                raise ValueError(f"unknown action {action!r}")
        return {"ok": True}


def main():
    ap = argparse.ArgumentParser(description="TrainPixels debug web UI (simulation)")
    ap.add_argument("--port", type=int, default=8080, help="default 8080")
    ap.add_argument("--host", default="127.0.0.1", help="default 127.0.0.1 (this machine only); use 0.0.0.0 to allow other machines")
    args = ap.parse_args()
    state = _State()
    state.sim = Simulation(state)
    httpd = start_server(port=args.port, host=args.host, state=state)
    shown = "localhost" if args.host in ("127.0.0.1", "0.0.0.0") else args.host
    print(f"TrainPixels debug UI (simulation) on http://{shown}:{args.port}")
    print("Press Ctrl+C to stop")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        state.sim.stop()
        httpd.shutdown()


if __name__ == "__main__":
    main()
