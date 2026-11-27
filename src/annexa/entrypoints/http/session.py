import secrets

from starlette.responses import Response

from annexa.identity.application.services import TokenPair

ACCESS_COOKIE = "annexa_session"
REFRESH_COOKIE = "annexa_refresh"
CSRF_COOKIE = "annexa_csrf"
OIDC_COOKIE = "annexa_oidc"
REFRESH_MAX_AGE = 30 * 24 * 3600


def set_session_cookies(response: Response, tokens: TokenPair, *, secure: bool) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        tokens.access_token,
        max_age=tokens.expires_in,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        tokens.refresh_token,
        max_age=REFRESH_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/console",
    )
    response.set_cookie(
        CSRF_COOKIE,
        secrets.token_urlsafe(24),
        max_age=REFRESH_MAX_AGE,
        httponly=True,
        secure=secure,
        samesite="strict",
        path="/",
    )


def clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path="/console")
    response.delete_cookie(CSRF_COOKIE, path="/")
