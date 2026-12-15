"""Regression tests for the observed demo questions, without provider calls."""
import unittest

from llm.prompt import build_system_prompt
from llm.questions import (
    ALLOWED_QUESTIONS,
    CONTEXT_QUESTIONS,
    GENERIC_QUESTION,
    normalize_followup,
    question_spec,
)


class FollowupQuestionsTest(unittest.TestCase):
    def result(self, question):
        return {'source_label': 'unknown', 'decision_status': 'uncertain', 'explanation': 'Thiếu ngữ cảnh.',
                'model_version': 'test-review', 'follow_up_question': question}

    def payload(self, label, **context):
        return {'features': {'values': {'valid_sample_ratio': 1}},
                'top_candidates': [{'source_label': label, 'confidence': None}], 'context': context}

    def test_compound_and_generic_provider_questions_become_single_fact_questions(self):
        cases = [
            ('occupied_room', 'Người trong phòng có đông không? Có bật quạt hoặc máy hút mùi không?', 'occupancy'),
            ('frying', 'Người dùng có ghi nhận việc mở cửa sổ hoặc quạt bật không?', None),
            ('outdoor_inflow', 'Có thông tin gì về cửa hoặc cửa sổ có mở không?', 'window_open'),
            ('outdoor_inflow', 'Người dùng có thể cung cấp thêm thông tin về ngữ cảnh không?', 'window_open'),
        ]
        for label, question, context_key in cases:
            with self.subTest(label=label, question=question):
                original = self.result(question)
                normalized = normalize_followup(original, self.payload(label))
                kind, source, keys = question_spec(normalized['follow_up_question'])
                self.assertIn(normalized['follow_up_question'], ALLOWED_QUESTIONS)
                self.assertEqual(normalized['source_label'], original['source_label'])
                self.assertEqual(normalized['explanation'], original['explanation'])
                if context_key:
                    self.assertEqual(keys, (context_key,))
                    self.assertIsNone(source)
                else:
                    self.assertEqual((kind, source), ('yes_no', 'frying'))

    def test_supported_question_is_kept_and_accepted_or_missing_data_does_not_ask(self):
        result = self.result(CONTEXT_QUESTIONS['fan_on'])
        self.assertEqual(normalize_followup(result, self.payload('frying')), result)
        self.assertIsNone(normalize_followup({**result, 'decision_status': 'accepted'},
                                            self.payload('frying'))['follow_up_question'])
        payload = self.payload('frying')
        payload['features']['values']['valid_sample_ratio'] = 0.5
        self.assertIsNone(normalize_followup(result, payload)['follow_up_question'])

    def test_fallback_uses_missing_context_without_guessing_from_an_unknown_candidate(self):
        self.assertEqual(normalize_followup(self.result('Còn thông tin gì không?'), self.payload('unknown'))[
            'follow_up_question'], GENERIC_QUESTION)
        result = normalize_followup(self.result(None), self.payload('outdoor_inflow', window_open=False))
        self.assertEqual(result['follow_up_question'], CONTEXT_QUESTIONS['door_open'])
        result = normalize_followup(self.result(None), self.payload('occupied_room', occupancy=8))
        self.assertEqual(result['follow_up_question'], GENERIC_QUESTION)

    def test_prompt_contains_supported_questions_and_single_fact_rule(self):
        prompt = build_system_prompt()
        self.assertIn('Mỗi câu hỏi chỉ hỏi một thông tin', prompt)
        for question in ALLOWED_QUESTIONS:
            self.assertIn(question, prompt)


if __name__ == '__main__':
    unittest.main()
