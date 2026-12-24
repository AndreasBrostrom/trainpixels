#!/usr/bin/env python3
"""Engine checks with the real network.json / trains.d, using dummy LEDs and a fake clock.

Run: python3 -m unittest discover -s tests
"""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "src"))

from config_loader import load_all  # noqa: E402
from engine import OFFBOARD, Engine  # noqa: E402
from pixels import create_pixels, make_color_lookup  # noqa: E402


def make_engine(seed=1, max_trains=None):
    data = load_all()
    t, u, _ = create_pixels(data["config"], force_dummy=True, quiet=True)
    clock = [0.0]
    e = Engine(data, t, u, make_color_lookup(data["config"]["COLOR_TABLE"]),
               log=lambda m: None, rng=random.Random(seed), clock=lambda: clock[0])
    if max_trains is not None:
        e.max_trains = max_trains
    e.lamps.run_init_utils()
    e.place_initial()
    return e, clock


class EngineTest(unittest.TestCase):
    def run_for(self, e, clock, seconds, dt=0.1, check=None):
        for _ in range(int(seconds / dt)):
            clock[0] += dt
            e.tick()
            if check:
                check(e)

    def test_network_is_connected(self):
        e, _ = make_engine()
        self.assertEqual(e.network.unreachable, [])

    def test_trains_never_collide_and_limit_holds(self):
        for seed in (1, 2, 3):
            e, clock = make_engine(seed)

            def check(e):
                self.assertLessEqual(e.onboard(), e.max_trains)
                on_board = [t.node for t in e.trains if t.state != OFFBOARD and not e.network.is_portal(t.node)]
                self.assertEqual(len(on_board), len(set(on_board)), f"two trains on one LED: {on_board}")
                for t in e.trains:
                    owner = e.reserved.get(t.node)
                    if t.state != OFFBOARD and owner is not None:
                        self.assertEqual(owner, t.id, f"{t.id} stands on a node reserved by {owner}")
                frame = [e.t_pixels[i] for i in range(len(e.t_pixels))]
                red = e.color(e.cfg["TRAIN_COLOR"])
                shown = sum(1 for c in frame if c == red)
                visible = sum(1 for t in e.trains if t.state != OFFBOARD and e.network.is_led(t.node))
                self.assertEqual(shown, visible)

            self.run_for(e, clock, 1800, check=check)
            self.assertTrue(all(t.trips > 0 for t in e.trains), {t.id: t.trips for t in e.trains})

    def test_every_platform_and_portal_gets_used(self):
        e, clock = make_engine(seed=7)
        seen = set()

        def check(e):
            for t in e.trains:
                if t.state == "waiting":
                    seen.add((t.place, t.platform))
                elif t.state == OFFBOARD:
                    seen.add((t.place, None))

        self.run_for(e, clock, 4 * 3600, dt=0.25, check=check)
        expected = {(sid, pid) for sid, st in e.network.stations.items() for pid in st["platforms"]}
        expected |= {(p, None) for p in e.network.portals}
        self.assertEqual(expected - seen, set())

    def test_valbo_holds_at_most_three(self):
        e, clock = make_engine(seed=4)
        stops = {p["stop"] for p in e.network.stations["valbo"]["platforms"].values()}
        self.assertEqual(len(stops), 3)

        def check(e):
            waiting = [t for t in e.trains if t.state == "waiting" and t.place == "valbo"]
            self.assertLessEqual(len(waiting), 3)
            self.assertTrue(all(t.node in stops for t in waiting))

        self.run_for(e, clock, 1800, check=check)

    def test_max_trains_zero_empties_board(self):
        e, clock = make_engine(seed=5, max_trains=0)
        # trains that started on a station stay there, nobody new enters
        start = sum(1 for t in e.trains if t.state != OFFBOARD)
        self.run_for(e, clock, 600)
        self.assertLessEqual(e.onboard(), start)
        self.assertTrue(all(t.state == OFFBOARD for t in e.trains if t.start in e.network.portals))

    def test_board_never_stands_still(self):
        for seed, speed in ((1, 1.0), (2, 1.0), (3, 4.0)):
            e, clock = make_engine(seed)
            e.speed = speed
            seen = {"at": None, "since": 0.0, "longest": 0.0}

            def check(e):
                at = [t.node if e.network.is_led(t.node) else None for t in e.trains]
                if at != seen["at"]:
                    seen["at"], seen["since"] = at, clock[0]
                seen["longest"] = max(seen["longest"], clock[0] - seen["since"])

            self.run_for(e, clock, 3600, check=check)
            self.assertLess(seen["longest"], 10, f"seed {seed}, speed {speed}")

    def test_utils_are_released(self):
        e, clock = make_engine(seed=6)
        self.run_for(e, clock, 1800)
        active = sum(len(t.utils_on) for t in e.trains)
        self.assertEqual(sum(e.lamps.held.values()), active)


if __name__ == "__main__":
    unittest.main()
