from typing import Any

import structlog
from fastapi import Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .exceptions import (
    BadRequestException,
    ForbiddenException,
    InternalServerErrorException,
    NotFoundException,
    UnauthorizedException,
)

logger = structlog.get_logger()
property_logger = structlog.get_logger("api.error")

# Límites del contrato de errores de validación expuesto al cliente.
MAX_VALIDATION_ERRORS = 10
MAX_MESSAGE_LENGTH = 300

# Mensajes genéricos: nunca se expone el detalle técnico al cliente.
INTERNAL_ERROR_MESSAGE = "Ocurrió un error interno. Inténtalo de nuevo más tarde."
UNIQUE_CONSTRAINT_MESSAGE = (
    "Ya existe un registro con estos datos. "
    "Verifica la información e inténtalo de nuevo."
)
FOREIGN_KEY_MESSAGE = "La referencia indicada no es válida o ya no existe."
NOT_NULL_MESSAGE = "Faltan datos obligatorios para completar la operación."
INTEGRITY_MESSAGE = (
    "No se pudo completar la operación por un conflicto de datos. "
    "Verifica la información e inténtalo de nuevo."
)

# Traducción de tipos de error de Pydantic a mensajes de negocio en español.
_SIMPLE_VALIDATION_MESSAGES: dict[str, str] = {
    "missing": "Este campo es obligatorio.",
    "extra_forbidden": "Este campo no está permitido.",
    "int_parsing": "Debe ser un número entero válido.",
    "int_type": "Debe ser un número entero válido.",
    "float_parsing": "Debe ser un número válido.",
    "float_type": "Debe ser un número válido.",
    "decimal_parsing": "Debe ser un número válido.",
    "decimal_type": "Debe ser un número válido.",
    "bool_parsing": "Debe ser verdadero o falso.",
    "bool_type": "Debe ser verdadero o falso.",
    "json_invalid": "El cuerpo de la solicitud no es un JSON válido.",
    "greater_than": "El valor está fuera del rango permitido.",
    "greater_than_equal": "El valor está fuera del rango permitido.",
    "less_than": "El valor está fuera del rango permitido.",
    "less_than_equal": "El valor está fuera del rango permitido.",
    "multiple_of": "El valor está fuera del rango permitido.",
    "enum": "El valor no está permitido.",
    "literal_error": "El valor no está permitido.",
    "string_pattern_mismatch": "El formato del valor no es válido.",
    "date_parsing": "La fecha no tiene un formato válido.",
    "datetime_parsing": "La fecha y hora no tienen un formato válido.",
    "time_parsing": "La hora no tiene un formato válido.",
    "date_from_datetime_parsing": "La fecha no tiene un formato válido.",
    "datetime_from_date_parsing": "La fecha y hora no tienen un formato válido.",
    "uuid_parsing": "El identificador no es válido.",
    "uuid_type": "El identificador no es válido.",
    "uuid_version": "El identificador no es válido.",
    "list_type": "Debe ser una lista válida.",
    "tuple_type": "Debe ser una lista válida.",
    "set_type": "Debe ser una lista válida.",
    "dict_type": "Debe ser un objeto válido.",
    "string_type": "Debe ser texto.",
    "none_required": "El valor debe estar vacío.",
}


def get_request_id(request: Request) -> str:
    """Recupera el identificador de correlación del request actual."""
    request_id = getattr(request.state, "request_id", None)
    if not request_id:
        request_id = structlog.contextvars.get_contextvars().get("request_id")
    return str(request_id) if request_id else "-"


def _translate_validation_message(error: dict[str, Any]) -> str:
    error_type = str(error.get("type", ""))
    ctx = error.get("ctx") or {}
    original_msg = str(error.get("msg", ""))

    if error_type in {"string_too_short", "too_short"}:
        min_length = ctx.get("min_length")
        if isinstance(min_length, int):
            return f"Debe tener al menos {min_length} caracteres."
        return "El valor es demasiado corto."
    if error_type in {"string_too_long", "too_long"}:
        max_length = ctx.get("max_length")
        if isinstance(max_length, int):
            return f"No debe superar {max_length} caracteres."
        return "El valor es demasiado largo."
    if error_type == "value_error":
        # Los validadores propios exponen mensajes de negocio en español
        # (Pydantic los prefija con "Value error, "). No se reenvían valores.
        custom_prefix = "Value error, "
        if original_msg.startswith(custom_prefix):
            custom_message = original_msg[len(custom_prefix) :].strip()
            if custom_message:
                return custom_message
        if "email" in original_msg.lower():
            return "Debe ser un correo electrónico válido."
    return _SIMPLE_VALIDATION_MESSAGES.get(error_type, "Valor inválido.")


def _sanitize_validation_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
    """Elimina `input`, `ctx` y `url`, traduce el mensaje y acota cantidad/longitud."""
    sanitized: list[dict[str, Any]] = []
    for error in exc.errors()[:MAX_VALIDATION_ERRORS]:
        if not isinstance(error, dict):
            continue
        loc = error.get("loc") or []
        sanitized.append(
            {
                "loc": [part for part in loc],
                "msg": _translate_validation_message(error)[:MAX_MESSAGE_LENGTH],
                "type": str(error.get("type", "value_error")),
            }
        )
    return sanitized


async def not_found_exception_handler(request: Request, exc: NotFoundException):
    property_logger.info(
        "resource_not_found", request_id=get_request_id(request), detail=exc.detail
    )
    return JSONResponse(
        status_code=status.HTTP_404_NOT_FOUND,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def bad_request_exception_handler(request: Request, exc: BadRequestException):
    property_logger.warning(
        "bad_request_error", request_id=get_request_id(request), detail=exc.detail
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def unauthorized_exception_handler(request: Request, exc: UnauthorizedException):
    property_logger.warning(
        "unauthorized_access", request_id=get_request_id(request), detail=exc.detail
    )
    return JSONResponse(
        status_code=status.HTTP_401_UNAUTHORIZED,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def forbidden_exception_handler(request: Request, exc: ForbiddenException):
    property_logger.warning(
        "forbidden_access", request_id=get_request_id(request), detail=exc.detail
    )
    return JSONResponse(
        status_code=status.HTTP_403_FORBIDDEN,
        content={"detail": exc.detail},
        headers=exc.headers,
    )


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """422 saneado: sin `input`/`ctx`, mensajes en español y acotados."""
    request_id = get_request_id(request)
    errors = _sanitize_validation_errors(exc)
    property_logger.info(
        "request_validation_error",
        request_id=request_id,
        path=request.url.path,
        error_count=len(errors),
        error_types=[error["type"] for error in errors],
        error_locations=[error["loc"] for error in errors],
    )
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": errors},
    )


async def internal_server_error_handler(
    request: Request, exc: InternalServerErrorException
) -> JSONResponse:
    """500 genérico con `request_id`; el detalle técnico solo va a logs."""
    request_id = get_request_id(request)
    property_logger.error(
        "internal_server_error",
        request_id=request_id,
        path=request.url.path,
        detail=str(exc.detail),
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": f"{INTERNAL_ERROR_MESSAGE} Ref: {request_id}",
            "request_id": request_id,
        },
        headers=exc.headers,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """500 genérico para excepciones no controladas; traza completa en logs."""
    request_id = get_request_id(request)
    property_logger.error(
        "unhandled_exception",
        request_id=request_id,
        path=request.url.path,
        error=str(exc),
        error_type=type(exc).__name__,
        exc_info=exc,
    )
    return JSONResponse(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        content={
            "detail": f"{INTERNAL_ERROR_MESSAGE} Ref: {request_id}",
            "request_id": request_id,
        },
    )


async def integrity_error_handler(request: Request, exc: IntegrityError):
    """400 con mensaje de dominio genérico; el detalle crudo solo va a logs."""
    request_id = get_request_id(request)
    orig = getattr(exc, "orig", None)
    pgcode = getattr(orig, "pgcode", None) if orig else None
    err_msg = str(exc)
    err_msg_lower = err_msg.lower()

    detail = INTEGRITY_MESSAGE
    if pgcode == "23505" or "unique constraint failed" in err_msg_lower:
        detail = UNIQUE_CONSTRAINT_MESSAGE
    elif pgcode == "23503" or "foreign key constraint failed" in err_msg_lower:
        detail = FOREIGN_KEY_MESSAGE
    elif pgcode == "23502" or "not null constraint failed" in err_msg_lower:
        detail = NOT_NULL_MESSAGE

    property_logger.warning(
        "database_integrity_error",
        request_id=request_id,
        path=request.url.path,
        pgcode=pgcode,
        error=err_msg,
    )
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={"detail": detail},
    )
