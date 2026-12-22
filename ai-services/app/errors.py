"""Errors shared across the service."""


class ProviderError(Exception):
    """An error from an AI provider, with its HTTP status (401 bad key, 403 no access, 429 limit
    or quota, ...). Messages never include the provider's response body for key errors, since
    some providers echo part of the key back."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.provider_status = status


class RequestError(Exception):
    """A problem with the caller's request, answered with this status and message."""

    def __init__(self, status: int, message: str, code: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
