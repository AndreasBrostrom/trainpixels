"""Numpad commands for the running trains.

The control center handles * and ** itself and sends every other command here, over a local
socket (cache.MAIN_SOCKET):
  <code>  send a train off now from the station or portal with that "code" (network.json)
  +  -    all trains one speed level faster / slower; repeat for more levels (+++)
  / +- -+ normal speed
  999     random colours on both strips for a while, then reset the board; again to stop

The words in LAMP_STATES only set the code lamp (CODE_UTIL_LED).

To add a command: write a function(engine, text) that returns True if it worked, and add its
pattern to COMMANDS.
"""
import re
import socket
import threading

import cache

TYPING, OK, ERROR = LAMP_STATES = ("typing", "ok", "error")


def call_train(engine, text):
    return engine.call_train(text)


def change_speed(engine, text):
    return engine.change_speed(len(text) if text[0] == "+" else -len(text))


def normal_speed(engine, text):
    engine.set_speed(1.0)
    return True


def random_show(engine, text):
    engine.random_show()
    return True


COMMANDS = [   # the first match counts
    (re.compile(r"999"), random_show),
    (re.compile(r"[0-9]+"), call_train),
    (re.compile(r"\++|-+"), change_speed),
    (re.compile(r"/|\+-|-\+"), normal_speed),
]


def handle(engine, text):
    if text in LAMP_STATES:
        engine.lamps.show_code(text)
        return
    action = next((a for pattern, a in COMMANDS if pattern.fullmatch(text)), None)
    if not action:
        engine.log(f"WARNING: unknown command '{text}'")
    engine.lamps.show_code(OK if action and action(engine, text) else ERROR)


def send(text):
    """Send a command to the running trains. Raises OSError if they are not running."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
        s.settimeout(2)
        s.sendto(text.encode(), cache.MAIN_SOCKET)


def show(state):
    """Set the code lamp, if the trains are running."""
    try:
        send(state)
    except OSError:
        pass


def _listen(sock, engine):
    while True:
        try:
            handle(engine, sock.recv(256).decode())
        except Exception as e:  # a bad command must not end the listener
            engine.log(f"WARNING: command failed: {e}")
            engine.lamps.show_code(ERROR)


def start_listener(engine):
    """Receive commands in a daemon thread."""
    cache.make_dir()
    cache.remove_file(cache.MAIN_SOCKET)  # left over from the previous run
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM)
    sock.bind(cache.MAIN_SOCKET)
    cache.fix_ownership(cache.MAIN_SOCKET)
    threading.Thread(target=_listen, args=(sock, engine), name="trainpixels-commands", daemon=True).start()
