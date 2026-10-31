# THz Scan Automation

`thz_scan.py` runs automatic frequency scans on a TOPTICA cw-THz system (Sys DC 110 with the TeraControl 110 software). It talks to the TeraControl server over TCP on the same computer and records the lock-in photocurrent at each frequency, so long scans and repeated air / sample / air sequences run without clicking through the GUI.

## Before running

1. Open TOPAS cwTerahertzControl; it starts and configures the server.
2. Set the Tx bias, lock-in integration time and amplifier gain in the GUI as usual. The script cannot set these.
3. Do not press Scan in the GUI while the script runs.

The script never controls the pump laser.

## Usage

Python 3, no extra packages.

```
python thz_scan.py test                                   # check the connection
python thz_scan.py point 450                              # one reading at 450 GHz
python thz_scan.py scan 380 530 0.04 "380-530 GHz-air"    # start, stop, step in GHz, file name
python thz_scan.py sequence 380 530 0.04 air sample air   # several scans in a row
```

Output files use the same two-column format as the GUI (`Frequency (GHz)`, `THz Photocurrent (nA)`), so they work with my [transmission analysis scripts](https://github.com/Shadi-Mirmohammadi/thz-transmission-analysis).
