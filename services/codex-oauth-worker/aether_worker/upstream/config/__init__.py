# -*- coding: utf-8 -*-
"""Minimal Aether compatibility exports for the vendored protocol modules.

This package intentionally excludes registration, browser-driver, mailbox-pool,
CPA, Sub2, database, and WebUI configuration entry points.
"""

from . import browser, codex, humanize, openai_protocol, proxy
from .browser import (
    ACCEPT_LANGUAGE,
    CHROME_FULL_VERSION,
    CHROME_MAJOR,
    DEVICE_MEMORY,
    DOCUMENT_KEY_SAMPLES,
    HARDWARE_CONCURRENCY,
    IMPERSONATE,
    JS_HEAP_SIZE_LIMIT,
    NAVIGATOR_LANGUAGE,
    NAVIGATOR_LANGUAGES,
    NAVIGATOR_PROTO_SAMPLES,
    REQUEST_TIMEOUT,
    SCREEN_HEIGHT,
    SCREEN_WIDTH,
    SEC_CH_UA,
    SEC_CH_UA_ARCH,
    SEC_CH_UA_BITNESS,
    SEC_CH_UA_FULL_VERSION_LIST,
    SEC_CH_UA_MOBILE,
    SEC_CH_UA_MODEL,
    SEC_CH_UA_PLATFORM,
    SEC_CH_UA_PLATFORM_VERSION,
    SEND_HIGH_ENTROPY_CLIENT_HINTS,
    TIMEZONE_IANA,
    TIMEZONE_NAME,
    TIMEZONE_OFFSET_MINUTES,
    USER_AGENT,
    WINDOW_FEATURE_FLAGS,
    WINDOW_KEY_SAMPLES,
    pick_browser_profile,
    validate_browser_profile,
)
from .openai_protocol import (
    OAI_CLIENT_BUILD_NUMBER,
    OAI_CLIENT_VERSION,
    OPENAI_BUILD_ID,
    SENTINEL_SV,
)
from .proxy import pick_proxy

__all__ = [name for name in globals() if not name.startswith("_")]
