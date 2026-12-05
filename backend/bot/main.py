"""CLI entrypoint running the Telegram Bot Long Polling process.

Usage:
    python -m backend.bot.main
"""
from __future__ import annotations

import signal
import sys
import threading
from typing import Any

from backend.app.core.config import load_settings
from backend.app.core.logging_utils import get_logger, setup_logging
from backend.bot.api_client import BackendApiClient
from backend.bot.handlers import BotRouter
from backend.bot.telegram_client import (
    TelegramApiError,
    TelegramHttpClient,
    TelegramPoller,
)

logger = get_logger('bot.main')

BOT_COMMANDS: list[dict[str, str]] = [
    {'command': 'new', 'description': 'Bắt đầu ghi nhận hoạt động mới'},
    {'command': 'active', 'description': 'Xem & kết thúc các phiên đang mở'},
    {'command': 'history', 'description': 'Xem 5 phiên gần nhất & sửa nhãn'},
    {'command': 'questions', 'description': 'Xem câu hỏi xác nhận đang chờ'},
    {'command': 'status', 'description': 'Xem trạng thái nút ESP32 & số đo mới nhất'},
    {'command': 'help', 'description': 'Hướng dẫn sử dụng Bot'},
]


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_path, settings.log_level)

    if not settings.telegram_bot_token:
        print('Lỗi: Thiếu TELEGRAM_BOT_TOKEN trong file .env (lấy từ @BotFather).', file=sys.stderr)
        sys.exit(1)
    if not settings.backend_bot_token:
        print('Lỗi: Thiếu BACKEND_BOT_TOKEN trong file .env (ví dụ dev-bot).', file=sys.stderr)
        sys.exit(1)

    tg = TelegramHttpClient(settings.telegram_bot_token)
    api = BackendApiClient(settings.backend_api_base_url, settings.backend_bot_token)
    router = BotRouter(settings, api, tg)
    poller = TelegramPoller(tg, router, poll_timeout_s=10, on_tick=router.dispatch_pending_followups)
    stop_event = threading.Event()

    def _on_stop(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGINT, _on_stop)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, _on_stop)

    try:
        me = tg.get_me()
        tg.set_my_commands(BOT_COMMANDS)
        username = me.get('username', 'unknown')
        print(f'Telegram Bot @{username} đang chạy (Long Polling) -> Backend: {settings.backend_api_base_url}')
        if not settings.telegram_chat_homes:
            print('Lưu ý: TELEGRAM_CHAT_HOMES_JSON đang rỗng. Hãy nhắn /start cho Bot để lấy chat_id của bạn.')
        logger.info('Telegram Bot started username=@%s authorized_chats=%d', username, len(settings.telegram_chat_homes))
        poller.run_forever(stop_event)
    except TelegramApiError as exc:
        print(f'Không khởi động được Telegram Bot: {exc}', file=sys.stderr)
        sys.exit(1)
    finally:
        api.close()
        tg.close()
        logger.info('Telegram Bot stopped')


if __name__ == '__main__':
    main()
