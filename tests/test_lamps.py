#!/usr/bin/env python3
"""Util lamps: effects and the events that start them."""
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_engine import make_engine  # noqa: E402  (also puts src/ on the path)
from lamps import OFF, Lamps  # noqa: E402

GREEN, RED = (0, 255, 0), (255, 0, 0)
REST = {"id": "rest", "enabled_on_init": True, "utils": [{"led": 0, "color": "green"}]}


class LampTest(unittest.TestCase):
    def lamps(self, *utils):
        self.now = 0.0
        network = make_engine()[0].network
        cfg = {"UTIL_PIXEL_LENGTH": 3, "STATUS_UTIL_LED": 1, "CODE_UTIL_LED": 2}
        pixels = type("Pixels", (dict,), {"show": lambda self: None})()
        lamps = Lamps([REST, *utils], pixels, cfg, {"green": GREEN, "red": RED, "off": OFF}.get, network,
                      random.Random(1), lambda: self.now, lambda m: None)
        lamps.run_init_utils()
        return lamps

    def play(self, lamps, trains, seconds, dt=0.05):
        """Colours of lamp 0, one per step. trains: nodes, or routes as tuples."""
        positions = [list(t) if isinstance(t, tuple) else [t] for t in trains]
        seen = []
        for _ in range(round(seconds / dt)):
            lamps.update(self.now, positions)
            seen.append(lamps.pixels[0])
            self.now += dt
        return seen

    @staticmethod
    def util(**kw):
        return {"id": "u", "utils": [{"led": 0, "color": "red"}], **kw}

    def test_train_at_position(self):
        lamps = self.lamps(self.util(when={"area": [33]}))
        for node, color in ((32, GREEN), (33, RED), (32, GREEN)):
            self.assertEqual(self.play(lamps, [node], 1)[-1], color)

    def test_number_of_trains_in_area(self):
        lamps = self.lamps(self.util(when={"area": ["gavle", "EAST", 27], "trains": 2}))
        for nodes, color in (([12], GREEN), ([12, 3], GREEN), ([12, 13], RED), ([27, "EAST"], RED), ([12, 13, 26], RED)):
            self.assertEqual(self.play(lamps, nodes, 0.05), [color], nodes)

    def test_direction(self):
        lamps = self.lamps(self.util(when={"area": [7, 21], "towards": ["J_X19", "J_STI"]}))
        for train, color in (((7, "J_X19"), RED), ((21, "J_STI"), RED), ((7, 8), GREEN), ((21, 20), GREEN), ((8, 7), GREEN)):
            self.assertEqual(self.play(lamps, [train], 0.05), [color], train)

    def test_on_route(self):
        when = {"area": [7, 21], "towards": ["J_X19", "J_STI"], "on_route": True}
        lamps = self.lamps(self.util(when=when))
        for route, color in (((15, "J_E8", 8, 7, "J_X19", 6), RED), ((7, "J_X19", 6), RED), (("J_X19", 6), GREEN),
                             ((6, "J_X19", 7, 8), GREEN), ((15,), GREEN)):
            self.assertEqual(self.play(lamps, [route], 0.05), [color], route)

    def test_effects(self):
        share = {}
        for effect in ("on", "off", "blink", "flash"):
            seen = self.play(self.lamps(self.util(effect=effect, interval=2, when={"area": [33]})), [33], 20)
            self.assertLessEqual(set(seen), {RED, OFF})
            share[effect] = seen.count(RED) / len(seen)
        self.assertEqual((share["on"], share["off"]), (1, 0))
        self.assertAlmostEqual(share["blink"], 0.5, delta=0.05)
        self.assertAlmostEqual(share["flash"], 0.1, delta=0.05)

    def test_effect_without_color_uses_resting_color(self):
        seen = self.play(self.lamps(self.util(effect="blink", when={"area": [33]}, utils=[{"led": 0}])), [33], 2)
        self.assertEqual(set(seen), {GREEN, OFF})

    def test_blink_keeps_the_color_of_another_event(self):
        steady = {"id": "a", "when": {"area": [33]}, "utils": [{"led": 0, "color": "red"}]}
        blink = {"id": "b", "effect": "blink", "when": {"area": [33]}, "utils": [{"led": 0}]}
        self.assertEqual(set(self.play(self.lamps(steady, blink), [33], 2)), {RED, OFF})

    def test_random_color(self):
        lamps = self.lamps(self.util(when={"area": [33]}, utils=[{"led": 0, "color": ["green", "red"]}, {"led": 1, "color": ["green", "red"]}]))
        used = set()
        for _ in range(50):
            self.assertEqual(set(self.play(lamps, [33], 0.5)), {RED})   # green is its resting colour
            colors = set()
            for _ in range(5):
                self.play(lamps, [33], 0.05)
                colors.add(lamps.pixels[1])
            self.assertEqual(len(colors), 1)    # the same during one event
            used |= colors
            self.play(lamps, [], 0.05)
        self.assertEqual(used, {GREEN, RED})

    def test_random(self):
        seen = self.play(self.lamps(self.util(when={"random": [10, 20], "duration": 5})), [], 3600, dt=0.5)
        starts = sum(a == GREEN and b == RED for a, b in zip(seen, seen[1:]))
        self.assertTrue(3600 / 26 <= starts <= 3600 / 14, starts)
        self.assertAlmostEqual(seen.count(RED) * 0.5 / starts, 5, delta=0.6)

    def test_always(self):
        seen = self.play(self.lamps(self.util(effect="blink", enabled_on_init=True)), [], 2)
        self.assertEqual(set(seen), {RED, OFF})

    def test_mistakes_are_reported(self):
        for bad in ({"effect": "wobble"}, {"utils": [{"led": 0, "color": []}]}, {"utils": [{"led": 0, "color": 5}]}, {"interval": 0}, {"when": {}}, {"when": {"area": [99]}}, {"when": {"area": "gavle"}},
                    {"when": {"area": ["gavle"], "trains": 0}}, {"when": {"area": [7], "towards": ["nowhere"]}}, {"when": {"area": [7], "on_route": 1}},
                    {"when": {"random": 5}}, {"when": {"random": [9, 1]}}, {"when": {"random": [1, 9], "pick": 0}}, {"when": {"area": [7], "duration": 0}}, {"when": {"area": [1], "random": [1, 2]}}, {"when": "gavle"}):
            with self.assertRaisesRegex(ValueError, "util 'u'", msg=bad):
                self.lamps(self.util(**bad))

    def test_supplied_events_all_happen(self):
        engine, clock = make_engine(seed=3)
        missing = set(engine.lamps.triggers)
        self.assertTrue(missing)
        for _ in range(24 * 3600 * 4):   # stops as soon as all have happened
            clock[0] += 0.25
            engine.tick()
            missing -= {uid for uid in missing if engine.lamps.triggers[uid].active(engine.now, engine.positions())}
            if not missing:
                break
        self.assertEqual(missing, set())

    def test_track_end_is_orange_while_a_train_is_at_the_platform(self):
        engine, clock = make_engine(seed=2)
        ends = {3: 8, 4: 9, 5: 12, 2: 1, 37: 39, 26: 25}   # platform LED -> lamp at the end of its track
        orange, green, seen = engine.color("orange"), engine.color("green"), set()
        for _ in range(2 * 3600 * 4):
            clock[0] += 0.25
            engine.tick()
            occupied = {route[0] for route in engine.positions()}
            for led, lamp in ends.items():
                self.assertEqual(engine.u_pixels[lamp], orange if led in occupied else green)
            seen |= occupied & set(ends)
        self.assertEqual(seen, set(ends))

    def test_every_letter_and_number_is_off_sometimes(self):
        engine, clock = make_engine(seed=6)
        signs = {2, 3, 4, 5, 6, 7, 10, 15, 16, 17, 29, 30, 31, 32, 33, 40, 41, 42, 43}
        dark, was_off = dict.fromkeys(signs, 0), set()
        for _ in range(4 * 3600 * 2):
            clock[0] += 0.5
            engine.tick()
            for led in signs:
                dark[led] = 0 if any(engine.u_pixels[led]) else dark[led] + 0.5
                if dark[led] >= 10:     # really off, not blinking
                    was_off.add(led)
            # a train at the station still shows
            if any(route[0] == 0 for route in engine.positions()) and not engine.lamps.triggers["sign_brynas_arrival"].until > engine.now:
                self.assertEqual(engine.u_pixels[3], engine.color("red"))
            if was_off == signs:
                break
        self.assertEqual(signs - was_off, set())

    def test_blinking_stays_calm(self):
        """The supplied signs should blink for events, but not all the time or all at once."""
        engine, clock = make_engine(seed=5)
        blinking = [uid for uid, u in engine.lamps.utils.items() if u.get("effect") in ("blink", "flash")]
        steps, some, many = 2 * 3600 * 4, 0, 0
        for _ in range(steps):
            clock[0] += 0.25
            engine.tick()
            active = sum(engine.lamps.triggers[uid].active(engine.now, engine.positions()) for uid in blinking)
            some += active >= 1
            many += active >= 3
        self.assertLess(some / steps, 0.4)
        self.assertLess(many / steps, 0.02)

    def test_area_with_duration(self):
        lamps = self.lamps(self.util(when={"area": [33], "duration": 4}))
        seen = self.play(lamps, [33], 10)
        self.assertAlmostEqual(seen.count(RED) * 0.05, 4, delta=0.11)
        self.assertEqual(seen[-1], GREEN)
        self.play(lamps, [], 1)
        self.play(lamps, [33], 0.05)                      # a new train starts it again ...
        self.assertEqual(self.play(lamps, [], 2)[-1], RED)   # ... for the whole time, even if it leaves
        self.assertEqual(self.play(lamps, [], 3)[-1], GREEN)

    def test_random_pick(self):
        items = [{"led": i, "color": "red"} for i in range(3)]
        lamps = self.lamps(self.util(when={"random": [5, 5], "duration": 5, "pick": 1}, utils=items))
        used = set()
        for _ in range(2000):
            self.play(lamps, [], 0.5, dt=0.5)
            red = [i for i in range(3) if lamps.pixels[i] == RED]
            self.assertLessEqual(len(red), 1)
            used.update(red)
        self.assertEqual(used, {0, 1, 2})

    def test_arrows_follow_the_train(self):
        """While a lit route has track 7 or 21 on it, the arrow in the travel direction is green."""
        engine, clock = make_engine(seed=2)
        west, east = {8, 20}, {"J_X19", "J_STI"}
        green, seen = engine.color("green"), set()
        for _ in range(4 * 3600 * 4):
            clock[0] += 0.25
            engine.tick()
            following = {b for route in engine.positions() for a, b in zip(route, route[1:]) if a in (7, 21)}
            expected = (green if following & west else OFF, green if following & east else OFF)
            self.assertEqual((engine.u_pixels[18], engine.u_pixels[19]), expected)
            seen.add(expected)
        self.assertEqual(len(seen), 4)   # none, west, east and both (two trains)


if __name__ == "__main__":
    unittest.main()
