"""Disposable API for browser tests: fixture data in memory, no user database or .env."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import uvicorn  # noqa: E402

from backend.app.api.main import create_app  # noqa: E402
from backend.app.core.config import Settings, TokenInfo  # noqa: E402
from backend.app.core.db import Database  # noqa: E402
from backend.scripts.seed_fixtures import seed_fixtures  # noqa: E402

if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as log_dir:
        settings = Settings(
            log_path=str(Path(log_dir) / 'backend.log'),
            quarantine_log_path=str(Path(log_dir) / 'quarantine.jsonl'),
            cors_origins=('http://127.0.0.1:5182',),
            api_tokens={'browser-test-only': TokenInfo('browser-test', 'user', frozenset({'H01'}))},
        )
        db = Database(':memory:')
        db.init_schema()
        seed_fixtures(db, settings)
        uvicorn.run(create_app(settings, db), host='127.0.0.1', port=8012, log_level='warning')
