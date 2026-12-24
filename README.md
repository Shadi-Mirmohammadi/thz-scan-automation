# THz Scan Automation

[![tests](https://github.com/Shadi-Mirmohammadi/thz-scan-automation/actions/workflows/tests.yml/badge.svg)](https://github.com/Shadi-Mirmohammadi/thz-scan-automation/actions/workflows/tests.yml)

`thz_scan.py` steps the frequency of a continuous-wave THz system, reads the lock-in photocurrent at each step and saves the scan as a text file. I use it on a TOPTICA cw-THz system (Sys DC 110 with the TeraControl 110 lock-in unit), where it talks to the TeraControl server over TCP. A simulated server that answers the same commands is included, so the script and its tests run without the instrument.

![Simulated scan from 540 to 575 GHz with a dip at 557 GHz](example/simulated_scan.png)

*Scan of the simulated server from 540 to 575 GHz in steps of 0.04 GHz, 876 points in 5.3 minutes. The photocurrent is synthetic: fringes every 1 GHz and a dip at 557 GHz, where water vapor absorbs. The right panel shows the single points of the shaded range.*

## Run it without the instrument

Python 3 without extra packages, tested with 3.9 and 3.13. Start the simulated server in one terminal:

```
git clone https://github.com/Shadi-Mirmohammadi/thz-scan-automation
cd thz-scan-automation
python simulated_server.py
```

Then scan from a second terminal, in the same folder (151 points, about 1 minute):

```
python thz_scan.py scan 550 565 0.1 simulated
```

For the figure and the tests:

```
pip install -r requirements.txt
python plot_scan.py example/simulated_scan.txt "Simulated scan (synthetic photocurrent)"
pytest
```

## Commands

| Command | What it does |
|---|---|
| `python thz_scan.py test` | Checks the connection. |
| `python thz_scan.py point 450` | Takes one reading at 450 GHz. |
| `python thz_scan.py scan 380 530 0.04 "380-530 GHz-air"` | Takes one scan: start, stop and step in GHz, file name. |
| `python thz_scan.py sequence 380 530 0.04 air sample air` | Takes several scans. Enter starts each one. |

Scans are saved next to the script as `date_time_name.txt`, in the format of a scan saved from the GUI: two columns with a tab between them, under the headers `Frequency (GHz)` and `THz Photocurrent (nA)`. The scripts in [thz-transmission-analysis](https://github.com/Shadi-Mirmohammadi/thz-transmission-analysis) read this format.

## On the instrument

1. Open TOPAS_cwTerahertzControl. It starts and configures the server.
2. Set the Tx bias, lock-in integration time and amplifier gain in the GUI. The script cannot set these. `INT_TIME` (0.3 s) and `GAIN` (10⁶ V/A) at the top of the script must match them.
3. Do not press Scan in the GUI while the script runs.
4. Run `python thz_scan.py test` first. It prints the firmware version, the frequency and one lock-in value, and the unit beeps.

The script never controls the pump laser.

## How a point is read

1. Set `frequency-act` and wait 50 ms, or longer when the lasers have to move far, as at the start of a scan.
2. Send `lock-in-reset` and wait one integration time.
3. Read `lock-in-value` until the server marks it as valid, for about 2 s at most.
4. Divide the voltage by the amplifier gain and save the current in nA.

Every reply ends with the prompt `> ` on a new line. The script collects incoming data until the prompt is there, because one reply can arrive in several TCP packets.

A setting that the server refuses stops the scan. The whole range is checked before a scan starts (50 to 1100 GHz), and no point lies above the stop frequency. An older file is never overwritten. Each point is written to disk as soon as it is read, so a scan that stops early keeps its points.

## Tests

The tests run the script against the simulated server: with and without a banner, with echo on and off, with replies split into single bytes, with values that are not valid yet and with error replies. They also check the exact commands and waits for one point, the frequency limits, the number of points, the file format and the conversion from volts to nA.
