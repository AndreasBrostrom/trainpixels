#!/usr/bin/env python3
"""LED strip setup (NeoPixel on the Pi, dummy pixels elsewhere) and colour lookup."""


def create_pixels(config, force_dummy=False, quiet=False):
    """Return (track_pixels, util_pixels, backend) where backend is "hardware" or "dummy"."""
    track_len = config["TRACK_PIXEL_LENGTH"]
    util_len = config["UTIL_PIXEL_LENGTH"]
    brightness = config["BRIGHTNESS"]
    if not force_dummy:
        try:
            import board
            import neopixel
            t = neopixel.NeoPixel(getattr(board, config["TRACK_PIN"]), track_len, brightness=brightness, auto_write=False)
            u = neopixel.NeoPixel(getattr(board, config["UTIL_PIN"]), util_len, brightness=brightness, auto_write=False)
            return t, u, "hardware"
        except Exception as error:
            if not quiet:
                print("\033[93mWARNING: Neopixel library not supported on this platform. Using dummy classes.\033[0m")
                print(f"\033[93m         Error details: {error}\033[0m")
    from debug import DummyPixels
    t = DummyPixels(config["TRACK_PIN"], track_len, brightness=brightness, auto_write=False)
    u = DummyPixels(config["UTIL_PIN"], util_len, brightness=brightness, auto_write=False)
    return t, u, "dummy"


def make_color_lookup(color_table, warn=print):
    """name -> (r, g, b) with the colour's own brightness applied. Unknown names are off."""
    cache = {}
    warned = set()

    def color(name):
        if name in cache:
            return cache[name]
        if name not in color_table:
            if name not in warned:
                warn(f"\033[93mWARNING: Color '{name}' not found in color table, using default (off)\033[0m")
                warned.add(name)
            return (0, 0, 0)
        r, g, b, *rest = color_table[name]
        br = rest[0] if rest else 1.0
        cache[name] = (int(r * br), int(g * br), int(b * br))
        return cache[name]
    return color
