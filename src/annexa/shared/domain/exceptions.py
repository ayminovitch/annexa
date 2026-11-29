class DomainError(Exception):
    code: str = "DOMAIN_ERROR"
    title: str = "Domain rule violated"

    def __init__(self, detail: str, *, code: str | None = None, title: str | None = None) -> None:
        super().__init__(detail)
        self.detail = detail
        if code is not None:
            self.code = code
        if title is not None:
            self.title = title


class NotFoundError(DomainError):
    code = "RESOURCE_NOT_FOUND"
    title = "Resource not found"


class ConflictError(DomainError):
    code = "CONFLICT"
    title = "Conflict with current state"


class InvalidInputError(DomainError):
    code = "INVALID_INPUT"
    title = "Invalid input"


class AuthenticationError(DomainError):
    code = "UNAUTHORIZED"
    title = "Authentication failed"


class PermissionDeniedError(DomainError):
    code = "FORBIDDEN"
    title = "Permission denied"


class PayloadTooLargeError(DomainError):
    code = "PAYLOAD_TOO_LARGE"
    title = "Payload too large"


class UnsupportedMediaTypeError(DomainError):
    code = "UNSUPPORTED_MEDIA_TYPE"
    title = "Unsupported media type"


class ServiceMisconfiguredError(DomainError):
    code = "SERVICE_MISCONFIGURED"
    title = "Service misconfigured"


class ResourceNotFoundError(NotFoundError):
    def __init__(self, resource_type: str, resource_id: str) -> None:
        super().__init__(
            f"The {resource_type.lower()} with id {resource_id} does not exist",
            title=f"{resource_type} not found",
        )


class RateLimitedError(DomainError):
    code = "RATE_LIMITED"
    title = "Too many requests"
