from __future__ import annotations


class SessionExpiredError(Exception):
    """Raised when authentication fails or a session expires mid-workflow."""


class UpstreamResponseError(Exception):
    """Raised when an upstream step returns an unexpected 4xx or 5xx status."""
