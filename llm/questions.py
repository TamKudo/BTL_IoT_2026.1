"""Single-fact follow-up questions shared by the reviewer and Telegram Bot."""
from collections.abc import Mapping

GENERIC_QUESTION = 'Lúc đó trong phòng đang có hoạt động gì?'
FOLLOW_UP_QUESTIONS = {
    'incense': 'Lúc đó trong nhà có thắp hương không?',
    'frying': 'Lúc đó có ai đang chiên xào không?',
    'boiling': 'Lúc đó có ai đang nấu canh hoặc luộc đồ ăn không?',
    'mosquito_incense': 'Lúc đó có đốt hương muỗi không?',
    'cleaning': 'Lúc đó có ai đang lau dọn bằng nước tẩy rửa không?',
    'occupied_room': 'Lúc đó có bao nhiêu người trong phòng?',
    'outdoor_inflow': 'Lúc đó cửa sổ có mở không?',
}
CONTEXT_QUESTIONS = {
    'occupancy': FOLLOW_UP_QUESTIONS['occupied_room'],
    'window_open': FOLLOW_UP_QUESTIONS['outdoor_inflow'],
    'door_open': 'Lúc đó cửa ra vào có mở không?',
    'fan_on': 'Lúc đó có bật quạt không?',
    'hood_on': 'Lúc đó có bật máy hút mùi không?',
}
# Values describe exactly what an answer establishes: (kind, source, context keys).
QUESTION_SPECS = {
    question: ('yes_no', label, ())
    for label, question in FOLLOW_UP_QUESTIONS.items()
    if label not in {'occupied_room', 'outdoor_inflow'}
}
QUESTION_SPECS.update({
    question: ('occupancy' if key == 'occupancy' else 'yes_no', None, (key,))
    for key, question in CONTEXT_QUESTIONS.items()
})
QUESTION_SPECS[GENERIC_QUESTION] = ('source', None, ())
ALLOWED_QUESTIONS = tuple(QUESTION_SPECS)


def question_spec(question):
    """Unknown/compound legacy wording cannot establish a source or context."""
    question = ' '.join(question.split())
    if question == 'Lúc đó cửa sổ hoặc cửa ra vào có mở không?':
        # Legacy OR question: only No establishes both openings are closed.
        return 'yes_no', None, ('window_open', 'door_open')
    return QUESTION_SPECS.get(question, ('source', None, ()))


def normalize_followup(result, payload):
    """Keep the LLM verdict; constrain its question to supported answer semantics."""
    result = dict(result)
    if result['decision_status'] == 'accepted':
        result['follow_up_question'] = None
        return result
    ratio = payload.get('features', {}).get('values', {}).get('valid_sample_ratio')
    if ratio is not None and ratio < 0.8:
        result['follow_up_question'] = None
        return result
    question = result.get('follow_up_question')
    if question in QUESTION_SPECS:
        return result
    candidates = payload.get('top_candidates') or []
    top = candidates[0].get('source_label') if candidates else None
    context = payload.get('context') or {}
    if not isinstance(context, Mapping):
        context = {}
    question = FOLLOW_UP_QUESTIONS.get(top, GENERIC_QUESTION)
    if top == 'outdoor_inflow' and context.get('window_open') is not None:
        question = CONTEXT_QUESTIONS['door_open'] if context.get('door_open') is None else GENERIC_QUESTION
    elif top == 'occupied_room' and context.get('occupancy') is not None:
        question = GENERIC_QUESTION
    result['follow_up_question'] = question
    return result
