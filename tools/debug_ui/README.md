# TrainPixels debug UI

A web view of the track plan from `Spårplan.xlsx` showing both LED strings:

- **Track string** (42 LEDs): the black numbers in the sheet, drawn on the rails
- **Util string** (44 LEDs): the blue numbers in the sheet, drawn at the signals

It also shows the multi-train engine: each train with its own colour tag, the route it has
reserved, platform occupancy per station (e.g. Valbo 2/3), the West/East off-board areas and
the engine log. Hover or click a LED, train or platform to see what uses it. The **Network**
toggle draws `network.json` (links and junctions) on top of the plan.

## Views

| View | What it shows | How to open |
|------|---------------|-------------|
| **Live** | The real LED buffers and train state of a running `main.py`, on hardware or with the dummy pixels (read-only) | `./start.sh --debug-ui` (or `--debug-ui=9000`, or `TRAINPIXELS_DEBUG_UI=1`), then open `http://<pi>:8080` |
| **Simulation** | The real engine (`src/engine.py`) with dummy LEDs. Pause, speed up to 100×, change the number of trains, type numpad codes on the **keypad** (or your keyboard; `*` and `**` only reset the board here), and **Reload** to re-read `network.json`, `trains.d` and `config.json` after editing them | `python3 tools/debug_ui/server.py`, then open `http://localhost:8080` |

The UI is **off unless asked for**: without `--debug-ui` / `TRAINPIXELS_DEBUG_UI`, `main.py`
and the systemd services work exactly as before. The server is read-only and uses only the
Python standard library. In live mode it listens on all interfaces (`0.0.0.0`) so the Pi can be
viewed from another machine on the network.

Config, network, trains and utils are read with the same priority as `main.py`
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
- blue (`00B0F0`) numbers → util LEDs, each matched to what it lights on the board: the nearest
  signal letter/arrow, track-end marker (red rectangles) or the status lamp. Where a number box
  sits between two letters the letter is set in `UTIL_TARGET_OVERRIDES` (Brynäs `V` = 2, `1` = 3)
- grid cells D4:AU32 → signal letters/arrows; station names come from the text boxes
  (renamed via `TEXT_RENAMES`, e.g. UTNORA → BRYNÄS)
- the "Scheman" table → named LED groups (routes like `SNV-VLB` on the track string, the rest on the util string)

Mistakes in the sheet are fixed in `SHAPE_OVERRIDES` in `build_layout.py` and printed on every run:

- `textruta 204` "10" at Valbo is util LED 10 (its text is not blue)
- `textruta 211` "23" is a leftover box hidden under util label 27
