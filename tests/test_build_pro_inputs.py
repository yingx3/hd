import unittest

from suanfa.avainit.build_pro_inputs import compute_directional_padding


class DirectionalPaddingTest(unittest.TestCase):
    def test_southward_flow_expands_south_more_than_north(self):
        pad = compute_directional_padding(1000.0, flow_azimuth=180.0)
        self.assertGreater(pad["south"], pad["north"])
        self.assertGreaterEqual(pad["south"], 3000.0)
        self.assertAlmostEqual(pad["east"], pad["west"])

    def test_westward_flow_expands_west_more_than_east(self):
        pad = compute_directional_padding(1000.0, flow_azimuth=270.0)
        self.assertGreater(pad["west"], pad["east"])
        self.assertGreaterEqual(pad["west"], 3000.0)

    def test_downstream_override_is_respected(self):
        pad = compute_directional_padding(
            1000.0,
            flow_azimuth=180.0,
            downstream_extension_m=5000.0,
        )
        self.assertAlmostEqual(pad["south"], 5000.0)

    def test_all_sides_keep_minimum_safety_margin(self):
        pad = compute_directional_padding(1000.0, flow_azimuth=325.0)
        self.assertGreaterEqual(min(pad["east"], pad["west"], pad["north"], pad["south"]), 5000.0)

    def test_missing_azimuth_uses_symmetric_fallback(self):
        pad = compute_directional_padding(1000.0, flow_azimuth=None)
        self.assertAlmostEqual(pad["east"], pad["west"])
        self.assertEqual(pad["north"], pad["south"])


if __name__ == "__main__":
    unittest.main()
