"""App-wide exception handlers: domain errors become HTTP responses here, nowhere else."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.contracts.errors import GenerationError, LlmUnavailableError, PracticeDisabledError, provider_label


async def _llm_unavailable(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, LlmUnavailableError)
    return JSONResponse(
        status_code=503,
        content={
            "detail": {
                "code": error.code,
                "message": error.message,
                "provider": error.provider,
                "providerLabel": provider_label(error.provider),
                "apiErrorCode": error.api_error_code,
            }
        },
    )


async def _generation_failed(_request: Request, error: Exception) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": str(error)})


async def _practice_disabled(_request: Request, error: Exception) -> JSONResponse:
    assert isinstance(error, PracticeDisabledError)
    return JSONResponse(
        status_code=409,
        content={"detail": {"code": error.code, "subject": error.subject, "message": error.message}},
    )


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(LlmUnavailableError, _llm_unavailable)
    app.add_exception_handler(GenerationError, _generation_failed)
    app.add_exception_handler(PracticeDisabledError, _practice_disabled)
