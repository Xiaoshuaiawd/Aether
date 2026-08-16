from __future__ import annotations

from .upstream_loader import load_upstream


_browser_session = load_upstream().session.BrowserSession


def create_protocol_session(proxy: str | None):
    """Create the full upstream Session without implicit proxy selection."""
    return _browser_session(
        proxy=proxy if proxy is not None else "",
        detect_exit_geo=True,
    )
