"""
Domain errors raised by the business services. The API layer turns them into
HTTP responses (see main.py), so services never import FastAPI.
"""


class DomainError(Exception):
    status_code = 400

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(DomainError):
    status_code = 404


class Conflict(DomainError):
    """The request is valid but the current state does not allow it."""
    status_code = 409


class InvalidRequest(DomainError):
    status_code = 400
