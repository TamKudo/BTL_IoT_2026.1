"""RF agreement scores and fixed abstention policy, without test-set tuning."""
import numpy as np

from ml.train import feature_matrix

DECISION_POLICY = {'version': 'rf-agreement-v1', 'min_score': 0.70, 'min_margin': 0.15,
                   'score_kind': 'uncalibrated_predict_proba'}


def rank_candidates(model, snapshot):
    pipeline = model.get('pipeline')
    if pipeline is None:
        return []
    matrix = feature_matrix([snapshot], model['active_features'])
    if np.isnan(matrix).all():
        return []
    scores = pipeline.predict_proba(matrix)[0]
    if len(scores) < 2 or not np.isfinite(scores).all():
        return []
    return sorted([{'source_label': str(label), 'confidence': float(score)}
                   for label, score in zip(pipeline.classes_, scores, strict=True)],
                  key=lambda row: (-row['confidence'], row['source_label']))


def accepted(candidates):
    return (len(candidates) >= 2 and candidates[0]['confidence'] >= DECISION_POLICY['min_score']
            and candidates[0]['confidence'] - candidates[1]['confidence'] >= DECISION_POLICY['min_margin'])
