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

## Configuration
Configs are read from `~/.config/trainpixels/` first, then from `src/` (each file/folder on its own).

| File | What |
|------|------|
| `config.json` | LED strips, colours and engine settings |
| `network.json` | stations and platforms, off-board portals, how the track LEDs connect |
| `trains.d/*.json` | one file per train |
| `utils.d/*.json` | util LED groups (init lamps, arrows) |

### config.json
```json
{
  "TRACK_PIXEL_LENGTH": 42,
  "UTIL_PIXEL_LENGTH": 44,
  "TRACK_PIN": "D19",
  "UTIL_PIN": "D21",
  "STATUS_UTIL_LED": 13,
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
- `TRACK_SPEED_MODIFIER`: one LED step takes `10 × TRACK_SPEED_MODIFIER / train speed` seconds.
- `LIGHT_UP_TIME`: seconds the route is shown white before the train moves.
- `OFFBOARD_STEPS`: steps it takes to leave or enter the board.
- `PORTAL_CHANCE`: chance that a departing train heads off the board.
- `DWELL_TIME` / `OFFBOARD_TIME`: default `[min, max]` seconds at a platform / off the board.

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
      "name": "Valbo", "side": "east",
      "platforms": { "A": {"stop": 3}, "B": {"stop": 4}, "C": {"stop": 5} }
    }
  },
  "portals": {
    "WEST": {"name": "Off-board West", "side": "west", "arrive_util": "track_arrow_26", "depart_util": "track_arrow_27"}
  },
  "links": [["WEST", 33], [33, 32], [10, "J_VLB17"], ["J_VLB17", "J_VLB10"], ["J_VLB10", 5]],
  "positions": { "J_VLB17": [28.66, 17.05] }
}
```
- `links` are the pairs of nodes a train can move between. A node is a track LED number or a name.
- Named nodes that are not portals are **junctions** (switches and the long diagonals without LEDs): trains pass them instantly but they are reserved like LEDs, so two trains never share a diagonal.
- Each platform has a `stop` LED (where a waiting train is shown) and optionally `leds` (the platform track, for the UI).
- `side` (west/east of Gävle) picks the Gävle departure arrow (`depart_utils`).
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
Utils with `enabled_on_init: true` run at start (station lamps). Other utils are switched on and off by the network (arrows).

## Testing
```bash
python3 -m unittest discover -s tests
```

## Usage
1. run `start.sh` 

## Debug web UI
`tools/debug_ui/` holds a web view of the track plan (from `Spårplan.xlsx`) with both LED strings, the trains, their reserved routes, platforms and off-board areas.
- Simulation without hardware (the real engine with dummy LEDs, with pause/speed/train count controls): `python3 tools/debug_ui/server.py`, then open `http://localhost:8080`
- Live view of a running instance: `./start.sh --debug-ui`, then open `http://<host>:8080`

It is off by default. See [tools/debug_ui/README.md](tools/debug_ui/README.md).
 
## Systemd install & start example

If you want TrainPixels to run as a systemd service, copy the provided service file to the system directory, reload systemd and enable the service. Example commands (run on the target machine):

```bash
# Copy the service file (adjust path if you placed the repo elsewhere)
sudo cp utils/trainpixels.service /etc/systemd/system/trainpixels.service
sudo chmod 644 /etc/systemd/system/trainpixels.service

# Reload systemd to pick up the new unit
sudo systemctl daemon-reload

# Enable and start the service
sudo systemctl enable --now trainpixels.service

# View status and logs
sudo systemctl status trainpixels.service
journalctl -u trainpixels.service -f
```

## Troubleshooting

- Ensure config.json, network.json, trains.d and utils.d files are valid JSON; errors are printed at start
- If no trains are found, or network.json refers to unknown nodes, the script exits with the reason
- Use the simulation (`python3 tools/debug_ui/server.py`) to check a changed network.json before installing it
- For hardware errors, check your wiring and pin settings

## License

MIT
