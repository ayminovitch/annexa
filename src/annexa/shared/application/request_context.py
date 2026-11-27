from contextvars import ContextVar
from dataclasses import dataclass


@dataclass(frozen=True, kw_only=True)
class RequestMeta:
    request_id: str | None = None
    ip: str | None = None
    user_agent: str | None = None


_EMPTY = RequestMeta()
_current: ContextVar[RequestMeta | None] = ContextVar("annexa_request_meta", default=None)


def set_request_meta(meta: RequestMeta) -> None:
    _current.set(meta)


def current_request_meta() -> RequestMeta:
    return _current.get() or _EMPTY
