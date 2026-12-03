"""Comprehensive unit tests for Week 1 Slice 2: schemas, errors, auth, pagination."""
from __future__ import annotations

import copy
import json
import unittest
from datetime import date, datetime
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker
from pydantic import ValidationError

from backend.app.core.auth import (
    INTERNAL_ROLES,
    authenticate_header,
    require_home_access,
    require_roles,
    resolve_allowed_homes,
)
from backend.app.core.config import load_settings
from backend.app.core.errors import STATUS_BY_CODE, AppError
from backend.app.core.pagination import (
    decode_cursor,
    encode_cursor,
    validate_limit,
    validate_time_range,
)
from backend.app.core.responses import created, error_response, ok, page
from backend.app.schemas import (
    ErrorEnvelope,
    EventCreateIn,
    EventIdOut,
    EventOut,
    EventPatchedOut,
    EventPatchIn,
    EventSummaryOut,
    LabelCreateIn,
    LabelOut,
    LabelPatchIn,
    LlmReviewRequest,
    LlmReviewResponse,
    MqttStatusPayload,
    NodeOut,
    NodeStatusOut,
    PageOut,
    PredictionCreateIn,
    PredictionIdOut,
    ReadingOut,
    TelemetryPayload,
    WeeklyReportOut,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((REPO_ROOT / 'contracts' / 'v1.schema.json').read_text(encoding='utf-8'))
FORMATS = FormatChecker()
FORMATS.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
FORMATS.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)


def _load_fixture(name: str) -> dict[str, Any]:
    return json.loads((REPO_ROOT / 'contracts' / 'fixtures' / name).read_text(encoding='utf-8'))


def _assert_jsonschema(instance: dict[str, Any], def_name: str) -> None:
    validator = Draft202012Validator({**SCHEMA, '$ref': f'#/$defs/{def_name}'}, format_checker=FORMATS)
    errors = list(validator.iter_errors(instance))
    if errors:
        raise AssertionError(f'Schema {def_name} errors: ' + '; '.join(e.message for e in errors))


class TestSchemasAgainstContractFixtures(unittest.TestCase):
    def test_telemetry_fixtures_roundtrip(self) -> None:
        fx = _load_fixture('telemetry.json')
        for key in ('valid', 'duplicate', 'sensor_unavailable', 'unsynced', 'reboot'):
            with self.subTest(fixture=key):
                model = TelemetryPayload.model_validate(fx[key])
                dumped = model.model_dump()
                _assert_jsonschema(dumped, 'telemetry')
                self.assertEqual(dumped, fx[key])
        for key in ('status_online', 'status_lwt'):
            with self.subTest(fixture=key):
                model = MqttStatusPayload.model_validate(fx[key])
                dumped = model.model_dump()
                _assert_jsonschema(dumped, 'mqttStatus')
                self.assertEqual(dumped, fx[key])

    def test_rest_api_fixtures_roundtrip(self) -> None:
        fx = _load_fixture('rest_api.json')
        checks: list[tuple[str, Any, str | None]] = [
            ('nodes', PageOut[NodeOut], None),
            ('node_status', NodeStatusOut, 'nodeStatus'),
            ('readings', PageOut[ReadingOut], None),
            ('latest', ReadingOut, 'reading'),
            ('label_create_request', LabelCreateIn, 'labelCreate'),
            ('label_create_response', LabelOut, 'label'),
            ('label_patch_request', LabelPatchIn, 'labelPatch'),
            ('label_patch_response', LabelOut, 'label'),
            ('labels', PageOut[LabelOut], None),
            ('events', PageOut[EventSummaryOut], None),
            ('weekly_report', WeeklyReportOut, 'weeklyReport'),
            ('no_reading_error', ErrorEnvelope, 'error'),
            ('label_conflict_error', ErrorEnvelope, 'error'),
        ]
        rebuilt: dict[str, Any] = {}
        for key, model_cls, def_name in checks:
            with self.subTest(fixture=key):
                dumped = model_cls.model_validate(fx[key]).model_dump(exclude_unset=(key == 'label_patch_request'))
                if def_name is not None:
                    _assert_jsonschema(dumped, def_name)
                rebuilt[key] = dumped
        _assert_jsonschema(rebuilt, 'restFixtures')

    def test_event_flow_fixtures_roundtrip(self) -> None:
        fx = _load_fixture('event_flow.json')
        checks: list[tuple[str, Any, str]] = [
            ('event_create_request', EventCreateIn, 'eventCreate'),
            ('event_create_response', EventIdOut, 'eventId'),
            ('prediction_create_request', PredictionCreateIn, 'predictionCreate'),
            ('prediction_create_response', PredictionIdOut, 'predictionId'),
            ('llm_review_request', LlmReviewRequest, 'llmReviewRequest'),
            ('llm_review_response', LlmReviewResponse, 'llmReviewResponse'),
            ('llm_prediction_request', PredictionCreateIn, 'predictionCreate'),
            ('llm_prediction_response', PredictionIdOut, 'predictionId'),
            ('event_patch_request', EventPatchIn, 'eventPatch'),
            ('event_patch_response', EventPatchedOut, 'eventPatched'),
            ('final_prediction_request', PredictionCreateIn, 'predictionCreate'),
            ('final_prediction_response', PredictionIdOut, 'predictionId'),
            ('event_detail_response', EventOut, 'event'),
        ]
        rebuilt: dict[str, Any] = {}
        for key, model_cls, def_name in checks:
            with self.subTest(fixture=key):
                dumped = model_cls.model_validate(fx[key]).model_dump()
                _assert_jsonschema(dumped, def_name)
                self.assertEqual(dumped, fx[key])
                rebuilt[key] = dumped
        _assert_jsonschema(rebuilt, 'eventFixtures')

    def test_strict_validation_rejects_bad_payloads(self) -> None:
        valid_tel = _load_fixture('telemetry.json')['valid']
        bad_telemetry_mutations: list[tuple[str, dict[str, Any]]] = [
            ('bool_as_num', {'pm25': True}),
            ('bool_as_int', {'seq': False}),
            ('int64_overflow', {'seq': 2**63}),
            ('str_as_num', {'co2': '650'}),
            ('nan_value', {'pm25': float('nan')}),
            ('inf_value', {'pm25': float('inf')}),
            ('extra_field', {'rssi': -65}),
            ('bad_id_chars', {'node_id': 'N 01/bad'}),
            ('non_utc_ts', {'timestamp': '2026-11-26T08:00:00+07:00'}),
            ('scd_after_ts', {'scd40_sample_at': '2026-11-26T01:00:05.000Z'}),
            ('sds_error_with_val', {'sensor_flags': {'sds011': 'error', 'sgp40': 'ok', 'scd40': 'ok'}}),
            ('sgp_warm_with_val', {'sensor_flags': {'sds011': 'ok', 'sgp40': 'warming_up', 'scd40': 'ok'}}),
            ('scd_stale_with_val', {'sensor_flags': {'sds011': 'ok', 'sgp40': 'ok', 'scd40': 'stale'}}),
            ('legacy_pms_flag', {'sensor_flags': {'pms5003': 'ok', 'sgp40': 'ok', 'scd40': 'ok'}}),
<<<<<<< HEAD
=======
            ('legacy_sgp41_flag', {'sensor_flags': {'sds011': 'ok', 'sgp41': 'ok', 'scd40': 'ok'}}),
>>>>>>> origin/thuynd/sgp40-contract
            ('legacy_pm1_field', {'pm1': 8}),
            ('legacy_nox_raw_field', {'nox_raw': 14000}),
            ('unsynced_with_ts', {'time_synced': False}),
        ]
        for label, patch in bad_telemetry_mutations:
            with self.subTest(case=label):
                data = copy.deepcopy(valid_tel)
                data.update(patch)
                with self.assertRaises(ValidationError):
                    TelemetryPayload.model_validate(data)

        legacy_telemetry = (
            {**valid_tel, 'nox_raw': None},
            {**valid_tel, 'sensor_flags': {'sds011': 'ok', 'sgp41': 'ok', 'scd40': 'ok'}},
        )
        for data in legacy_telemetry:
            with self.assertRaises(ValidationError):
                TelemetryPayload.model_validate(data)
            with self.assertRaises(AssertionError):
                _assert_jsonschema(data, 'telemetry')

        with self.assertRaises(ValidationError):
            LabelPatchIn.model_validate({'revision': 1})
        with self.assertRaises(ValidationError):
            LabelPatchIn.model_validate({'revision': 1, 'state': None})

        pred_fx = _load_fixture('event_flow.json')
        legacy_pred = copy.deepcopy(pred_fx['prediction_create_request'])
        legacy_pred['features']['values']['nox_raw_delta'] = None
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(legacy_pred)
        with self.assertRaises(AssertionError):
            _assert_jsonschema(legacy_pred, 'predictionCreate')

        bad_ml = copy.deepcopy(pred_fx['prediction_create_request'])
        bad_ml['review_of_prediction_id'] = 'P000'
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_ml)

        bad_ml_exp = copy.deepcopy(pred_fx['prediction_create_request'])
        bad_ml_exp['explanation'] = None
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_ml_exp)

        bad_ml_asof = copy.deepcopy(pred_fx['prediction_create_request'])
        bad_ml_asof['features']['as_of'] = '2026-11-26T01:05:00Z'
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_ml_asof)

        bad_ml_nox = copy.deepcopy(pred_fx['prediction_create_request'])
        bad_ml_nox['features']['values']['nox_raw_delta'] = None
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_ml_nox)

        bad_review_asof = copy.deepcopy(pred_fx['llm_review_request'])
        bad_review_asof['features']['as_of'] = '2026-11-26T01:05:00Z'
        with self.assertRaises(ValidationError):
            LlmReviewRequest.model_validate(bad_review_asof)

        bad_llm = copy.deepcopy(pred_fx['llm_prediction_request'])
        bad_llm['confidence'] = 0.8
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_llm)

        bad_llm_missing_q = copy.deepcopy(pred_fx['llm_prediction_request'])
        del bad_llm_missing_q['follow_up_question']
        with self.assertRaises(ValidationError):
            PredictionCreateIn.model_validate(bad_llm_missing_q)

        bad_event = copy.deepcopy(pred_fx['event_create_request'])
        bad_event['detected_at'] = '2026-11-26T00:59:59Z'
        with self.assertRaises(ValidationError):
            EventCreateIn.model_validate(bad_event)

        bad_report = copy.deepcopy(_load_fixture('rest_api.json')['weekly_report'])
        bad_report['week_end'] = bad_report['week_start']
        with self.assertRaises(ValidationError):
            WeeklyReportOut.model_validate(bad_report)


class TestErrorsAuthAndPagination(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = load_settings(env={
            'API_TOKENS_JSON': json.dumps({
                'user-h01': {'id': 'u1', 'role': 'user', 'homes': ['H01']},
                'svc-all': {'id': 's1', 'role': 'service', 'homes': ['*']},
            })
        })

    def test_all_9_error_codes_match_contract_schema(self) -> None:
        self.assertEqual(len(STATUS_BY_CODE), 9)
        for code, status in STATUS_BY_CODE.items():
            err = AppError(code, f'Msg for {code}')
            self.assertEqual(err.status_code, status)
            payload = err.to_payload()
            _assert_jsonschema(payload, 'error')
            ErrorEnvelope.model_validate(payload)

    def test_auth_and_home_scoping(self) -> None:
        for bad_hdr in (None, '', 'Basic abc', 'Bearer ', 'Bearer wrong'):
            with self.assertRaises(AppError) as ctx:
                authenticate_header(bad_hdr, self.settings)
            self.assertEqual(ctx.exception.status_code, 401)
            self.assertEqual(ctx.exception.code, 'UNAUTHENTICATED')

        u1 = authenticate_header('Bearer user-h01', self.settings)
        require_home_access(u1, 'H01')
        self.assertEqual(resolve_allowed_homes(u1, None), ['H01'])
        self.assertEqual(resolve_allowed_homes(u1, 'H01'), ['H01'])
        with self.assertRaises(AppError) as ctx:
            require_home_access(u1, 'H02')
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(AppError) as ctx:
            require_roles(u1, INTERNAL_ROLES)
        self.assertEqual(ctx.exception.status_code, 403)

        svc = authenticate_header('Bearer svc-all', self.settings)
        require_roles(svc, INTERNAL_ROLES)
        self.assertIsNone(resolve_allowed_homes(svc, None))
        self.assertEqual(resolve_allowed_homes(svc, 'H02'), ['H02'])

    def test_pagination_limit_cursor_and_time_range(self) -> None:
        self.assertEqual(validate_limit(None), 100)
        self.assertEqual(validate_limit(1), 1)
        self.assertEqual(validate_limit(500), 500)
        for bad_limit in (0, -5, 501, True):
            with self.assertRaises(AppError) as ctx:
                validate_limit(bad_limit)  # type: ignore[arg-type]
            self.assertEqual(ctx.exception.status_code, 400)

        f_norm, t_norm = validate_time_range('2026-11-26T01:00:00Z', '2026-11-26T02:00:00Z')
        self.assertEqual(f_norm, '2026-11-26T01:00:00.000Z')
        self.assertEqual(t_norm, '2026-11-26T02:00:00.000Z')
        self.assertEqual(validate_time_range(None, None), (None, None))
        for bad_pair in (
            ('2026-11-26T02:00:00Z', '2026-11-26T02:00:00Z'),
            ('2026-11-26T03:00:00Z', '2026-11-26T02:00:00Z'),
            ('2026-11-26T08:00:00+07:00', None),
        ):
            with self.assertRaises(AppError) as ctx:
                validate_time_range(*bad_pair)
            self.assertEqual(ctx.exception.status_code, 400)

        filters = {'home_id': 'H01', 'room_id': 'R01'}
        cur = encode_cursor(['2026-11-26T01:00:00.000Z', 'N01', 'B001', 120], filters)
        self.assertEqual(decode_cursor(cur, 4, filters), ['2026-11-26T01:00:00.000Z', 'N01', 'B001', 120])
        with self.assertRaises(AppError):
            decode_cursor(cur, 4, {'home_id': 'H02', 'room_id': 'R01'})
        with self.assertRaises(AppError):
            decode_cursor(cur, 2, filters)
        with self.assertRaises(AppError):
            decode_cursor('not-valid-base64!!!', 4, filters)
        with self.assertRaises(AppError):
            decode_cursor('', 4, filters)
        with self.assertRaises(AppError):
            decode_cursor('a' * 1025, 4, filters)

    def test_response_helpers_match_contract(self) -> None:
        fx = _load_fixture('rest_api.json')
        node = NodeOut.model_validate(fx['nodes']['items'][0])
        res_ok = ok(node)
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(json.loads(res_ok.body), fx['nodes']['items'][0])

        lbl = LabelOut.model_validate(fx['label_create_response'])
        res_created = created(lbl)
        res_replay = created(lbl, replayed=True)
        self.assertEqual(res_created.status_code, 201)
        self.assertEqual(res_replay.status_code, 200)
        _assert_jsonschema(json.loads(res_created.body), 'label')

        res_page = page([node], 'abc123')
        self.assertEqual(res_page.status_code, 200)
        self.assertEqual(json.loads(res_page.body), {'items': [fx['nodes']['items'][0]], 'next_cursor': 'abc123'})

        res_err = error_response(AppError('NO_READING', 'No reading for this node'))
        self.assertEqual(res_err.status_code, 404)
        err_body = json.loads(res_err.body)
        _assert_jsonschema(err_body, 'error')
        self.assertEqual(err_body, fx['no_reading_error'])


if __name__ == '__main__':
    unittest.main()
