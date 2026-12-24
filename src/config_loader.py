#!/usr/bin/env python3
"""Load config.json, network.json, trains.d/ and utils.d/.

Search order for every item: ~/.config/trainpixels/ first, then the src/ folder (test data).
"""
import json
import os

SRC_DIR = os.path.dirname(os.path.abspath(__file__))
HOME_DIR = os.path.join(os.path.expanduser("~"), ".config", "trainpixels")

DEFAULTS = {
    "TRACK_PIXEL_LENGTH": 42,
    "UTIL_PIXEL_LENGTH": 44,
    "TRACK_PIN": "D19",
    "UTIL_PIN": "D21",
    "STATUS_UTIL_LED": 13,
    "CODE_UTIL_LED": 14,           # shows numpad input: orange = typing, green = accepted, red = failed
    "RANDOM_SHOW_TIME": 10.0,      # seconds of random colours on both strips (numpad 999)
    "BRIGHTNESS": 0.2,
    "TRACK_SPEED_MODIFIER": 0.2,   # base time per LED step = 10 * TRACK_SPEED_MODIFIER seconds
    "MAX_TRAINS": 4,               # trains on the board at the same time
    "LIGHT_UP_TIME": 2.0,          # seconds a route is shown white before the train moves
    "OFFBOARD_STEPS": 3,           # steps it takes to leave/enter the board through a portal
    "RETRY_TIME": 3.0,             # seconds before a blocked train looks for a route again
    "PORTAL_CHANCE": 0.2,          # chance that a departing train heads off the board
    "DWELL_TIME": [10, 30],        # default seconds a train waits at a platform
    "OFFBOARD_TIME": [20, 60],     # default seconds a train stays off the board
    "TRAIN_COLOR": "red",
    "ROUTE_COLOR": "white",
    "COLOR_TABLE": {},
}


class ConfigError(Exception):
    pass


def _first(*candidates, need_files=False):
    for p in candidates:
        if os.path.exists(p) and (not need_files or any(f.endswith(".json") for f in os.listdir(p))):
            return p
    return None


def _read_json(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path}: invalid JSON ({e})") from e


def config_path():
    return _first(os.path.join(HOME_DIR, "config.json"), os.path.join(SRC_DIR, "config.json"))


def network_path():
    return _first(os.path.join(HOME_DIR, "network.json"), os.path.join(SRC_DIR, "network.json"))


def dir_path(name):
    return _first(os.path.join(HOME_DIR, name), os.path.join(SRC_DIR, name), need_files=True)


def load_config():
    path = config_path()
    if not path:
        raise ConfigError(f"config.json not found in {HOME_DIR} or {SRC_DIR}")
    cfg = dict(DEFAULTS)
    cfg.update(_read_json(path))
    return cfg


def load_json_dir(name):
    path = dir_path(name)
    items = []
    if path:
        for filename in sorted(os.listdir(path)):
            if filename.endswith(".json"):
                item = _read_json(os.path.join(path, filename))
                item.setdefault("_file", filename)
                items.append(item)
    return items


def load_all():
    """Return everything the engine needs. Raises ConfigError on missing/broken files."""
    npath = network_path()
    if not npath:
        raise ConfigError(f"network.json not found in {HOME_DIR} or {SRC_DIR}")
    return {
        "config": load_config(),
        "network": _read_json(npath),
        "trains": load_json_dir("trains.d"),
        "utils": load_json_dir("utils.d"),
        "paths": {
            "config": config_path(),
            "network": npath,
            "trains": dir_path("trains.d"),
            "utils": dir_path("utils.d"),
        },
    }
