import unittest

import numpy as np

from suanfa.avainit.terrain_merge import merge_primary_with_fallback, resolve_terrain_bounds


class TerrainMergeTest(unittest.TestCase):
    def test_aligns_vertical_offset_and_fills_outside_primary(self):
        primary = np.array([
            [np.nan, np.nan, np.nan, np.nan, np.nan],
            [np.nan, 100.0, 101.0, np.nan, np.nan],
            [np.nan, 102.0, 103.0, np.nan, np.nan],
            [np.nan, np.nan, np.nan, np.nan, np.nan],
            [np.nan, np.nan, np.nan, np.nan, np.nan],
        ])
        fallback = np.array([
            [200.0, 200.0, 200.0, 200.0, 200.0],
            [200.0, 200.0, 201.0, 200.0, 200.0],
            [200.0, 202.0, 203.0, 200.0, 200.0],
            [200.0, 200.0, 200.0, 200.0, 200.0],
            [200.0, 200.0, 200.0, 200.0, 200.0],
        ])
        merged, stats = merge_primary_with_fallback(primary, fallback, feather_cells=1)
        self.assertTrue(np.all(np.isfinite(merged)))
        self.assertAlmostEqual(float(merged[0, 0]), 100.0, places=5)
        self.assertAlmostEqual(float(merged[2, 1]), 102.0, places=5)
        self.assertGreater(stats['fallbackUsedCells'], 0)
        self.assertAlmostEqual(float(stats['verticalOffsetM']), -100.0, places=5)

    def test_preserves_primary_when_no_fallback_is_available(self):
        primary = np.array([[np.nan, 10.0, 11.0, np.nan]])
        merged, stats = merge_primary_with_fallback(primary, None, feather_cells=1)
        self.assertTrue(np.all(np.isfinite(merged)))
        self.assertAlmostEqual(float(merged[0, 1]), 10.0)
        self.assertEqual(stats['fallbackUsedCells'], 0)

class TerrainBoundsTest(unittest.TestCase):
    def test_fallback_bounds_control_the_expanded_domain(self):
        primary = (0.0, 0.0, 6000.0, 6000.0)
        fallback = (1000.0, 1000.0, 5000.0, 5000.0)
        self.assertEqual(
            resolve_terrain_bounds(primary, fallback),
            fallback,
        )

    def test_primary_bounds_are_used_without_fallback(self):
        primary = (0.0, 0.0, 6000.0, 6000.0)
        self.assertEqual(resolve_terrain_bounds(primary, None), primary)

if __name__ == '__main__':
    unittest.main()