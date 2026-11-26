"""Validate shared v1 fixtures. Run with python contracts/check_fixtures.py."""

import json
from datetime import date, datetime
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker


ROOT = Path(__file__).resolve().parent
FIXTURES = {
    'telemetry.json': 'telemetryFixtures',
    'rest_api.json': 'restFixtures',
    'event_flow.json': 'eventFixtures',
}


def load_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    schema = load_json(ROOT / 'v1.schema.json')
    Draft202012Validator.check_schema(schema)
    formats = FormatChecker()
    formats.checks('date-time', raises=(TypeError, ValueError))(datetime.fromisoformat)
    formats.checks('date', raises=(TypeError, ValueError))(date.fromisoformat)

    for name, definition in FIXTURES.items():
        validator = Draft202012Validator(
            {**schema, '$ref': f'#/$defs/{definition}'}, format_checker=formats
        )
        errors = list(validator.iter_errors(load_json(ROOT / 'fixtures' / name)))
        if errors:
            messages = [f'{name}{error.json_path[1:]}: {error.message}' for error in errors]
            raise SystemExit('\n'.join(messages))
        print(f'OK  {name}')


if __name__ == '__main__':
    main()
