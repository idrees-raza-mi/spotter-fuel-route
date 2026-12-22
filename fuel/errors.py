"""One error format for the whole API:

    {"error": {"code": "range_gap", "message": "...", "details": {...}}}

No stack traces are ever returned to the client.
"""

from __future__ import annotations

import logging

from rest_framework import exceptions as drf_exceptions
from rest_framework.response import Response

logger = logging.getLogger("fuel")


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or {}

    def as_dict(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return {"error": body}


def describe_field_errors(fields) -> str:
    """One readable sentence from DRF field errors, e.g. "finish: This field is required."."""
    if not isinstance(fields, dict) or not fields:
        return "Some parameters are missing or invalid."
    parts = []
    for name, problems in fields.items():
        first = problems[0] if isinstance(problems, list) and problems else problems
        parts.append(f"{name}: {first}")
    return "Please check the input. " + " ".join(parts)


def api_exception_handler(exc, context):
    if isinstance(exc, ApiError):
        return Response(exc.as_dict(), status=exc.status)
    if isinstance(exc, drf_exceptions.ValidationError):
        error = ApiError(400, "invalid_input", describe_field_errors(exc.detail), {"fields": exc.detail})
        return Response(error.as_dict(), status=400)
    if isinstance(exc, drf_exceptions.APIException):
        error = ApiError(exc.status_code, exc.default_code, str(exc.detail))
        return Response(error.as_dict(), status=exc.status_code)
    logger.exception("Unexpected error")
    return Response(ApiError(500, "internal_error", "Unexpected server error.").as_dict(), status=500)
