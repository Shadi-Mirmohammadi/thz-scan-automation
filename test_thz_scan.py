"""Tests of thz_scan.py against the simulated server. No instrument is needed."""
import os
import re
import socket
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

import pytest

import simulated_server
import thz_scan
from simulated_server import photocurrent
from thz_scan import DeCoF


@pytest.fixture(autouse=True)
def quick(monkeypatch, tmp_path):
    """Skip the waiting times, which only the instrument needs, and save into a temporary folder."""
    monkeypatch.setattr(thz_scan, "SETTLE", 0)
    monkeypatch.setattr(thz_scan, "INT_TIME", 0)
    monkeypatch.setattr(thz_scan, "TUNING", 1e9)
    monkeypatch.setattr(thz_scan, "OUT_DIR", str(tmp_path))


def connect(int_time=0, **options):
    """Start a simulated server on a free port and connect to it."""
    listener = socket.create_server(("127.0.0.1", 0))
    options["int_time"] = int_time
    threading.Thread(target=simulated_server.serve, args=(listener,), kwargs=options, daemon=True).start()
    return DeCoF(port=listener.getsockname()[1])


@pytest.mark.parametrize("options", [
    {},
    {"greeting": "> "},                     # prompt but no banner
    {"greeting": ""},                       # nothing is sent before the first command
    {"greeting": "banner\r\n> "},
    {"echo": True},
    {"packet": 1},                          # every byte in its own packet, so prompts arrive split
    {"packet": 3, "echo": True},
])
def test_replies(options):
    d = connect(**options)
    assert d.ref("fw-ver") == '"simulated"'
    assert d.set("frequency-act", "450.0000") == "0"
    assert d.ref("frequency-act") == "450.0000"
    assert thz_scan.read_point(d, 500.3) == pytest.approx(photocurrent(500.3), abs=1e-5)


def test_error_replies():
    d = connect()
    with pytest.raises(RuntimeError, match="Error:"):
        d.ref("no-such-parameter")
    with pytest.raises(RuntimeError, match="returned -1"):
        d.set("fw-ver", "1")                # read-only, the server returns a negative number
    assert d.ref("beeper-on") == "#f"       # the connection still works afterwards


@pytest.mark.parametrize("start, first_wait", [(450, 0.05), (400, 1.05)])       # 50 GHz at 50 GHz/s take 1 s
def test_commands_and_waits_of_one_point(start, first_wait, monkeypatch):
    d = connect()
    order, cmd, d.at = [], d.cmd, start
    monkeypatch.setattr(d, "cmd", lambda text: order.append(text) or cmd(text))
    monkeypatch.setattr(thz_scan, "SETTLE", 0.05)
    monkeypatch.setattr(thz_scan, "INT_TIME", 0.3)
    monkeypatch.setattr(thz_scan, "TUNING", 50)
    monkeypatch.setattr(thz_scan, "time", SimpleNamespace(sleep=order.append))
    thz_scan.read_point(d, 450)
    assert order == ["(param-set! 'frequency-act 450.0000)", first_wait,
                     "(exec 'lock-in-reset)", 0.3, "(param-ref 'lock-in-value)"]


@pytest.mark.parametrize("reply", ["-1", "error: busy", "Laser not ready", ""])
def test_a_refused_setting_is_an_error(reply, monkeypatch):
    d = connect()
    monkeypatch.setattr(d, "_read_to_prompt", lambda timeout=None: reply + "\n")
    with pytest.raises(RuntimeError):
        d.set("frequency-act", "450.0000")


def test_a_refused_reset_is_an_error(monkeypatch):
    d = connect()
    cmd = d.cmd
    monkeypatch.setattr(d, "cmd", lambda text: "-1" if "lock-in-reset" in text else cmd(text))
    with pytest.raises(RuntimeError, match="450"):
        thz_scan.read_point(d, 450)


def test_an_older_scan_is_never_overwritten(monkeypatch, capsys):
    monkeypatch.setattr(thz_scan.time, "strftime", lambda pattern: "20260101_120000_")
    path = thz_scan.scan(connect(), 500, 501, 1, "same")
    before = open(path).read()
    capsys.readouterr()
    with pytest.raises(FileExistsError):
        thz_scan.scan(connect(), 600, 601, 1, "same")
    assert open(path).read() == before
    assert "saved" not in capsys.readouterr().out


def test_waits_for_a_valid_value():
    d = connect(int_time=0.3)
    start = time.monotonic()
    assert thz_scan.read_point(d, 450) == pytest.approx(photocurrent(450), abs=1e-5)
    assert time.monotonic() - start >= 0.3


def test_value_that_never_gets_valid():
    with pytest.raises(TimeoutError, match="450 GHz"):
        thz_scan.read_point(connect(int_time=1e6), 450)


def test_volts_to_nanoampere(monkeypatch):
    d = connect()
    monkeypatch.setattr(d, "ref", lambda name: "(0.0125 #t)")
    assert thz_scan.read_point(d, 450) == pytest.approx(12.5)      # 12.5 mV / (1e6 V/A) = 12.5 nA


@pytest.mark.parametrize("f", [49.9, 1100.1])
def test_frequency_limits(f):
    d = connect()
    with pytest.raises(ValueError):
        thz_scan.read_point(d, f)
    assert d.ref("frequency-act") == "500.0"                       # nothing was sent


def test_number_of_points():
    f = thz_scan.frequencies(380, 530, 0.04)
    assert (len(f), f[0], f[-1]) == (3751, 380, pytest.approx(530))
    assert len(thz_scan.frequencies(380.2, 480.4, 0.1)) == 1003     # 100.2 / 0.1 gives 1001.9999999999999
    assert thz_scan.frequencies(1098, 1100, 0.7) == pytest.approx([1098, 1098.7, 1099.4])
    assert thz_scan.frequencies(450, 450, 0.04) == [450]


@pytest.mark.parametrize("bad", [(530, 380, 0.04), (380, 530, 0), (380, 530, -0.04), (1000, 1200, 1), (10, 100, 1)])
def test_bad_ranges_stop_before_the_scan(bad, tmp_path):
    with pytest.raises(ValueError):
        thz_scan.scan(connect(), *bad, "bad")
    assert os.listdir(tmp_path) == []


def test_scan_file():
    path = thz_scan.scan(connect(), 500, 502, 0.25, "0deg/90deg: air?")
    assert re.fullmatch(r"\d{8}_\d{6}_0deg-90deg- air-\.txt", os.path.basename(path))
    lines = open(path).read().split("\n")
    assert lines[0] == "Frequency (GHz)\tTHz Photocurrent (nA)"
    assert lines[-1] == "" and len(lines) == 1 + 9 + 1
    for i, line in enumerate(lines[1:-1]):
        f = 500 + 0.25 * i
        assert line == f"{f:.3f}\t{photocurrent(f):.3f}"


def test_time_left_does_not_count_the_jump_to_the_start(monkeypatch, capsys):
    monkeypatch.setattr(thz_scan, "TUNING", 1000)
    thz_scan.scan(connect(), 1000, 1100, 1, "jump")                 # 0.5 s from 500 GHz, then 101 quick points
    left = re.search(r"about +([\d.]+) min left", capsys.readouterr().out).group(1)
    assert float(left) < 0.5                                        # 0.8 with the jump


def test_lost_connection_keeps_the_points(monkeypatch, tmp_path, capsys):
    d, read_point = connect(), thz_scan.read_point
    on_disk = []

    def lose_connection_at_505(d, f):
        if f == 505:
            on_disk.extend(open(tmp_path / os.listdir(tmp_path)[0]).readlines())    # before the file is closed
            d.close()
        return read_point(d, f)

    monkeypatch.setattr(thz_scan, "read_point", lose_connection_at_505)
    with pytest.raises(OSError):
        thz_scan.scan(d, 500, 510, 1, "lost")
    assert len(on_disk) == 1 + 5                                    # header and 500 to 504 GHz
    assert "saved 5 of 11 points" in capsys.readouterr().out


def test_command_line(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(thz_scan, "DeCoF", connect)
    monkeypatch.setattr("builtins.input", lambda text: "")
    thz_scan.main(["test"])
    thz_scan.main(["point", "450"])
    assert "450.000 GHz: 40.631 nA" in capsys.readouterr().out
    thz_scan.main(["scan", "500", "501", "0.5", "simulated"])
    thz_scan.main(["sequence", "500", "501", "0.5", "air", "sample", "air"])
    files = sorted(os.listdir(tmp_path), key=lambda name: name[16:])
    names = [name[16:] for name in files]
    assert names == ["500-501 GHz-air-1.txt", "500-501 GHz-air-3.txt", "500-501 GHz-sample-2.txt", "simulated.txt"]
    for name in files:
        assert len(open(tmp_path / name).readlines()) == 1 + 3      # header, 500, 500.5 and 501 GHz


@pytest.mark.parametrize("words", [[], ["help"], ["scan", "380", "530"]])
def test_usage_text_needs_no_server(words, monkeypatch, capsys):
    monkeypatch.setattr(thz_scan, "DeCoF", None)
    thz_scan.main(words)
    assert "Usage" in capsys.readouterr().out


def plot(*words):
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "plot_scan.py")
    return subprocess.run([sys.executable, script, *map(str, words)], capture_output=True, text=True)


@pytest.mark.parametrize("points", [0, 1, 2])
def test_plot_of_a_scan_that_stopped_early(points, tmp_path):
    path = tmp_path / "short.txt"
    path.write_text("Frequency (GHz)\tTHz Photocurrent (nA)\n" + "500.000\t1.000\n501.000\t2.000\n"[:14 * points])
    run = plot(path)
    assert "Traceback" not in run.stderr
    assert (run.returncode == 0) == (tmp_path / "short.png").exists() == (points == 2)
    if points < 2:
        assert f"has {points} points" in run.stderr


def test_plot_without_a_scan_gives_a_short_message(tmp_path):
    assert "python plot_scan.py" in plot().stderr
    run = plot(tmp_path / "missing.txt")
    assert "No such file" in run.stderr and "Traceback" not in run.stderr
