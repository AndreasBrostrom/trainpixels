# TrainPixels LED Control System

## Overview

TrainPixels are a track simulation built with python to simulate a "Retro Swedish Trainway Tacking Wall" previously used by the Swedish Railway Institution; Banverket (today Trafikverket). The script uses NeoPixel (WS2812) LED strips and is built for a RaspberryPie. It also support local debugging without the hardware by using dummy functions.

## How it works

Up to `MAX_TRAINS` (default 4) trains run on the board at the same time, each on its own and at its own speed:

1. A train **waits** at a station platform, shown as a red lamp on the platform's stop LED.
2. When its wait is over it picks a destination (a free platform at another station, or sometimes an off-board area) and **looks for a free route** through the network. Gävle has several tracks, so if one is blocked another is used.
3. The whole route is **reserved and lit white**, then the train **travels** it LED by LED (red). LEDs behind it go dark and become free for other trains.
4. Trains can **leave the board** West or East (today's pass-through ends) and come back later from the same side. Trains defined beyond `MAX_TRAINS` wait off-board until there is room.

A station holds as many trains as it has platforms (Valbo: 3).

## Controls
Type a code on the numpad and press **ENTER**. The [debug web UI](#debug-web-ui) has the same keypad in its simulation.

**Trains**

| Code | What it does |
|------|------|
| `01` | send a train off from Sandviken |
| `02` | send a train off from Brynäs |
| `03` | send a train off from Gävle |
| `04` | send a train off from Stigslund |
| `05` | send a train off from Valbo |
| `06` | bring a train in from off-board West |
| `07` | bring a train in from off-board East |

If several trains are at a station, the one due to leave first goes; type the code again to send the next. The destination is random. A train called in while the board is full (`MAX_TRAINS`) gets the next free place.

**Speed of all trains**

| Code | What it does |
|------|------|
| `+`, `++`, `+++`, ... | faster, one level for each `+` |
| `-`, `--`, `---`, ... | slower, one level for each `-` |
| `+-`, `-+` or `/` | normal speed |

The levels are 25%, 50%, 75%, **100%**, 150%, 200%, 300% and 400%. The speed is saved (`~/.cache/trainpixels/speed`) and used again after a restart or reboot.

**Board and system**

| Code | What it does |
|------|------|
| `999` | random colours on both strips for `RANDOM_SHOW_TIME` seconds (default 10), then all trains go back to their start stations; type it again to stop early |
| `*` | restart all TrainPixels services |
| `**` | reboot the Raspberry Pi |

**Code lamp** (util lamp 14, the "F" at Gävle, `CODE_UTIL_LED`)

| Colour | Meaning |
|------|------|
| white | nothing is being typed |
| orange | typing, waiting for ENTER |
| blinks green | the code was accepted |
| blinks red | it failed: unknown code, no train there, or the speed is already at its limit |

Station codes are set in `network.json`. New train commands are added in `src/commands.py`, system commands in `src/main_controlcenter.py`.

## Configuration
Configs are read from `~/.config/trainpixels/` first, then from `src/` (each file/folder on its own).

| File | What |
|------|------|
| `config.json` | LED strips, colours and engine settings |
| `network.json` | stations and platforms, off-board portals, how the track LEDs connect |
| `trains.d/*.json` | one file per train |
| `utils.d/*.json` | util LED groups (init lamps, arrows, [events](#lamp-events-and-effects)) |

### config.json
```json
{
  "TRACK_PIXEL_LENGTH": 42,
  "UTIL_PIXEL_LENGTH": 44,
  "TRACK_PIN": "D19",
  "UTIL_PIN": "D21",
  "STATUS_UTIL_LED": 13,
  "CODE_UTIL_LED": 14,
  "RANDOM_SHOW_TIME": 10.0,
  "BRIGHTNESS": 0.2,
  "TRACK_SPEED_MODIFIER": 0.2,
  "MAX_TRAINS": 4,
  "LIGHT_UP_TIME": 2.0,
  "OFFBOARD_STEPS": 3,
  "RETRY_TIME": 3.0,
  "PORTAL_CHANCE": 0.2,
  "DWELL_TIME": [10, 30],
  "OFFBOARD_TIME": [20, 60],
  "TRAIN_COLOR": "red",
  "ROUTE_COLOR": "white",
  "COLOR_TABLE": { "red": [255, 0, 0, 0.3], "white": [255, 255, 255, 0.2], "...": [] }
}
```
- `CODE_UTIL_LED`: util lamp that shows [numpad](#controls) input.
- `TRACK_SPEED_MODIFIER`: one LED step takes `10 × TRACK_SPEED_MODIFIER / train speed` seconds.
- `LIGHT_UP_TIME`: seconds the route is shown white before the train moves.
- `OFFBOARD_STEPS`: steps it takes to leave or enter the board.
- `PORTAL_CHANCE`: chance that a departing train heads off the board.
- `DWELL_TIME` / `OFFBOARD_TIME`: default `[min, max]` seconds at a platform / off the board. Cut short when needed to keep at least one train moving.

### trains.d/x2000.json
```json
{
  "id": "x2000",
  "name": "X2000",
  "speed": 2.0,
  "start": "gavle",
  "dwell": [8, 20],
  "offboard_time": [20, 60],
  "destinations": ["gavle", "valbo", "EAST"],
  "color": "red",
  "enabled": true
}
```
Only `id` is required. `speed` is a multiplier (2.0 = twice as fast). `start` is a station id or `WEST`/`EAST`.
`destinations` limits where the train may go (default: anywhere). `color` is a `COLOR_TABLE` name.

### network.json
```json
{
  "stations": {
    "valbo": {
      "name": "Valbo", "code": "05", "side": "east",
      "platforms": { "A": {"stop": 3}, "B": {"stop": 4}, "C": {"stop": 5} }
    }
  },
  "portals": {
    "WEST": {"name": "Off-board West", "code": "06", "side": "west", "arrive_util": "track_arrow_26", "depart_util": "track_arrow_27"}
  },
  "links": [["WEST", 33], [33, 32], [10, "J_VLB17"], ["J_VLB17", "J_VLB10"], ["J_VLB10", 5]],
  "positions": { "J_VLB17": [28.66, 17.05] }
}
```
- `links` are the pairs of nodes a train can move between. A node is a track LED number or a name.
- Named nodes that are not portals are **junctions** (switches and the long diagonals without LEDs): trains pass them instantly but they are reserved like LEDs, so two trains never share a diagonal.
- Each platform has a `stop` LED (where a waiting train is shown) and optionally `leds` (the platform track, for the UI).
- `code` (digits) is what you type on the [numpad](#controls) to send a train off from there.
- `side` (west/east of Gävle) picks the util to light when a train departs, for stations with `depart_utils`: `{"west": "util_id", "east": "util_id"}`.
- `positions` are only used to draw junctions in the debug UI.

### utils.d/track_arrow_26.json
```json
{
  "id": "track_arrow_26",
  "name": "Util Lights - West > Arrow",
  "enabled_on_init": false,
  "utils": [{ "led": 26, "color": "white" }]
}
```
Utils with `enabled_on_init: true` set the resting colours at start (station lamps). Utils named in `network.json` are switched on and off by the trains (arrows).

### Lamp events and effects
Add `when` to a util to tie it to an event, and `effect` to choose what its lamps do:

```json
{
  "id": "sign_gavle_two_trains",
  "name": "Gävle 2 - a second train comes in",
  "effect": "blink",
  "interval": 0.5,
  "when": { "area": ["gavle"], "trains": 2, "duration": 6 },
  "utils": [{ "led": 17 }]
}
```

| `effect` | What the lamps do while the event lasts |
|----------|------|
| `on` | light up in `color` (default) |
| `off` | go dark |
| `blink` | on and off, equally long |
| `flash` | a short pulse, then dark |

`interval` is the seconds from one blink or flash to the next (default 1). `color` is a `COLOR_TABLE` name, or a list like `["green", "red"]` to get a random one each time the event starts. Without `color` a lamp keeps the colour it has at that moment.

| `when` | Event |
|--------|-------|
| `{"area": [33]}` | a train is on track LED 33 |
| `{"area": ["gavle", 27, 28], "trains": 2}` | at least 2 trains are in the area |
| `{"area": [7, 21], "towards": ["J_X19", "J_STI"]}` | a train on 7 or 21 whose next node is one of these, so it is going that way (east) |
| `{"area": [7, 21], "on_route": true}` | a train has 7 or 21 on its lit route: from when the route lights up until the train has passed |
| `{"area": ["gavle"], "duration": 4}` | only for 4 seconds from when a train comes in |
| `{"random": [30, 90], "duration": 5}` | for 5 seconds, with a random pause of 30-90 seconds in between |

Give blinking events a `duration`, or the board gets restless; use steady colours for what lasts long.

With `"pick": 1` a random event uses one randomly chosen lamp of the util each time.

An area is any mix of track LEDs, station ids (all its platforms), `WEST`/`EAST` (a train entering or leaving) and junctions. When the event ends the lamps go back to their resting colour. If two active utils use the same lamp, the last file name wins. A util with `enabled_on_init`, an `effect` and no `when` does it all the time.

## Testing
```bash
python3 -m unittest discover -s tests
```

`./test.sh` runs a rainbow on both LED strips, to check the wiring.

## Usage
Run `./start.sh`. The start scripts create the virtual environment on first use; `-r` as first argument rebuilds it (as does `./build.sh`). Every script has `--help`.

## Debug web UI
`tools/debug_ui/` holds a web view of the track plan (from `Spårplan.xlsx`) with both LED strings, the trains, their reserved routes, platforms and off-board areas.
- Simulation without hardware (the real engine with dummy LEDs, with pause/speed/train count controls): `python3 tools/debug_ui/server.py`, then open `http://localhost:8080`
- Live view of a running instance: `./start.sh --debug-ui`, then open `http://<host>:8080`

It is off by default. See [tools/debug_ui/README.md](tools/debug_ui/README.md).

## Systemd services
`scripts/buildservices.sh` creates the service files for this checkout and user. Run on the target machine:

```bash
sudo ./scripts/buildservices.sh     # choose 1: /etc/systemd/system
sudo systemctl daemon-reload
sudo systemctl enable --now trainpixels

# View status and logs
sudo systemctl status trainpixels
journalctl -u trainpixels-main -f
```

| Service | What |
|---------|------|
| `trainpixels` | starts and stops the other three |
| `trainpixels-main` | the trains (`start.sh`) |
| `trainpixels-controller` | reads the numpad (`start-controller.sh`) |
| `trainpixels-controlcenter` | runs numpad commands (`start-controlcenter.sh`), see [Numpad](#controls) |

## Troubleshooting

- Ensure config.json, network.json, trains.d and utils.d files are valid JSON; errors are printed at start
- If no trains are found, or network.json refers to unknown nodes, the script exits with the reason
- Use the simulation (`python3 tools/debug_ui/server.py`) to check a changed network.json before installing it
- For hardware errors, check your wiring and pin settings

## License

MIT
