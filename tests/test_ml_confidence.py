import unittest
from types import SimpleNamespace

import numpy as np

from ml.confidence import accepted, rank_candidates
from ml.train import FEATURE_NAMES


class RFConfidenceTest(unittest.TestCase):
    def test_accepts_strong_agreement_and_rejects_ambiguous_scores(self):
        for scores, expected in [([0.8, 0.2], True), ([0.7, 0.3], True),
                                 ([0.69, 0.31], False), ([0.51, 0.49], False), ([1.0], False)]:
            candidates = [{'source_label': str(i), 'confidence': p} for i, p in enumerate(scores)]
            self.assertEqual(accepted(candidates), expected)

    def test_scores_are_estimator_outputs_and_empty_features_abstain(self):
        snapshot = {'as_of': '2026-12-15T00:00:00.000Z', 'values': dict.fromkeys(FEATURE_NAMES)}
        pipeline = SimpleNamespace(classes_=np.array(['incense', 'frying']),
                                   predict_proba=lambda matrix: np.array([[0.15, 0.85]]))
        model = {'pipeline': pipeline, 'active_features': list(FEATURE_NAMES)}
        self.assertEqual(rank_candidates(model, snapshot), [])
        snapshot['values']['pm25_peak'] = 80.0
        ranked = rank_candidates(model, snapshot)
        self.assertEqual(ranked[0], {'source_label': 'frying', 'confidence': 0.85})
        self.assertTrue(accepted(ranked))
        self.assertEqual(rank_candidates({'pipeline': None}, snapshot), [])


if __name__ == '__main__':
    unittest.main()
