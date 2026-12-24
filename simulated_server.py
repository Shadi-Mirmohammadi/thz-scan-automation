"""Simulated TeraControl server, for trying thz_scan.py without the instrument.

  python simulated_server.py      # leave it running and use thz_scan.py in a second terminal

It listens on the address thz_scan.py connects to and answers the commands that script sends.
The photocurrent is synthetic: a formula with round numbers, see photocurrent(). The banner, the
error text and the version strings are made up as well.
"""
import math
import re
import socket
import time

from thz_scan import HOST, PORT

PARAMS = {"fw-ver": '"simulated"', "hw-ver": '"simulated"', "serial-number": '"simulated"',
          "frequency-act": "500.0", "beeper-on": "#f"}
WRITABLE = ("frequency-act", "beeper-on")


def photocurrent(f):
    """Synthetic photocurrent in nA at f GHz: 1 GHz fringes, falling amplitude, a dip at 557 GHz."""
    amplitude = 100 * math.exp(-f / 500)
    dip = 1 - 0.8 / (1 + ((f - 557) / 3) ** 2)       # water vapor absorbs near 557 GHz
    return amplitude * dip * math.cos(2 * math.pi * f)


def answer(text, params):
    """Reply line for a command that reads or sets a parameter."""
    ref = re.fullmatch(r"\(param-ref '(\S+)\)", text)
    new = re.fullmatch(r"\(param-set! '(\S+) (\S+)\)", text)
    if ref and ref.group(1) in params:
        return params[ref.group(1)]
    if new and new.group(1) in params:
        if new.group(1) not in WRITABLE:
            return "-1"
        params[new.group(1)] = new.group(2)
        return "0"
    return "Error: unknown command " + text


def send(conn, text, packet):
    """Send text in pieces of at most packet bytes."""
    data = text.encode("ascii")
    for i in range(0, len(data), packet):
        conn.sendall(data[i:i + packet])
        time.sleep(0.001)


def serve(listener, greeting="simulated TeraControl\n> ", echo=False, int_time=0.3, packet=1024):
    """Answer one client after another. The options cover what a server may do differently."""
    params = dict(PARAMS)
    while True:
        conn, _ = listener.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        current, reset = 0, time.monotonic()
        try:
            with conn:
                send(conn, greeting, packet)
                for line in conn.makefile(encoding="ascii"):
                    text = line.strip()
                    if text == "(exec 'lock-in-reset)":
                        # one measurement per reset, at the frequency set by then
                        current, reset = photocurrent(float(params["frequency-act"])), time.monotonic()
                        reply = "0"
                    elif text == "(param-ref 'lock-in-value)":
                        valid = time.monotonic() - reset >= int_time
                        volts = current * 1e-9 * 1e6 if valid else 0      # nA through 1e6 V/A
                        reply = f"({volts:.9f} {'#t' if valid else '#f'})"
                    else:
                        reply = answer(text, params)
                    send(conn, (line if echo else "") + reply + "\n> ", packet)
        except ConnectionError:
            pass                                     # the client went away, wait for the next one


if __name__ == "__main__":
    print(f"simulated TeraControl server on {HOST}:{PORT}, stop with Ctrl+C", flush=True)
    try:
        serve(socket.create_server((HOST, PORT)))
    except KeyboardInterrupt:
        pass
