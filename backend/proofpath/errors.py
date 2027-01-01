class AppError(Exception):
    """An error with a message that is safe to show the user."""

    def __init__(self, status: int, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.retryable = retryable


class ModelUnavailable(Exception):
    """No configured model could answer. Callers fall back or raise an AppError."""


def model_needed(action: str) -> AppError:
    return AppError(
        503,
        "model_unavailable",
        f"We couldn't {action} because the AI service is busy or not set up. Try again shortly.",
        retryable=True,
    )
