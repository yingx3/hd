import json
import unittest
from pathlib import Path

import numpy as np
import torch

from transformer1d import Transformer1D, load_csv_to_model_input, load_model_weights


DEVICES_FILE = Path("E:/Projects/ZHLXT/demo/src/node/dzd-devices.json")
WAVE_DIR = Path(__file__).resolve().parents[1] / "data"


class DemoWavePredictionTest(unittest.TestCase):
    def test_all_demo_devices_are_classified_as_no_debris_flow(self):
        config = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
        devices = config["devices"]
        self.assertEqual(len(devices), 5)

        model = Transformer1D()
        load_model_weights(model)
        model.eval()

        with torch.no_grad():
            for device in devices:
                wave_file = device.get("waveFile", "")
                wave_path = WAVE_DIR / wave_file
                self.assertTrue(wave_path.exists(), f"missing wave file: {wave_file}")

                tensor = load_csv_to_model_input(wave_path)
                probability = torch.sigmoid(model(tensor)).item()
                self.assertLess(
                    probability,
                    0.5,
                    f"{device.get('name')} unexpectedly detected debris flow: {probability}",
                )



class DemoWaveSimilarityTest(unittest.TestCase):
    @staticmethod
    def load_wave(path):
        return np.loadtxt(path, delimiter=",", skiprows=1, usecols=1)

    def test_new_waves_resemble_original_but_differ_from_each_other(self):
        config = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
        original = self.load_wave(WAVE_DIR / "wave_Z.csv")
        original_std = float(np.std(original))
        original_p99 = float(np.percentile(np.abs(original), 99))

        variants = []
        for device in config["devices"]:
            if device["deviceId"] == 5200369:
                continue
            values = self.load_wave(WAVE_DIR / device["waveFile"])
            variants.append(values)
            self.assertGreaterEqual(float(np.std(values)) / original_std, 0.65)
            self.assertLessEqual(float(np.std(values)) / original_std, 1.35)
            self.assertGreaterEqual(
                float(np.percentile(np.abs(values), 99)) / original_p99,
                0.50,
            )
            self.assertLessEqual(
                float(np.percentile(np.abs(values), 99)) / original_p99,
                1.50,
            )

        for index in range(len(variants)):
            for other_index in range(index + 1, len(variants)):
                first = variants[index]
                second = variants[other_index]
                correlation = float(np.corrcoef(first, second)[0, 1])
                rms_difference = float(np.sqrt(np.mean((first - second) ** 2)))
                self.assertLess(correlation, 0.9)
                self.assertGreater(rms_difference, original_std * 0.20)

if __name__ == "__main__":
    unittest.main()