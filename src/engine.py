#!/usr/bin/env python3
"""Multi-train engine.

Every train runs on its own:
  waiting  - stands red on a platform stop LED for its dwell time
  lighting - has found and reserved a free route; the route is shown white
  moving   - travels the route one LED per step (its own speed); LEDs behind it are released
  offboard - is in an off-board area (West/East) and comes back after a while

A route is only taken when every node on it is free, and the whole route is reserved before
the train moves, so trains never meet. At most MAX_TRAINS trains are on the board at once.

The board never stands still: when the last moving train is about to stop, the train due next
sets off early, without waiting out its dwell time.
"""
import random
import threading
import time
from collections import deque

from lamps import Lamps
from network import Network

WAITING, LIGHTING, MOVING, OFFBOARD = "waiting", "lighting", "moving", "offboard"
SPEED_LEVELS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0)   # global speed, set from the numpad

# random show (numpad 999)
SHOW_COLORS = ("red", "green", "white", "blue", "yellow", "purple", "orange", "off")
SHOW_STEP, SHOW_CHANGE = 0.25, 0.25   # every step (seconds) this share of the LEDs gets a new colour


class Train:
    def __init__(self, data, defaults):
        self.id = str(data["id"])
        self.name = data.get("name", self.id)
        self.speed = float(data.get("speed", 1.0))
        if self.speed <= 0:
            raise ValueError(f"train '{self.id}': speed must be > 0")
        self.color = data.get("color", defaults["TRAIN_COLOR"])
        self.dwell = tuple(data.get("dwell", defaults["DWELL_TIME"]))
        self.offboard_time = tuple(data.get("offboard_time", defaults["OFFBOARD_TIME"]))
        self.destinations = data.get("destinations")      # None = anywhere
        self.start = data.get("start")
        self.file = data.get("_file")
        self.reset()

    def reset(self):
        self.state = OFFBOARD
        self.node = None          # LED/junction/portal the train is at
        self.place = None         # station id or portal id it is at / came from
        self.platform = None      # platform id when at a station
        self.path = []            # remaining route, path[0] == node
        self.dest = None          # (place, platform or None)
        self.ready_at = 0.0
        self.utils_on = []        # utils switched on for the current journey
        self.trips = 0
        self.called = False       # sent off from the numpad, goes before the others


class Engine:
    def __init__(self, data, track_pixels, util_pixels, color, log=print, rng=None, clock=time.monotonic):
        self.cfg = data["config"]
        self.source_data = data
        self.network = Network(data["network"], self.cfg["TRACK_PIXEL_LENGTH"])
        self.t_pixels, self.u_pixels = track_pixels, util_pixels
        self.color = color
        self.rng = rng or random.Random()
        self.clock = clock
        self._print = log
        self.events = deque(maxlen=200)
        self.lock = threading.RLock()

        self.max_trains = int(self.cfg["MAX_TRAINS"])
        self.base_step = 10 * float(self.cfg["TRACK_SPEED_MODIFIER"])
        self.time_scale = 1.0       # speed of everything, waiting included (simulation)
        self.speed = 1.0            # speed of all trains, one of SPEED_LEVELS
        self.save_speed = None      # called with the new speed when it changes
        self.paused = False
        self.now = 0.0
        self._last_real = None

        self.reserved = {}          # node -> train id
        self._last_track = None
        self._next_keep_moving = 0.0
        self._show_end = None       # real time the random show ends, None = no show
        self.lamps = Lamps(data.get("utils", []), util_pixels, self.cfg, color, self.network, self.rng, clock, self.log)

        ids = set()
        self.trains = []
        for t in data.get("trains", []):
            if t.get("enabled", True) is False:
                continue
            train = Train(t, self.cfg)
            if train.id in ids:
                raise ValueError(f"duplicate train id '{train.id}'")
            ids.add(train.id)
            self.trains.append(train)
        used_utils = [p.get(k) for p in self.network.portals.values() for k in ("arrive_util", "depart_util")]
        used_utils += [u for st in self.network.stations.values() for u in st.get("depart_utils", {}).values()]
        for uid in used_utils:
            if uid and uid not in self.lamps.utils:
                self.log(f"WARNING: util '{uid}' used in network.json is not in utils.d")

    # ---------- helpers ----------
    def log(self, msg):
        self.events.append((round(self.now, 2), msg))
        self._print(msg)

    def positions(self):
        """Remaining route of every train on the board, starting with the node it is at."""
        return [t.path or [t.node] for t in self.trains if t.state != OFFBOARD]

    def step_time(self, train):
        return self.base_step / (train.speed * self.speed)

    def onboard(self):
        return sum(1 for t in self.trains if t.state != OFFBOARD)

    def _occupied(self, exclude=None):
        """Nodes nobody else may enter: other trains' positions and reservations."""
        blocked = {n for n, tid in self.reserved.items() if tid != (exclude.id if exclude else None)}
        for t in self.trains:
            if t is not exclude and t.state != OFFBOARD and t.node is not None and not self.network.is_portal(t.node):
                blocked.add(t.node)
        return blocked

    def platform_free(self, sid, pid, blocked):
        return self.network.stations[sid]["platforms"][pid]["stop"] not in blocked

    def _rand(self, span):
        lo, hi = (span[0], span[-1]) if len(span) else (0, 0)
        return self.rng.uniform(lo, hi)

    # ---------- arrows ----------
    def _journey_utils(self, train, on):
        if on:
            uids = []
            start, (dest, _) = train.place, train.dest
            if self.network.is_portal(start):
                uids.append(self.network.portals[start].get("arrive_util"))
            dutils = self.network.stations.get(start, {}).get("depart_utils", {})
            side = self.network.station_side(dest)
            if side in dutils:
                uids.append(dutils[side])
            if self.network.is_portal(dest):
                uids.append(self.network.portals[dest].get("depart_util"))
            train.utils_on = [u for u in uids if u]
            for u in train.utils_on:
                self.lamps.hold(u)
        else:
            for u in train.utils_on:
                self.lamps.release(u)
            train.utils_on = []

    # ---------- setup ----------
    def reset(self):
        """Start over: trains at their start, no routes. The speed is kept."""
        with self.lock:
            self.log("Resetting the board")
            self._show_end = None
            for t in self.trains:
                t.reset()
            self.reserved.clear()
            self.lamps.reset()
            self.place_initial()

    def place_initial(self):
        """Put trains on their start station (free platform) or in their off-board area."""
        with self.lock:
            for t in self.trains:
                start = t.start
                if start in self.network.stations and self.onboard() < self.max_trains:
                    blocked = self._occupied()
                    free = [pid for pid in self.network.stations[start]["platforms"] if self.platform_free(start, pid, blocked)]
                    if free:
                        pid = free[0]
                        t.state, t.place, t.platform = WAITING, start, pid
                        t.node = self.network.stations[start]["platforms"][pid]["stop"]
                        t.ready_at = self.now + self._rand(t.dwell)
                        self.log(f"{t.name}: starts at {self.network.place_name(start)} {pid} (LED {t.node})")
                        continue
                    self.log(f"WARNING: {t.name}: no free platform at '{start}', starts off-board")
                elif start in self.network.stations:
                    self.log(f"{t.name}: MAX_TRAINS reached, starts off-board")
                portal = start if start in self.network.portals else self._nearest_portal(start)
                t.state, t.place, t.node, t.platform = OFFBOARD, portal, portal, None
                t.ready_at = self.now + self.rng.uniform(0, 5)
                if start is not None and start not in self.network.stations and start not in self.network.portals:
                    self.log(f"WARNING: {t.name}: unknown start '{start}', using {portal}")
            self.render()

    def _nearest_portal(self, place):
        side = self.network.station_side(place) if place else "west"
        for pid, p in self.network.portals.items():
            if p.get("side") == side:
                return pid
        return next(iter(self.network.portals))

    # ---------- commands ----------
    def call_train(self, code):
        """Send a train off now from the station (or portal) with this code.

        With several trains there, the one due to leave first goes; calling again sends the next.
        MAX_TRAINS still applies to trains coming in from a portal. Returns False if there is no train.
        """
        with self.lock:
            place = self.network.place_by_code.get(code)
            if not place:
                self.log(f"WARNING: no station with code {code}")
                return False
            here = [t for t in self.trains if t.place == place and t.state in (WAITING, OFFBOARD) and not t.called]
            if not here:
                self.log(f"{self.network.place_name(place)}: no train to send off")
                return False
            train = min(here, key=lambda t: t.ready_at)
            train.called, train.ready_at = True, self.now
            self.log(f"{self.network.place_name(place)}: sending off {train.name}")
            return True

    def set_speed(self, speed):
        with self.lock:
            changed = speed != self.speed
            self.speed = speed
            self.log(f"Speed: {speed:.0%}")
        if changed and self.save_speed:
            self.save_speed(speed)

    def change_speed(self, levels):
        """Returns False if the speed was already at its limit."""
        with self.lock:
            old = self.speed
            i = SPEED_LEVELS.index(old) + levels
            self.set_speed(SPEED_LEVELS[max(0, min(len(SPEED_LEVELS) - 1, i))])
            return self.speed != old

    def random_show(self):
        """Random colours on both strips for RANDOM_SHOW_TIME seconds; calling again stops it.

        Engine time stands still meanwhile, and the board is reset when the show ends.
        """
        with self.lock:
            if self._show_end is not None:
                self._show_end = self.clock()
                return
            self._show_end = self.clock() + float(self.cfg["RANDOM_SHOW_TIME"])
            self._show_next = 0.0
            self._show_track = [(0, 0, 0)] * self.cfg["TRACK_PIXEL_LENGTH"]
            self._show_util = [(0, 0, 0)] * self.cfg["UTIL_PIXEL_LENGTH"]
            self.log("Random show")

    def _run_show(self, real):
        if real >= self._show_next:
            first = self._show_next == 0.0
            self._show_next = real + SHOW_STEP
            for strip in (self._show_track, self._show_util):
                for i in range(len(strip)):
                    if first or self.rng.random() < SHOW_CHANGE:
                        strip[i] = self.color(self.rng.choice(SHOW_COLORS))
            self._draw_track(self._show_track)
        self.lamps.draw_show(self._show_util)

    # ---------- planning ----------
    def _candidates(self, train, blocked):
        """Destinations to try, in order: (place, free platform ids) or (portal, None)."""
        net = self.network
        allowed = train.destinations
        stations = []
        for sid, st in net.stations.items():
            if sid == train.place or (allowed and sid not in allowed):
                continue
            free = [pid for pid in st["platforms"] if self.platform_free(sid, pid, blocked)]
            if free:
                self.rng.shuffle(free)
                stations.append((sid, free))
        portals = [(pid, None) for pid in net.portals if pid != train.place and (not allowed or pid in allowed)]
        self.rng.shuffle(stations)
        self.rng.shuffle(portals)
        chance = float(self.cfg["PORTAL_CHANCE"])
        if net.is_portal(train.place):
            chance /= 2   # coming in: mostly head for a station, sometimes pass straight through
        if self.rng.random() < chance:
            return portals + stations
        # portals stay as a fallback so a train with no free station can still move on
        return stations + portals

    def _plan(self, train):
        blocked = self._occupied(exclude=train)
        for place, platforms in self._candidates(train, blocked):
            # platforms are tried in random order, not nearest first, so all of them get used
            for pid in platforms if platforms is not None else [None]:
                goal = place if pid is None else self.network.stations[place]["platforms"][pid]["stop"]
                path = self.network.find_path(train.node, {goal}, blocked, rng=self.rng)
                if path:
                    return path, (place, pid)
        return None, None

    def _depart(self, train, path, dest):
        train.path = path
        train.dest = dest
        for n in path:
            if not self.network.is_portal(n):   # off-board areas hold any number of trains
                self.reserved[n] = train.id
        train.state = LIGHTING
        train.called = False
        train.ready_at = self.now + float(self.cfg["LIGHT_UP_TIME"])
        self._journey_utils(train, True)
        place, pid = dest
        leds = [n for n in path if self.network.is_led(n)]
        self.log(f"{train.name}: {self.network.place_name(train.place)}{' ' + train.platform if train.platform else ''}"
                 f" -> {self.network.place_name(place)}{' ' + pid if pid else ''}  route {leds}")

    # ---------- per train ----------
    def _update(self, train):
        if self.now < train.ready_at:
            return
        net = self.network
        if train.state in (WAITING, OFFBOARD):
            if train.state == OFFBOARD and self.onboard() >= self.max_trains:
                if not train.called:   # a called train keeps its place first in line
                    train.ready_at = self.now + float(self.cfg["RETRY_TIME"])
                return
            path, dest = self._plan(train)
            if path:
                self._depart(train, path, dest)
            else:
                train.ready_at = self.now + float(self.cfg["RETRY_TIME"])
            return

        if train.state == LIGHTING:
            train.state = MOVING
            steps = int(self.cfg["OFFBOARD_STEPS"]) if net.is_portal(train.node) else 1
            train.ready_at = self.now + self.step_time(train) * steps
            return

        if train.state == MOVING:
            self._advance(train)

    def _advance(self, train):
        net = self.network
        if len(train.path) > 1:
            # leave the current node, pass junctions instantly, stop on the next LED or portal
            train.platform = None
            while len(train.path) > 1:
                old = train.path.pop(0)
                if self.reserved.get(old) == train.id:
                    del self.reserved[old]
                train.node = train.path[0]
                if net.is_led(train.node) or net.is_portal(train.node):
                    break
            if len(train.path) > 1:
                train.ready_at = self.now + self.step_time(train)
                return
            if net.is_portal(train.node):
                # gone from the board; it takes a few steps to be "away"
                train.ready_at = self.now + self.step_time(train) * int(self.cfg["OFFBOARD_STEPS"])
                return
        # arrived
        node = train.node
        self.reserved.pop(node, None)
        place, pid = train.dest
        self._journey_utils(train, False)
        train.trips += 1
        train.place, train.dest, train.path = place, None, []
        if net.is_portal(place):
            train.state, train.platform = OFFBOARD, None
            train.ready_at = self.now + self._rand(train.offboard_time)
            self.log(f"{train.name}: left the board ({net.place_name(place)})")
        else:
            train.state, train.platform = WAITING, pid
            train.ready_at = self.now + self._rand(train.dwell)
            self.log(f"{train.name}: arrived at {net.place_name(place)} {pid} (LED {node})")

    # ---------- keep moving ----------
    def _moves_left(self, train):
        """Seconds until the train's last visible move, 0 if it has none left."""
        leds = sum(1 for n in train.path[1:] if self.network.is_led(n))
        if train.state not in (LIGHTING, MOVING) or not leds:
            return 0.0
        steps = leds - 1
        if train.state == LIGHTING:
            steps += int(self.cfg["OFFBOARD_STEPS"]) if self.network.is_portal(train.node) else 1
        return train.ready_at - self.now + steps * self.step_time(train)

    def _keep_moving(self):
        """Send the next train off early if the board is about to stand still."""
        if self.now < self._next_keep_moving:
            return
        left = max((self._moves_left(t) for t in self.trains), default=0.0)
        room = self.onboard() < self.max_trains
        # trains at a station first, one coming in from off the board takes longer to be seen
        for t in sorted(self.trains, key=lambda t: (not t.called, t.state == OFFBOARD, t.ready_at)):
            if t.state != WAITING and not (t.state == OFFBOARD and room):
                continue
            # it has to light its route and take one step before it is seen moving
            if left > float(self.cfg["LIGHT_UP_TIME"]) + self.step_time(t):
                continue
            path, dest = self._plan(t)
            if path:
                self._depart(t, path, dest)
                return
            self._next_keep_moving = self.now + 0.5   # all blocked: do not search on every tick

    # ---------- main loop ----------
    def tick(self):
        real = self.clock()
        with self.lock:
            if self._show_end is not None:
                self._last_real = real
                if real < self._show_end:
                    self._run_show(real)
                    return
                self._show_end = None
                self.reset()
            if self._last_real is not None and not self.paused:
                self.now += (real - self._last_real) * self.time_scale
            self._last_real = real
            if not self.paused:
                # called trains first, then those that have waited longest, so nobody starves
                for t in sorted(self.trains, key=lambda t: (not t.called, t.ready_at)):
                    self._update(t)
                self._keep_moving()
            self.lamps.update(self.now, self.positions())
            self.render()

    def render(self):
        n = self.cfg["TRACK_PIXEL_LENGTH"]
        frame = [(0, 0, 0)] * n
        route = self.color(self.cfg["ROUTE_COLOR"])
        for t in self.trains:
            if t.state in (LIGHTING, MOVING):
                for node in t.path[1:]:
                    if self.network.is_led(node) and 0 <= node < n:
                        frame[node] = route
        for t in self.trains:
            if t.state != OFFBOARD and self.network.is_led(t.node) and 0 <= t.node < n:
                frame[t.node] = self.color(t.color)
        self._draw_track(frame)

    def _draw_track(self, frame):
        if frame != self._last_track:
            for i, c in enumerate(frame):
                self.t_pixels[i] = c
            self.t_pixels.show()
            self._last_track = list(frame)

    def run(self, interval=0.05, stop_event=None):
        while stop_event is None or not stop_event.is_set():
            self.tick()
            time.sleep(interval)

    # ---------- debug ----------
    def snapshot(self):
        with self.lock:
            net = self.network
            trains = []
            for t in self.trains:
                trains.append({
                    "id": t.id, "name": t.name, "speed": t.speed, "color": t.color, "file": t.file,
                    "state": t.state, "node": t.node, "place": t.place, "platform": t.platform,
                    "dest": {"place": t.dest[0], "platform": t.dest[1], "name": net.place_name(t.dest[0])} if t.dest else None,
                    "path": t.path, "ready_in": round(max(0.0, t.ready_at - self.now), 2),
                    "step_time": round(self.step_time(t), 2), "trips": t.trips,
                })
            stations = {}
            for sid, st in net.stations.items():
                plats = {}
                for pid, p in st["platforms"].items():
                    occ = next((t.id for t in self.trains if t.state != OFFBOARD and t.node == p["stop"]), None)
                    plats[pid] = {"stop": p["stop"], "leds": p.get("leds", [p["stop"]]),
                                  "train": occ, "reserved_by": self.reserved.get(p["stop"])}
                stations[sid] = {"name": st.get("name", sid), "code": st.get("code"), "platforms": plats}
            portals = {pid: {"name": p.get("name", pid), "code": p.get("code"),
                             "trains": [t.id for t in self.trains if t.state == OFFBOARD and t.place == pid]}
                       for pid, p in net.portals.items()}
            return {
                "time": round(self.now, 2), "paused": self.paused, "time_scale": self.time_scale, "speed": self.speed,
                "max_trains": self.max_trains, "onboard": self.onboard(),
                "trains": trains, "stations": stations, "portals": portals,
                "reserved": [[k, v] for k, v in self.reserved.items()],
                "events": list(self.events)[-80:],
                "unreachable": net.unreachable,
            }
