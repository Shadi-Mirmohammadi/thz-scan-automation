"""Automated frequency scans, written for a TOPTICA cw-THz system (Sys DC 110 / TeraControl 110).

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
import socket, sys, time, os, re

HOST, PORT = "127.0.0.1", 50300
GAIN = 1e6            # transimpedance gain in V/A, same as the GUI setting 10^6 V/A
INT_TIME = 0.300      # lock-in integration time in s, same as the GUI "Int. Time"
SETTLE = 0.050        # wait after each frequency step before resetting the lock-in, s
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
        lines = [l for l in out.split("\n") if l.strip()]
        if lines and lines[0].strip() == text.strip():      # drop the echo, if echo is on
            lines = lines[1:]
        for l in lines:
            if l.startswith("Error:"):
                raise RuntimeError(f"{text} -> {l}")
        return lines[-1].strip() if lines else ""

    def ref(self, name):
        return self.cmd(f"(param-ref '{name})")

    def set(self, name, value):
        r = self.cmd(f"(param-set! '{name} {value})")
        if r.lstrip("-").isdigit() and int(r) < 0:
            raise RuntimeError(f"param-set! {name} {value} returned {r}")
        return r

    def close(self):
        self.s.close()


def read_point(d, f):
    """Set the frequency (GHz), integrate once, return the photocurrent in nA."""
    if not F_MIN <= f <= F_MAX:
        raise ValueError(f"{f} GHz is outside {F_MIN}-{F_MAX} GHz")
    d.set("frequency-act", f"{f:.4f}")
    time.sleep(SETTLE)
    d.cmd("(exec 'lock-in-reset)")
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
    try:
        with open(path, "w") as fh:
            fh.write("Frequency (GHz)\tTHz Photocurrent (nA)\n")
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
            d.set("beeper-on", "#t"); time.sleep(0.3); d.set("beeper-on", "#f")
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
    main(sys.argv[1:])
