from __future__ import annotations

import asyncio
import signal
import sys
from pathlib import Path
from typing import Any

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.config import get_settings
from app.main import _handle_telegram_update


settings = get_settings()


async def _telegram_request(method: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN is not configured")
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/{method}"
    async with httpx.AsyncClient(timeout=70) as client:
        response = await client.post(url, json=payload or {})
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {"ok": False, "raw": data}


async def run_polling() -> None:
    await _telegram_request("deleteWebhook", {"drop_pending_updates": False})
    me = await _telegram_request("getMe")
    username = (me.get("result") or {}).get("username") or settings.telegram_bot_username
    print(f"Telegram bot @{username} is running. Press Ctrl+C to stop.")

    offset = 0
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass

    while not stop_event.is_set():
        try:
            updates = await _telegram_request(
                "getUpdates",
                {
                    "offset": offset,
                    "timeout": 50,
                    "allowed_updates": ["message", "callback_query"],
                },
            )
            for update in updates.get("result", []):
                offset = max(offset, int(update["update_id"]) + 1)
                await _handle_telegram_update(update)
        except KeyboardInterrupt:
            stop_event.set()
        except Exception as exc:
            print(f"Polling error: {exc}")
            await asyncio.sleep(3)


if __name__ == "__main__":
    asyncio.run(run_polling())
