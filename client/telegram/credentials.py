"""Read Telegram application credentials from local configuration."""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from app_paths import global_dir


def _validate(api_id, api_hash) -> tuple[int, str] | None:
    if isinstance(api_id, str):
        api_id = api_id.strip()
        if not re.fullmatch(r"[0-9]{1,10}", api_id):
            return None
        api_id = int(api_id)
    if type(api_id) is not int or not isinstance(api_hash, str):
        return None
    if 0 < api_id < 2**31 and re.fullmatch(r"[a-fA-F0-9]{32}", api_hash):
        return api_id, api_hash
    return None


def application_credentials() -> tuple[int, str] | None:
    try:
        credentials = _validate(os.environ.get("WINZAPP_TELEGRAM_API_ID", "0"),
                                os.environ.get("WINZAPP_TELEGRAM_API_HASH", ""))
        if credentials:
            return credentials
    except (ValueError, TypeError):
        pass
    configured = os.environ.get("WINZAPP_TELEGRAM_APP_CONFIG")
    paths = [Path(configured)] if configured else []
    paths.append(Path(global_dir("telegram", "application.json")))
    if hasattr(sys, "_MEIPASS"):
        # Older installations may still have the configuration from their installer.
        paths.append(Path(sys._MEIPASS) / "telegram" / "application.json")
    for path in paths:
        try:
            values = json.loads(path.read_text(encoding="utf-8-sig"))
            if credentials := _validate(values["api_id"], values["api_hash"]):
                return credentials
        except (OSError, ValueError, TypeError, KeyError):
            continue
    return None
