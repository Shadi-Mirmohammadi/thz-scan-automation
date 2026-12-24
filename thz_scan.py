"""Automated frequency scans on a TOPTICA cw-THz system (Sys DC 110 / TeraControl 110).

Talks to TeraControlServerDeCoF over TCP (127.0.0.1:50300) with the Scheme commands in TOPTICA's
software documentation: frequency-act, lock-in-reset, lock-in-value, beeper-on.

On the instrument:
  1. Open TOPAS_cwTerahertzControl (it starts and configures the server).
  2. Set Tx bias, lock-in integration time and amplifier gain there, as usual.
     These can only be set in the GUI, not from this script.
  3. Do not press Scan in the GUI while this script runs.
The script never controls the pump laser.

Without the instrument: start simulated_server.py first, the commands below are the same.

Usage (Python 3, no extra packages):
  python thz_scan.py test
  python thz_scan.py point 450
  python thz_scan.py scan 380 530 0.04 "380-530 GHz-air"
  python thz_scan.py sequence 380 530 0.04 air sample air
"""
import os
import re
import socket
import sys
import time

HOST, PORT = "127.0.0.1", 50300
GAIN = 1e6            # transimpedance gain in V/A, same as the GUI setting 10^6 V/A
INT_TIME = 0.300      # lock-in integration time in s, same as the GUI "Int. Time"
SETTLE = 0.050        # wait after each frequency step before resetting the lock-in, s
TUNING = 50.0         # GHz/s, half of the maximum tuning speed, for the jump to the start of a scan
F_MIN, F_MAX = 50.0, 1100.0   # limits of the LF profile (DFB 1414, DFB 1416)
OUT_DIR = os.path.dirname(os.path.abspath(__file__))
WORDS = {"test": 1, "point": 2, "scan": 5, "sequence": 5}   # words each command needs


class DeCoF:
    def __init__(self, host=HOST, port=PORT, timeout=5.0):
        self.s = socket.create_connection((host, port), timeout=timeout)
        self.s.settimeout(timeout)
        self.buf = ""
        try:                       # the server may send a banner and a first prompt
            self._read_to_prompt(timeout=2.0)
        except socket.timeout:
            pass
        self.at = float(self.ref("frequency-act"))      # GHz, where the lasers are now

    def _read_to_prompt(self, timeout=None):
        if timeout is not None:
            self.s.settimeout(timeout)
        while not (self.buf.endswith("\n> ") or self.buf == "> "):
            chunk = self.s.recv(4096)
            if not chunk:
                raise ConnectionError("server closed the connection")
            self.buf += chunk.decode("ascii", errors="replace").replace("\r", "")
        out, self.buf = self.buf[:-2], ""
        return out

    def cmd(self, text):
        self.s.sendall((text + "\n").encode("ascii"))
        out = self._read_to_prompt(timeout=10.0)
        lines = [line for line in out.split("\n") if line.strip()]
        if lines and lines[0].strip() == text.strip():      # drop the echo, if echo is on
            lines = lines[1:]
        for line in lines:
            if line.lower().startswith("error"):
                raise RuntimeError(f"{text} -> {line}")
        return lines[-1].strip() if lines else ""

    def ref(self, name):
        return self.cmd(f"(param-ref '{name})")

    def set(self, name, value):
        r = self.cmd(f"(param-set! '{name} {value})")
        if not r.isdigit():         # zero or a positive number means success
            raise RuntimeError(f"param-set! {name} {value} returned {r or 'nothing'}")
        return r

    def close(self):
        self.s.close()


def move(d, f):
    """Set the frequency (GHz) and give the lasers the time to get there."""
    if not F_MIN <= f <= F_MAX:
        raise ValueError(f"{f} GHz is outside {F_MIN}-{F_MAX} GHz")
    d.set("frequency-act", f"{f:.4f}")
    time.sleep(SETTLE + abs(f - d.at) / TUNING)
    d.at = f


def read_point(d, f):
    """Set the frequency (GHz), integrate once, return the photocurrent in nA."""
    move(d, f)
    if d.cmd("(exec 'lock-in-reset)").startswith("-"):
        raise RuntimeError(f"lock-in-reset was refused at {f} GHz")
    time.sleep(INT_TIME)
    for _ in range(100):
        m = re.match(r"\(\s*(\S+)\s+(#[tf])\s*\)", d.ref("lock-in-value"))
        if m and m.group(2) == "#t":
            return float(m.group(1)) / GAIN * 1e9
        time.sleep(0.02)
    raise TimeoutError(f"lock-in value not valid at {f} GHz")


def frequencies(fmin, fmax, step):
    """Frequencies in GHz from fmin up to at most fmax, after checking the whole range."""
    if not (F_MIN <= fmin <= fmax <= F_MAX and step > 0):
        raise ValueError(f"need {F_MIN} <= start <= stop <= {F_MAX} GHz and a step above 0")
    n = int((fmax - fmin) / step + 1e-6) + 1        # 1e-6 absorbs rounding when the step divides evenly
    return [fmin + i * step for i in range(n)]


def scan(d, fmin, fmax, step, name):
    """Scan up from fmin to fmax and save in the same format as the TOPAS software."""
    freqs = frequencies(fmin, fmax, step)
    name = re.sub(r'[<>:"/\\|?*]', "-", name)       # Windows does not allow these in file names
    path = os.path.join(OUT_DIR, time.strftime("%Y%m%d_%H%M%S_") + name + ".txt")
    n, done, t0 = len(freqs), 0, time.time()
    with open(path, "x") as fh:                     # "x" never overwrites an older scan
        try:
            fh.write("Frequency (GHz)\tTHz Photocurrent (nA)\n")
            move(d, freqs[0])                       # can take seconds, so the clock starts after it
            t0 = time.time()
            for f in freqs:
                fh.write(f"{f:.3f}\t{read_point(d, f):.3f}\n")
                fh.flush()                          # a scan that stops early keeps every point
                done += 1
                if done % 200 == 1:
                    el = time.time() - t0
                    left = el / done * (n - done)
                    print(f"  {f:8.3f} GHz  {done}/{n}  {el / 60:5.1f} min, about {left / 60:5.1f} min left", flush=True)
        finally:
            print(f"saved {done} of {n} points in {path} ({(time.time() - t0) / 60:.1f} min)")
    return path


def main(a):
    if not a or a[0] not in WORDS or len(a) < WORDS[a[0]]:
        print(__doc__)
        return
    try:
        d = DeCoF()
    except ConnectionRefusedError:
        sys.exit(f"nothing answers on {HOST}:{PORT}. Open TOPAS_cwTerahertzControl or start simulated_server.py.")
    try:
        if a[0] == "test":                       # read-only, plus one beep
            for p in ("fw-ver", "hw-ver", "serial-number", "frequency-act", "lock-in-value"):
                print(f"{p:15s} {d.ref(p)}")
            d.set("beeper-on", "#t")
            try:
                time.sleep(0.3)
            finally:
                d.set("beeper-on", "#f")
            print("if the TeraControl beeped, the connection works")
        elif a[0] == "point":
            print(f"{float(a[1]):.3f} GHz: {read_point(d, float(a[1])):.3f} nA")
        elif a[0] == "scan":
            scan(d, float(a[1]), float(a[2]), float(a[3]), a[4])
        elif a[0] == "sequence":                 # e.g. air sample air, the sample is changed by hand
            fmin, fmax, step = map(float, a[1:4])
            for k, label in enumerate(a[4:], 1):
                input(f"\n[{k}/{len(a) - 4}] Set up '{label}', then press Enter to scan...")
                scan(d, fmin, fmax, step, f"{fmin:g}-{fmax:g} GHz-{label}-{k}")
    finally:
        d.close()


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except KeyboardInterrupt:
        sys.exit("stopped")
    except (ValueError, RuntimeError, OSError) as error:
        sys.exit(f"{type(error).__name__}: {error}")
