from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from app.core.exceptions import InternalServerErrorException
from app.core.handlers import (
    MAX_VALIDATION_ERRORS,
    internal_server_error_handler,
    unhandled_exception_handler,
    validation_exception_handler,
)


class _PasswordPayload(BaseModel):
    current_password: str = Field(min_length=1)
    new_password: str = Field(min_length=6)


class _ManyRequiredFields(BaseModel):
    a: int
    b: int
    c: int
    d: int
    e: int
    f: int
    g: int
    h: int
    i: int
    j: int
    k: int
    n: int


def _build_app() -> FastAPI:
    test_app = FastAPI()
    test_app.add_exception_handler(RequestValidationError, validation_exception_handler)
    test_app.add_exception_handler(
        InternalServerErrorException, internal_server_error_handler
    )
    test_app.add_exception_handler(Exception, unhandled_exception_handler)

    @test_app.post("/password")
    def password(payload: _PasswordPayload):
        return {"ok": True}

    @test_app.post("/many")
    def many(payload: _ManyRequiredFields):
        return {"ok": True}

    @test_app.get("/boom")
    def boom():
        raise InternalServerErrorException(
            detail="detalle interno: tabla users columna password_hash"
        )

    @test_app.get("/crash")
    def crash():
        raise RuntimeError("detalle interno: /var/app/interno.py linea 42")

    return test_app


def test_validation_error_does_not_echo_password():
    client = TestClient(_build_app())
    secret = "Sup3rSecretPw!"
    response = client.post(
        "/password",
        json={"current_password": secret, "new_password": "123"},
    )

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list)
    for error in detail:
        assert set(error.keys()) == {"loc", "msg", "type"}
    assert secret not in response.text
    assert detail[0]["msg"] == "Debe tener al menos 6 caracteres."


def test_validation_error_is_bounded_and_in_spanish():
    client = TestClient(_build_app())
    response = client.post("/many", json={})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert len(detail) <= MAX_VALIDATION_ERRORS
    for error in detail:
        assert error["msg"] == "Este campo es obligatorio."


def test_internal_server_error_is_generic_with_request_id():
    client = TestClient(_build_app())
    response = client.get("/boom")

    assert response.status_code == 500
    body = response.json()
    assert body["detail"].startswith("Ocurrió un error interno.")
    assert body["request_id"]
    assert body["request_id"] in body["detail"]
    # Ni el detalle inyectado ni el esquema deben filtrarse.
    assert "detalle interno" not in response.text
    assert "password_hash" not in response.text
    assert "users" not in response.text


def test_unhandled_exception_is_generic_with_request_id():
    client = TestClient(_build_app(), raise_server_exceptions=False)
    response = client.get("/crash")

    assert response.status_code == 500
    body = response.json()
    assert body["detail"].startswith("Ocurrió un error interno.")
    assert body["request_id"]
    assert "detalle interno" not in response.text
    assert "interno.py" not in response.text
