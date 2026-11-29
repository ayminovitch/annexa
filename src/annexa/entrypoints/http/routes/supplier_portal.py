from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, Response

from annexa.compliance.domain.suppliers import QUESTION_KEYS
from annexa.entrypoints.http.console_support import Csrf
from annexa.entrypoints.http.deps import ContainerDep, client_ip, enforce_rate_limit
from annexa.entrypoints.http.routes.console import render
from annexa.shared.domain.exceptions import InvalidInputError, NotFoundError

router = APIRouter(prefix="/supplier", include_in_schema=False)
PAGE = "supplier/questionnaire.html"


def _not_found(request: Request, container: ContainerDep) -> HTMLResponse:
    return render.page(
        request,
        container,
        PAGE,
        {"questionnaire": None, "error": "This questionnaire link is not valid."},
        status_code=404,
    )


@router.get("/{token}", response_class=HTMLResponse)
async def questionnaire(token: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"supplier:{client_ip(request)}", 60)
    try:
        view = await container.suppliers.open_public(token)
    except NotFoundError:
        return _not_found(request, container)
    return render.page(request, container, PAGE, {"questionnaire": view, "token": token})


@router.post("/{token}", response_class=HTMLResponse, dependencies=[Csrf])
async def answer(token: str, request: Request, container: ContainerDep) -> Response:
    await enforce_rate_limit(container, f"supplier:{client_ip(request)}", 20)
    form = await request.form()
    answers: dict[str, Any] = {
        key: value for key, value in form.items() if key in QUESTION_KEYS and isinstance(value, str)
    }
    respondent = str(form.get("respondent") or "")
    try:
        view = await container.suppliers.answer_public(
            token, respondent=respondent, answers=answers
        )
    except NotFoundError:
        return _not_found(request, container)
    except InvalidInputError as exc:
        current = await container.suppliers.open_public(token)
        return render.page(
            request,
            container,
            PAGE,
            {
                "questionnaire": current,
                "token": token,
                "error": exc.detail,
                "draft": answers,
                "draft_respondent": respondent,
            },
            status_code=422,
        )
    return render.page(
        request, container, PAGE, {"questionnaire": view, "token": token, "sent": True}
    )
