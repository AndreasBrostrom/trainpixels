#!/usr/bin/env python3
"""LED test: runs a rainbow on both strips, using the pins and lengths from config.json."""
import argparse
import time

from config_loader import load_config
from pixels import create_pixels, rainbow, turn_off


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    config = load_config()
    track, util, backend = create_pixels(config)
    print(f"Track strip: {config['TRACK_PIN']} ({len(track)} pixels)")
    print(f"Util strip:  {config['UTIL_PIN']} ({len(util)} pixels)")
    print(f"Backend:     {backend}")
    print("Press Ctrl+C to stop")
    frame = 0
    try:
        while True:
            for strip in (track, util):
                rainbow(strip, frame * 2, 0.3)
            frame += 1
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    finally:
        turn_off(track, util)
        print("\nLEDs turned off.")


if __name__ == "__main__":
    main()
