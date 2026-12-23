# TrainPixels debug UI

A web view of the track plan from `Spårplan.xlsx` showing both LED strings:

- **Track string** (42 LEDs): the black numbers in the sheet, drawn on the rails
- **Util string** (44 LEDs): the blue numbers in the sheet, drawn at the signals

Hover any LED (on the map or on the strips below it) to see its index, colour and which
tracks, utils and "Scheman" use it. Click a track or a schema in the side panel to highlight it.

## Views

| View | What it shows | How to open |
|------|---------------|-------------|
| **Live** | The real LED buffers of a running `main.py`, on hardware or with the dummy pixels | `./start.sh --debug-ui` (or `--debug-ui=9000`, or `TRAINPIXELS_DEBUG_UI=1`), then open `http://<pi>:8080` |
| **Simulated** | Runs the `main.py` loop in the browser with your `tracks.d` / `utils.d` (boot, init utils, random or chosen track, speed control, click a LED to toggle it) | `python3 tools/debug_ui/server.py`, then open `http://localhost:8080` |

The UI is **off unless asked for**: without `--debug-ui` / `TRAINPIXELS_DEBUG_UI`, `main.py`
and the systemd services work exactly as before. The server is read-only and uses only the
Python standard library. In live mode it listens on all interfaces (`0.0.0.0`) so the Pi can be
viewed from another machine on the network.

Config, tracks and utils are read with the same priority as `main.py`
(`~/.config/trainpixels/` first, then `src/`).

## Updating the layout from Excel

`layout.json` is generated from the spreadsheet and committed, so the UI works without it.
After changing `Spårplan.xlsx`, run:

```bash
python3 tools/debug_ui/build_layout.py            # reads ./Spårplan.xlsx
python3 tools/debug_ui/build_layout.py path/to/plan.xlsx -o tools/debug_ui/layout.json
```

How the sheet is read:

- black lines → rails; black numbers → track LEDs (moved onto the rail just below the label)
- blue (`00B0F0`) numbers → util LEDs
- grid cells D4:AU32 → signal letters/arrows; station names come from the text boxes
- the "Scheman" table → named LED groups (routes like `SNV-VLB` on the track string, the rest on the util string)

Mistakes in the sheet are fixed in `SHAPE_OVERRIDES` in `build_layout.py` and printed on every run:

- `textruta 204` "10" at Valbo is util LED 10 (its text is not blue)
- `textruta 211` "23" is a leftover box hidden under util label 27
