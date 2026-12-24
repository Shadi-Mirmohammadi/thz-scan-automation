"""Plot a scan file: the whole scan, and 3 GHz from its middle with the single points.

  python plot_scan.py example/simulated_scan.txt "Simulated scan (synthetic photocurrent)"

The figure is saved next to the scan as .png. Without a title the file name is used.
"""
import os
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

if len(sys.argv) < 2:
    sys.exit(__doc__)
path = sys.argv[1]
title = sys.argv[2] if len(sys.argv) > 2 else os.path.basename(path)
try:
    with open(path) as fh:
        rows = [line for line in fh.readlines()[1:] if line.strip()]
except OSError as error:
    sys.exit(str(error))
if len(rows) < 2:                                            # a scan can stop before its second point
    sys.exit(f"{path} has {len(rows)} points, a plot needs at least 2")
f, current = np.loadtxt(rows, unpack=True)                   # GHz, nA
middle = (f[0] + f[-1]) / 2
zoom = (middle - 1.5, middle + 1.5)

plt.rcParams.update({"font.size": 11, "axes.edgecolor": "#c2c2c2", "axes.grid": True, "grid.color": "#e7e7e7"})
fig, (whole, part) = plt.subplots(1, 2, figsize=(9, 3.6), sharey=True, width_ratios=[2, 1], layout="constrained")
whole.axvspan(*zoom, color="#efefef", lw=0)
whole.plot(f, current, color="#257de0", lw=1)
whole.set(ylabel="THz photocurrent (nA)", xlim=(f[0], f[-1]))
part.plot(f, current, "o-", color="#257de0", lw=1, ms=4)
part.set_xlim(zoom)
fig.supxlabel("Frequency (GHz)", fontsize=11)
fig.suptitle(title, fontsize=11)
fig.savefig(os.path.splitext(path)[0] + ".png", dpi=180)
