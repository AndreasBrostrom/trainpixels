#!/usr/bin/env python3
"""
TrainPixels debug web UI server (standard library only).

Two ways to run it:

  1. Standalone (no LEDs, no main.py):
         python3 tools/debug_ui/server.py [--port 8080] [--host 127.0.0.1]
     Open http://localhost:8080 -> "Simulated" view runs the track logic in the browser.

  2. Inside main.py ("Live" view, mirrors the real LED buffers):
         ./start.sh --debug-ui            (port 8080)
         ./start.sh --debug-ui=9000       (custom port)
     or set TRAINPIXELS_DEBUG_UI=1 / TRAINPIXELS_DEBUG_UI=9000.
     Works with real NeoPixels and with the dummy pixel classes.
     Without the flag main.py behaves exactly as before.

Endpoints (all read-only):
  GET /                 the UI
  GET /api/layout       layout.json (built from Spårplan.xlsx by build_layout.py)
  GET /api/data         config.json + tracks.d + utils.d (same search order as main.py)
  GET /api/state        live LED buffers (404 when not running inside main.py)
"""
import argparse
import json
import mimetypes
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
SRC_DIR = os.path.join(REPO_ROOT, "src")
STATIC_FILES = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/style.css": "style.css"}


def _first_existing(paths, need_files=False):
    for p in paths:
        if os.path.exists(p) and (not need_files or os.listdir(p)):
            return p
    return None


def _load_json_dir(path):
    items = []
    if not path:
        return items
    for name in sorted(os.listdir(path)):
        if name.endswith(".json"):
            try:
                with open(os.path.join(path, name), "r", encoding="utf-8") as f:
                    item = json.load(f)
                item["_file"] = name
                items.append(item)
            except (OSError, json.JSONDecodeError) as e:
                items.append({"_file": name, "_error": str(e)})
    return items


def load_project_data(src_dir=SRC_DIR):
    """Load config, tracks and utils with the same priority as main.py."""
    home = os.path.join(os.path.expanduser("~"), ".config", "trainpixels")
    config_path = _first_existing([os.path.join(home, "config.json"), os.path.join(src_dir, "config.json")])
    tracks_dir = _first_existing([os.path.join(home, "tracks.d"), os.path.join(src_dir, "tracks.d")], need_files=True)
    utils_dir = _first_existing([os.path.join(home, "utils.d"), os.path.join(src_dir, "utils.d")], need_files=True)
    config = {}
    if config_path:
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                config = json.load(f)
        except (OSError, json.JSONDecodeError) as e:
            config = {"_error": str(e)}
    return {
        "paths": {"config": config_path, "tracks": tracks_dir, "utils": utils_dir},
        "config": config,
        "tracks": _load_json_dir(tracks_dir),
        "utils": _load_json_dir(utils_dir),
    }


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
    track_pixels = None
    util_pixels = None
    backend = None      # "hardware" | "dummy" | None (standalone)
    started = time.time()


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
                        self._send(200, f.read(), ctype + ("; charset=utf-8" if ctype.startswith("text") or ctype.endswith("javascript") else ""))
                elif path == "/api/layout":
                    with open(os.path.join(HERE, "layout.json"), "rb") as f:
                        self._send(200, f.read())
                elif path == "/api/data":
                    self._send(200, load_project_data())
                elif path == "/api/state":
                    if state.backend is None:
                        self._send(404, {"live": False})
                    else:
                        self._send(200, {
                            "live": True,
                            "backend": state.backend,
                            "time": time.time(),
                            "uptime": time.time() - state.started,
                            "track": _read_pixels(state.track_pixels),
                            "util": _read_pixels(state.util_pixels),
                        })
                else:
                    self._send(404, {"error": "not found"})
            except FileNotFoundError as e:
                self._send(500, {"error": f"missing file: {os.path.basename(e.filename or '')}"})
            except (BrokenPipeError, ConnectionResetError):
                pass
    return Handler


def start_server(track_pixels=None, util_pixels=None, backend=None, port=8080, host="0.0.0.0"):
    """Start the UI in a daemon thread. Returns the server (call .shutdown() to stop)."""
    state = _State()
    state.track_pixels, state.util_pixels, state.backend = track_pixels, util_pixels, backend
    httpd = ThreadingHTTPServer((host, port), _make_handler(state))
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, name="trainpixels-debug-ui", daemon=True).start()
    return httpd


def main():
    ap = argparse.ArgumentParser(description="TrainPixels debug web UI (standalone / simulated)")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to allow other machines")
    args = ap.parse_args()
    httpd = start_server(port=args.port, host=args.host)
    print(f"TrainPixels debug UI (simulated) on http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}")
    print("Press Ctrl+C to stop")
    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        httpd.shutdown()


if __name__ == "__main__":
    main()
