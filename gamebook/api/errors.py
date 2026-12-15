"""Map Gamebook domain errors onto the suite standard error envelope (API-003)."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from suite_common.errors import error_response

from gamebook.db.repository import NotFoundError
from gamebook.services.errors import ServiceError


def install_domain_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(NotFoundError)
    async def _not_found(_: Request, exc: NotFoundError) -> JSONResponse:
        return error_response("not_found", str(exc), 404)

    @app.exception_handler(ServiceError)
    async def _service_error(_: Request, exc: ServiceError) -> JSONResponse:
        return error_response(exc.code, exc.message, exc.status, exc.details)
