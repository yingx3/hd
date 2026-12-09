import unittest
from pathlib import Path

import torch

from transformer1d import load_csv_to_model_input


class CsvModelInputTest(unittest.TestCase):
    def test_loads_tcpclient_csv_into_model_shape(self):
        csv_path = Path(__file__).resolve().parents[1] / "data" / "wave_Z.csv"

        tensor = load_csv_to_model_input(csv_path)

        self.assertEqual(tuple(tensor.shape), (1, 1, 30000))
        self.assertEqual(tensor.dtype, torch.float32)
        self.assertGreaterEqual(float(tensor.min()), 0.0)
        self.assertLessEqual(float(tensor.max()), 1.0)
        self.assertGreater(float(tensor.max() - tensor.min()), 0.0)


if __name__ == "__main__":
    unittest.main()