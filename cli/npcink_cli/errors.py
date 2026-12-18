from __future__ import annotations

EXIT_OK = 0
EXIT_USAGE = 2
EXIT_AUTH = 3
EXIT_RATE_LIMIT = 4
EXIT_UPSTREAM = 5


class CliError(Exception):
    """Operator-facing failure with a stable exit code and error code."""

    def __init__(self, exit_code: int, error_code: str, message: str, **details: object) -> None:
        super().__init__(message)
        self.exit_code = exit_code
        self.error_code = error_code
        self.message = message
        self.details = details
