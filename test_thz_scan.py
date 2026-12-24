"""Tests of thz_scan.py against the simulated server. No instrument is needed."""
import os
import re
import socket
import threading
import time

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


def test_commands_of_one_point(monkeypatch):
    d = connect()
    sent, cmd = [], d.cmd
    monkeypatch.setattr(d, "cmd", lambda text: sent.append(text) or cmd(text))
    thz_scan.read_point(d, 450)
    assert sent == ["(param-set! 'frequency-act 450.0000)", "(exec 'lock-in-reset)", "(param-ref 'lock-in-value)"]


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
    names = sorted(name[16:] for name in os.listdir(tmp_path))
    assert names == ["500-501 GHz-air-1.txt", "500-501 GHz-air-3.txt", "500-501 GHz-sample-2.txt", "simulated.txt"]


@pytest.mark.parametrize("words", [[], ["help"], ["scan", "380", "530"]])
def test_usage_text_needs_no_server(words, monkeypatch, capsys):
    monkeypatch.setattr(thz_scan, "DeCoF", None)
    thz_scan.main(words)
    assert "Usage" in capsys.readouterr().out
