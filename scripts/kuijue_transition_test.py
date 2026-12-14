import unittest

import numpy as np

from kuijue_transition import (
    build_transition_grid,
    merge_transition_metadata,
    transition_alpha,
)


class KuijueTransitionTest(unittest.TestCase):
    def test_transition_alpha_matches_gap(self):
        self.assertAlmostEqual(transition_alpha(10), 0.0)
        self.assertAlmostEqual(transition_alpha(25), 1.0)
        self.assertAlmostEqual(transition_alpha(17.5), 0.5)

    def test_transition_grid_keeps_endpoints_and_limits_depth(self):
        source = np.zeros((12, 12), dtype=np.float32)
        target = np.zeros((12, 12), dtype=np.float32)
        source[2:10, 2:5] = 8.0
        target[9:12, 7:10] = 4.0
        corridor = np.zeros_like(source, dtype=bool)
        corridor[2:12, 2:10] = True
        along = np.full_like(source, 100.0, dtype=np.float32)
        along[2:12, 2:10] = np.linspace(0, 300, corridor.sum(), dtype=np.float32).reshape(10, 8)

        first = build_transition_grid(source, target, corridor, along, 300.0, 0.0)
        last = build_transition_grid(source, target, corridor, along, 300.0, 1.0)

        np.testing.assert_allclose(first, source, atol=1e-6)
        np.testing.assert_allclose(last, target, atol=1e-6)
        middle = build_transition_grid(source, target, corridor, along, 300.0, 0.5)
        self.assertGreaterEqual(float(middle.min()), 0.0)
        self.assertLessEqual(float(middle.max()), 8.0)

    def test_metadata_adds_intermediate_frames_in_time_order(self):
        meta = {
            'frameCount': 30,
            'frameTimes': [1, 3, 5, 7, 10, 25, 90],
            'frameFiles': ['Depth1.txt', 'Depth3.txt', 'Depth5.txt', 'Depth7.txt', 'Depth10.txt', 'Depth25.txt', 'Depth90.txt'],
        }
        files = [f'Depth{t}.txt' for t in range(11, 25)]
        merged = merge_transition_metadata(meta, files)

        self.assertEqual(merged['frameCount'], 21)
        self.assertEqual(len(merged['frameTimes']), 21)
        self.assertEqual(merged['frameFiles'][5:19], files)
        self.assertEqual(merged['transitionReconstruction']['sourceFrame'], 'Depth10.txt')
        self.assertEqual(merged['transitionReconstruction']['targetFrame'], 'Depth25.txt')


if __name__ == '__main__':
    unittest.main()
