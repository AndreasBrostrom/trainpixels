"""The util lamps: resting colours, arrows, events with effects, and the numpad code lamp.

Every frame is built from scratch, later layers on top:
  1. resting colours (status lamp and utils with enabled_on_init)
  2. active utils, in file name order: held by a train's journey (arrows) or started by their "when"
  3. the code lamp

A lamp of a util has a "color": a COLOR_TABLE name, or a list of names to get a random one of them
each time the event starts. Without it the lamp keeps the colour it has at that moment.

A util (utils.d) can have:
  "effect"    on (default), off, blink (half on, half off) or flash (a short pulse)
  "interval"  seconds from one blink or flash to the next (default 1)
  "when"      {"area": [...], "trains": n}     while at least n (default 1) trains are in the area:
                                               track LEDs, stations, portals or junctions
              {"area": [...], "towards": [...]}  only trains that go on to one of these nodes next
              {"area": [...], "on_route": true}  also trains that still have the area ahead on their
                                                 lit route
              {"area": [...], "duration": s}     only for s seconds from when that becomes true
              {"random": [min, max], "duration": s}   for s seconds (default 5), with a random
                                                      pause of min to max seconds in between
              {"random": [...], "pick": n}       n randomly chosen lamps of the util each time
"""
EFFECTS = ("on", "off", "blink", "flash")
FLASH_TIME = 0.2
OFF = (0, 0, 0)

CODE_COLORS = {"typing": "orange", "ok": "status_indicator_green", "error": "status_indicator_red"}
CODE_BLINK_TIME, CODE_BLINKS = 0.2, 3   # seconds on (and off), number of blinks


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_duration(value):
    if not _is_number(value) or value <= 0:
        raise ValueError('"duration" must be more than 0 seconds')


class Area:
    """True while enough trains are in a part of the network."""

    def __init__(self, when, network):
        self.trains = when.get("trains", 1)
        if not isinstance(self.trains, int) or self.trains < 1:
            raise ValueError('"trains" must be a whole number, 1 or more')
        self.duration = when.get("duration")    # None = as long as it is true
        if self.duration is not None:
            _check_duration(self.duration)
        self.was_true, self.until = False, 0.0
        self.nodes = self._nodes(when["area"], network)
        self.on_route = when.get("on_route", False)
        if not isinstance(self.on_route, bool):
            raise ValueError('"on_route" must be true or false')
        self.towards = self._nodes(when["towards"], network) if "towards" in when else None

    @staticmethod
    def _nodes(places, network):
        if not isinstance(places, list):
            raise ValueError(f"{places!r} must be a list")
        nodes = set()
        for place in places:
            if place in network.stations:
                for p in network.stations[place]["platforms"].values():
                    nodes.update(p.get("leds", [p["stop"]]))
            elif place in network.adj:
                nodes.add(place)
            else:
                raise ValueError(f"area: {place!r} is not a track LED, station, portal or junction in network.json")
        return nodes

    def active(self, now, positions):
        is_true = sum(map(self._matches, positions)) >= self.trains
        if self.duration is None:
            return is_true
        if is_true and not self.was_true:
            self.until = now + self.duration
        self.was_true = is_true
        return now < self.until

    def choose(self, items):
        return items

    def _matches(self, route):
        steps = zip(route, [*route[1:], None])   # (node, next node)
        if not self.on_route:
            steps = [next(steps)]
        return any(node in self.nodes and (self.towards is None or following in self.towards) for node, following in steps)


class Random:
    """True for `duration` seconds, after a random pause."""

    def __init__(self, when, rng):
        self.pause, self.duration = when["random"], when.get("duration", 5)
        if not (isinstance(self.pause, list) and len(self.pause) == 2 and all(map(_is_number, self.pause))
                and 0 <= self.pause[0] <= self.pause[1]):
            raise ValueError('"random" must be [min, max] seconds')
        _check_duration(self.duration)
        self.pick = when.get("pick")            # None = all lamps
        if self.pick is not None and (not isinstance(self.pick, int) or self.pick < 1):
            raise ValueError('"pick" must be a whole number, 1 or more')
        self.picked = None
        self.rng = rng
        self.start = rng.uniform(*self.pause)

    def active(self, now, positions):
        if now >= self.start + self.duration:
            self.start = now + self.rng.uniform(*self.pause)
            self.picked = None
        return now >= self.start

    def choose(self, items):
        if self.pick is None:
            return items
        if self.picked is None:
            self.picked = self.rng.sample(items, min(self.pick, len(items)))
        return self.picked


class Lamps:
    def __init__(self, utils, pixels, cfg, color, network, rng, clock, log):
        self.pixels, self.color, self.rng, self.clock, self.log = pixels, color, rng, clock, log
        self.length = cfg["UTIL_PIXEL_LENGTH"]
        self.status_led, self.code_led = cfg["STATUS_UTIL_LED"], cfg["CODE_UTIL_LED"]
        self.utils = {u["id"]: u for u in utils if "id" in u}
        self.base = {}          # led -> resting colour
        self.held = {}          # util id -> number of trains holding it on
        self.triggers = {}      # util id -> Area or Random
        self.chosen = {}        # util id -> {led: colour name} while active, for lists of colours
        self._code = None       # (state, time it was set)
        self._shown = None
        for uid, util in self.utils.items():
            try:
                self._check(util)
                if "when" in util:
                    self.triggers[uid] = self._trigger(util["when"], network, rng)
            except (ValueError, TypeError, AttributeError) as e:
                raise ValueError(f"util '{uid}': {e}") from e

    @staticmethod
    def _check(util):
        if util.get("effect", "on") not in EFFECTS:
            raise ValueError(f"effect {util['effect']!r} must be one of {', '.join(EFFECTS)}")
        interval = util.get("interval", 1)
        if not _is_number(interval) or interval <= 0:
            raise ValueError('"interval" must be more than 0 seconds')
        for item in util.get("utils", []):
            color = item.get("color", "off")
            if not isinstance(color, str) and not (isinstance(color, list) and color and all(isinstance(c, str) for c in color)):
                raise ValueError(f"color {color!r} must be a name or a list of names")
        if util.get("enabled_on_init") and any(isinstance(i.get("color"), list) for i in util.get("utils", [])):
            raise ValueError("a resting colour (enabled_on_init) must be one name, not a list")

    @staticmethod
    def _trigger(when, network, rng):
        if ("area" in when) == ("random" in when):
            raise ValueError('"when" must have either "area" or "random"')
        return Area(when, network) if "area" in when else Random(when, rng)

    # ---------- resting colours ----------
    def run_init_utils(self):
        """Set the resting colours from every util with enabled_on_init (station lamps)."""
        for uid, util in self.utils.items():
            if util.get("enabled_on_init"):
                self.log(f"  Running utility: {util.get('name', uid)} [{uid}]")
                for item in util.get("utils", []):
                    self.base[item.get("led")] = self.color(item.get("color", "off"))
        self._draw(dict(self.base))

    def set_status(self, color_name):
        """Status lamp, green when running."""
        self.base[self.status_led] = self.color(color_name)
        self._draw(dict(self.base))

    # ---------- events ----------
    def hold(self, uid):
        """Switch a util on until release() has been called as many times (arrows)."""
        if uid in self.utils:
            self.held[uid] = self.held.get(uid, 0) + 1
            if self.held[uid] == 1:
                self.log(f"  util on: {self.utils[uid].get('name', uid)} [{uid}]")

    def release(self, uid):
        if self.held.get(uid):
            self.held[uid] -= 1

    def reset(self):
        """Forget everything the trains switched on. Resting colours and the code lamp stay."""
        self.held.clear()
        self.chosen.clear()

    def show_code(self, state):
        """Numpad feedback: "typing" is steady, "ok" and "error" blink and then end."""
        self._code = (state, self.clock())

    # ---------- drawing ----------
    def _is_active(self, uid, util, now, positions):
        if uid in self.triggers and self.triggers[uid].active(now, positions):
            return True
        # a resting lamp with an effect but no "when" does it all the time
        always = util.get("enabled_on_init") and uid not in self.triggers and util.get("effect", "on") != "on"
        return bool(always or self.held.get(uid))

    @staticmethod
    def _is_lit(util, real):
        effect, interval = util.get("effect", "on"), util.get("interval", 1)
        if effect == "blink":
            return real % interval < interval / 2
        if effect == "flash":
            return real % interval < min(FLASH_TIME, interval / 2)
        return effect == "on"

    def update(self, now, positions):
        """Draw the lamps. now: engine time, positions: Engine.positions()."""
        real = self.clock()   # effects keep their pace when the simulation runs faster
        frame = dict(self.base)
        for uid, util in self.utils.items():
            if self._is_active(uid, util, now, positions):
                lit = self._is_lit(util, real)
                items = util.get("utils", [])
                for item in self.triggers[uid].choose(items) if uid in self.triggers else items:
                    led = item.get("led")
                    rgb = self._item_color(uid, item) if "color" in item else frame.get(led, OFF)
                    frame[led] = rgb if lit else OFF
            else:
                self.chosen.pop(uid, None)
        self._add_code_lamp(frame, real)
        self._draw(frame)

    def _item_color(self, uid, item):
        led, color = item.get("led"), item["color"]
        if isinstance(color, list):
            chosen = self.chosen.setdefault(uid, {})
            if led not in chosen:
                # prefer a colour the lamp does not already have at rest, so the change shows
                new = [c for c in color if self.color(c) != self.base.get(led)]
                chosen[led] = self.rng.choice(new or color)
            color = chosen[led]
        return self.color(color)

    def draw_show(self, colors):
        """Draw the random show instead of the normal lamps. The code lamp still works."""
        frame = dict(enumerate(colors))
        self._add_code_lamp(frame, self.clock())
        self._draw(frame)

    def _add_code_lamp(self, frame, real):
        code = self._code
        if not code:
            return
        state, since = code
        phase = 0 if state == "typing" else int((real - since) / CODE_BLINK_TIME)
        if phase < 2 * CODE_BLINKS:
            frame[self.code_led] = self.color(CODE_COLORS[state]) if phase % 2 == 0 else OFF

    def _draw(self, frame):
        colors = [frame.get(i, OFF) for i in range(self.length)]
        if colors != self._shown:
            for i, rgb in enumerate(colors):
                self.pixels[i] = rgb
            self.pixels.show()
            self._shown = colors
