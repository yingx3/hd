"""Generate four site-specific DZD demo waveforms derived from wave_Z.csv."""

import csv
from pathlib import Path

import numpy as np


SAMPLE_RATE = 250
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "data"
SOURCE_WAVE = OUTPUT_DIR / "wave_Z.csv"

WAVE_SPECS = [
    {
        "file": "wave_Z_20261209_080100.csv",
        "shift_seconds": 2.6,
        "gain": 0.94,
        "phase": 0.2,
        "modulation": (0.045, 0.18),
        "noise": 1.4,
        "suppress": (38.0, 50.0, 0.42),
        "boost": (72.0, 85.0, 1.25),
    },
    {
        "file": "wave_Z_20261209_080200.csv",
        "shift_seconds": 5.4,
        "gain": 1.06,
        "phase": 1.1,
        "modulation": (0.061, 0.12),
        "noise": 2.0,
        "suppress": (12.0, 24.0, 0.55),
        "boost": (55.0, 69.0, 1.22),
    },
    {
        "file": "wave_Z_20261209_080300.csv",
        "shift_seconds": 8.1,
        "gain": 0.88,
        "phase": 2.3,
        "modulation": (0.037, 0.22),
        "noise": 1.8,
        "suppress": (78.0, 91.0, 0.45),
        "boost": (24.0, 37.0, 1.30),
    },
    {
        "file": "wave_Z_20261209_080400.csv",
        "shift_seconds": 12.2,
        "gain": 1.10,
        "phase": 3.4,
        "modulation": (0.052, 0.15),
        "noise": 2.3,
        "suppress": (98.0, 110.0, 0.50),
        "boost": (8.0, 20.0, 1.24),
    },
]


def smooth_window(time, start, end, edge_seconds=0.8):
    left = 1.0 / (1.0 + np.exp(-(time - start) / edge_seconds))
    right = 1.0 / (1.0 + np.exp((time - end) / edge_seconds))
    return left * right


def load_source_wave():
    values = np.loadtxt(SOURCE_WAVE, delimiter=",", skiprows=1, usecols=1)
    return values.astype(np.float64)


def build_variant(source, spec):
    rng = np.random.default_rng(int(spec["phase"] * 100000))
    time = np.arange(len(source), dtype=np.float64) / SAMPLE_RATE
    signal = np.roll(source, int(round(spec["shift_seconds"] * SAMPLE_RATE)))

    modulation_frequency, modulation_depth = spec["modulation"]
    envelope = spec["gain"] * (
        1.0
        + modulation_depth
        * np.sin(2 * np.pi * modulation_frequency * time + spec["phase"])
    )

    suppress_start, suppress_end, suppress_factor = spec["suppress"]
    envelope *= 1.0 - (1.0 - suppress_factor) * smooth_window(
        time, suppress_start, suppress_end
    )

    boost_start, boost_end, boost_factor = spec["boost"]
    envelope *= 1.0 + (boost_factor - 1.0) * smooth_window(
        time, boost_start, boost_end
    )

    signal = signal * envelope
    signal += rng.normal(0.0, spec["noise"], len(signal))
    signal += 0.8 * np.sin(2 * np.pi * 0.17 * time + spec["phase"] * 1.7)
    return signal.astype(np.float32)


def write_wave_csv(path, values):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["Index", "Voltage_mV"])
        for index, value in enumerate(values):
            writer.writerow([index, f"{float(value):.6f}"])


def main():
    source = load_source_wave()
    for spec in WAVE_SPECS:
        output_path = OUTPUT_DIR / spec["file"]
        write_wave_csv(output_path, build_variant(source, spec))
        print(output_path)


if __name__ == "__main__":
    main()