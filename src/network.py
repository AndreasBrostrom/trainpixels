#!/usr/bin/env python3
"""Track network: nodes, links, stations/platforms, portals and route finding."""
import heapq
import random


class NetworkError(Exception):
    pass


class Network:
    def __init__(self, data, track_length):
        self.stations = data.get("stations", {})
        self.portals = data.get("portals", {})
        self.positions = data.get("positions", {})
        self.adj = {}   # node -> {neighbour: None}; not a set, so a seeded run always goes the same way
        errors = []

        for pair in data.get("links", []):
            if not isinstance(pair, list) or len(pair) != 2:
                errors.append(f"link {pair!r} must be a pair of nodes")
                continue
            a, b = pair
            for n in (a, b):
                if isinstance(n, bool) or not isinstance(n, (int, str)):
                    errors.append(f"link {pair!r}: node {n!r} must be a LED number or a name")
                elif isinstance(n, int) and not 0 <= n < track_length:
                    errors.append(f"link {pair!r}: LED {n} is outside the track string (0-{track_length - 1})")
            self.adj.setdefault(a, {})[b] = None
            self.adj.setdefault(b, {})[a] = None

        # platform lookup: stop LED -> (station_id, platform_id)
        self.platform_at = {}
        for sid, st in self.stations.items():
            if not st.get("platforms"):
                errors.append(f"station '{sid}' has no platforms")
            for pid, p in st.get("platforms", {}).items():
                stop = p.get("stop")
                if stop not in self.adj:
                    errors.append(f"station '{sid}' platform {pid}: stop LED {stop!r} is not in any link")
                elif stop in self.platform_at:
                    errors.append(f"stop LED {stop} is used by two platforms")
                self.platform_at[stop] = (sid, pid)
        for pid in self.portals:
            if pid not in self.adj:
                errors.append(f"portal '{pid}' is not in any link")
            if pid in self.stations:
                errors.append(f"'{pid}' is both a station and a portal")
        self.place_by_code = {}     # numpad code -> station id or portal id
        for place, info in [*self.stations.items(), *self.portals.items()]:
            code = str(info.get("code", ""))
            if not code:
                continue
            if not (code.isascii() and code.isdigit()):
                errors.append(f"'{place}': code {code!r} must be digits only")
            elif code in self.place_by_code:
                errors.append(f"'{place}': code {code} is already used by '{self.place_by_code[code]}'")
            self.place_by_code[code] = place
        if errors:
            raise NetworkError("; ".join(errors))

        # every platform should be reachable from every other place (ignoring trains)
        places = [p["stop"] for st in self.stations.values() for p in st["platforms"].values()] + list(self.portals)
        if places:
            reach = self._reachable(places[0])
            self.unreachable = [p for p in places if p not in reach]
        else:
            self.unreachable = []

    @staticmethod
    def is_led(node):
        return isinstance(node, int)

    def is_portal(self, node):
        return isinstance(node, str) and node in self.portals

    def _reachable(self, start):
        seen, todo = {start}, [start]
        while todo:
            n = todo.pop()
            for m in self.adj.get(n, ()):
                if m not in seen:
                    seen.add(m)
                    if not self.is_portal(m):
                        todo.append(m)
        return seen

    def station_side(self, place):
        """'west' / 'east' / 'center' for a station id or portal id."""
        info = self.stations.get(place) or self.portals.get(place) or {}
        return info.get("side", "center")

    def place_name(self, place):
        info = self.stations.get(place) or self.portals.get(place) or {}
        return info.get("name", place)

    def find_path(self, start, goals, blocked, rng=random, jitter=0.35):
        """Cheapest path from start to any node in goals, avoiding blocked nodes.

        Every node costs one (plus a little random jitter so equal routes through Gävle are
        spread out), so routes do not cut through junction loops past LEDs. Junctions take no
        travel time, they only count here. Portals can only be the start or the goal.
        Returns the node list (start first) or None.
        """
        goals = set(goals)
        dist = {start: 0.0}
        prev = {}
        heap = [(0.0, 0, start)]
        counter = 0
        while heap:
            d, _, node = heapq.heappop(heap)
            if d > dist.get(node, float("inf")):
                continue
            if node in goals and node != start:
                path = [node]
                while path[-1] != start:
                    path.append(prev[path[-1]])
                return path[::-1]
            if node != start and self.is_portal(node):
                continue  # never travel through an off-board area
            for nxt in self.adj.get(node, ()):
                if nxt in blocked:
                    continue
                if self.is_portal(nxt) and nxt not in goals:
                    continue
                cost = 1.0 + rng.random() * jitter
                nd = d + cost
                if nd < dist.get(nxt, float("inf")):
                    dist[nxt] = nd
                    prev[nxt] = node
                    counter += 1
                    heapq.heappush(heap, (nd, counter, nxt))
        return None
