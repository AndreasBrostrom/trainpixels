#!/usr/bin/env python3
"""Numpad commands: station codes, global speed and the hand-off from the control center."""
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from test_engine import make_engine  # noqa: E402  (also puts src/ on the path)
import cache  # noqa: E402
import commands  # noqa: E402
import main  # noqa: E402
import main_controlcenter as controlcenter  # noqa: E402
from engine import LIGHTING, MOVING, OFFBOARD, SPEED_LEVELS, WAITING  # noqa: E402
from network import Network, NetworkError  # noqa: E402


class CommandTest(unittest.TestCase):
    def setUp(self):
        self.engine, self.clock = make_engine()
        self.engine.tick()

    def tick(self, seconds=0.1):
        self.clock[0] += seconds
        self.engine.tick()

    def last_event(self):
        return self.engine.events[-1][1]

    def code(self, place):
        net = self.engine.network
        return (net.stations.get(place) or net.portals[place])["code"]

    def test_every_station_and_portal_has_a_code(self):
        net = self.engine.network
        self.assertEqual(set(net.place_by_code.values()), {*net.stations, *net.portals})

    def test_duplicate_code_is_refused(self):
        data = {"stations": {}, "links": [["W", 0], [0, "E"]], "portals": {"W": {"code": "1"}, "E": {"code": "1"}}}
        with self.assertRaises(NetworkError):
            Network(data, 1)

    def test_code_sends_waiting_train_off(self):
        train = next(t for t in self.engine.trains if t.state == WAITING)
        train.ready_at = 1000
        commands.handle(self.engine, self.code(train.place))
        self.tick()
        self.assertNotEqual(train.state, WAITING)
        self.assertFalse(train.called)

    def test_repeated_code_sends_the_next_train(self):
        e = self.engine
        first, second = [t for t in e.trains if t.state == WAITING][:2]
        platforms = e.network.stations["valbo"]["platforms"]
        for train, pid, ready in ((first, "B", 900), (second, "C", 800)):
            train.place, train.platform, train.node, train.ready_at = "valbo", pid, platforms[pid]["stop"], ready
        for t in e.trains:
            if t not in (first, second) and t.place == "valbo":
                t.called = True   # leave only the two in play
        commands.handle(e, self.code("valbo"))
        self.assertEqual((first.called, second.called), (False, True))
        commands.handle(e, self.code("valbo"))
        self.assertTrue(first.called)

    def test_called_train_gets_the_next_free_slot(self):
        e = self.engine
        train = next(t for t in e.trains if t.state == OFFBOARD)
        commands.handle(e, self.code(train.place))
        self.tick()
        self.assertEqual(train.state, OFFBOARD)  # the board is full: MAX_TRAINS still holds
        # another train leaves the board and could come straight back
        other = next(t for t in e.trains if t.state == WAITING)
        other.state, other.node, other.place, other.platform, other.ready_at = OFFBOARD, "EAST", "EAST", None, 0
        self.tick()
        self.assertNotEqual(train.state, OFFBOARD)
        self.assertEqual(other.state, OFFBOARD)
        self.assertLessEqual(e.onboard(), e.max_trains)

    def test_empty_station_does_nothing(self):
        for t in self.engine.trains:
            t.state = MOVING
        commands.handle(self.engine, self.code("gavle"))
        self.assertIn("no train to send off", self.last_event())
        self.assertFalse(any(t.called for t in self.engine.trains))

    def test_speed(self):
        e, train = self.engine, self.engine.trains[0]
        normal = e.step_time(train)
        commands.handle(e, "+")
        self.assertLess(e.step_time(train), normal)
        commands.handle(e, "--")
        self.assertGreater(e.step_time(train), normal)
        commands.handle(e, "+" * 50)
        self.assertEqual(e.speed, SPEED_LEVELS[-1])
        commands.handle(e, "-" * 50)
        self.assertEqual(e.speed, SPEED_LEVELS[0])
        for text in ("/", "+-", "-+"):
            commands.handle(e, "+++")
            commands.handle(e, text)
            self.assertEqual(e.step_time(train), normal)

    def test_speed_is_saved_until_the_next_run(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.multiple(cache, CACHE_DIR=d, SPEED_FILE=os.path.join(d, "speed")):
            main.restore_speed(self.engine)          # nothing saved yet
            self.assertEqual(self.engine.speed, 1.0)
            for command, speed in (("++", 2.0), ("---", 0.75), ("/", 1.0)):
                commands.handle(self.engine, command)
                following, _ = make_engine()
                main.restore_speed(following)
                self.assertEqual(following.speed, speed)
            for broken in ("", "fast", "nan", "77"):
                with open(cache.SPEED_FILE, "w") as f:
                    f.write(broken)
                following, _ = make_engine()
                main.restore_speed(following)
                self.assertEqual(following.speed, 1.0)

    def test_unknown_commands_change_nothing(self):
        for text in ("998", "+-+", "++-", "1+", "", ","):
            commands.handle(self.engine, text)
            self.assertIn("WARNING", self.last_event())
        self.assertEqual(self.engine.speed, 1.0)
        self.assertFalse(any(t.called for t in self.engine.trains))

    def test_code_lamp(self):
        e, led = self.engine, self.engine.cfg["CODE_UTIL_LED"]
        white, off = e.color("white"), (0, 0, 0)
        colors = {"typing": e.color("orange"), "ok": e.color("status_indicator_green"), "error": e.color("status_indicator_red")}
        self.assertEqual(len({white, off, *colors.values()}), 5)
        self.assertEqual(e.u_pixels[led], white)
        for text, result in (("+", "ok"), ("998", "error")):
            commands.handle(e, "typing")
            self.tick()
            self.assertEqual(e.u_pixels[led], colors["typing"])
            self.tick(60)
            self.assertEqual(e.u_pixels[led], colors["typing"])   # stays until ENTER
            commands.handle(e, text)
            seen = []
            for _ in range(15):
                self.tick()
                seen.append(e.u_pixels[led])
            self.assertEqual(set(seen), {colors[result], off, white})
            self.assertEqual(seen[-1], white)

    def test_random_show_then_reset(self):
        e = self.engine
        start = [(t.place, t.platform, t.node) for t in e.trains]
        for _ in range(3000):
            self.tick()
        while not e.reserved:   # until a train is under way with a lit route
            self.tick()
        commands.handle(e, "++")
        commands.handle(e, "999")
        now, track, util, seconds = e.now, set(), set(), 0
        self.tick()
        while e._show_end is not None:
            track.add(tuple(e.t_pixels.leds))
            util.add(tuple(e.u_pixels.leds))
            seconds += 0.1
            self.tick()
        self.assertAlmostEqual(seconds, e.cfg["RANDOM_SHOW_TIME"], delta=0.3)
        self.assertGreater(min(len(track), len(util)), 20)
        self.assertLess(e.now - now, 0.3)   # the trains stood still

        self.assertEqual([(t.place, t.platform, t.node) for t in e.trains], start)
        self.assertEqual(e.speed, 2.0)   # the speed is kept
        # the first train sets off at once, everything from before the show is gone
        leaving = [t for t in e.trains if t.state == LIGHTING]
        self.assertEqual(len(leaving), 1)
        self.assertEqual(set(e.reserved.values()), {leaving[0].id})
        self.assertEqual(sum(e.lamps.held.values()), len(leaving[0].utils_on))
        # only the trains and the new route are lit on the track, nothing is left from the show
        self.assertEqual({i for i, c in enumerate(e.t_pixels.leds) if any(c)},
                         {n for route in e.positions() for n in route if e.network.is_led(n)})
        for _ in range(3000):               # and traffic starts again
            self.tick()
        self.assertTrue(any(t.trips for t in e.trains))

    def test_random_show_can_be_stopped(self):
        commands.handle(self.engine, "999")
        self.tick()
        commands.handle(self.engine, "999")
        self.tick()
        self.assertIsNone(self.engine._show_end)

    def test_control_center_reaches_the_trains(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.multiple(cache, CACHE_DIR=d, MAIN_SOCKET=os.path.join(d, "main.sock")), \
                mock.patch.object(controlcenter, "run_command") as run, \
                mock.patch.object(controlcenter, "time"):
            with self.assertLogs(controlcenter.logger, "ERROR"):
                controlcenter.process_command("+")  # trains not running
            commands.start_listener(self.engine)
            controlcenter.process_command("+")
            deadline = time.monotonic() + 2
            while self.engine.speed == 1.0 and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertGreater(self.engine.speed, 1.0)
            run.assert_not_called()
            controlcenter.process_command("*")
            self.assertEqual(run.call_count, 3)
            controlcenter.process_command("**")
            run.assert_called_with("systemctl", "reboot")


if __name__ == "__main__":
    unittest.main()
