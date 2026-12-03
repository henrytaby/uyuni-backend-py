from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.core.handlers import (
    FOREIGN_KEY_MESSAGE,
    NOT_NULL_MESSAGE,
    UNIQUE_CONSTRAINT_MESSAGE,
    integrity_error_handler,
)


def _client_with_handler() -> TestClient:
    test_app = FastAPI()
    test_app.add_exception_handler(IntegrityError, integrity_error_handler)
    return TestClient(test_app)


def test_integrity_error_handler_unique():
    client = _client_with_handler()

    @client.app.get("/trigger-unique")
    def trigger_unique():
        # Simulate SQLite/generic unique constraint failure
        raise IntegrityError(
            statement="INSERT INTO table...",
            params={},
            orig=Exception("UNIQUE constraint failed: users.email"),
        )

    response = client.get("/trigger-unique")
    assert response.status_code == 400
    assert response.json() == {"detail": UNIQUE_CONSTRAINT_MESSAGE}
    # El esquema crudo (tabla/columna) NO debe salir en la respuesta.
    assert "users.email" not in response.text
    assert "email" not in response.text


def test_integrity_error_handler_fk():
    client = _client_with_handler()

    @client.app.get("/trigger-fk")
    def trigger_fk():
        # Simulate SQLite/generic foreign key constraint failure
        raise IntegrityError(
            statement="INSERT INTO table...",
            params={},
            orig=Exception("FOREIGN KEY constraint failed"),
        )

    response = client.get("/trigger-fk")
    assert response.status_code == 400
    assert response.json() == {"detail": FOREIGN_KEY_MESSAGE}


def test_integrity_error_handler_not_null():
    client = _client_with_handler()

    @client.app.get("/trigger-not-null")
    def trigger_not_null():
        # Simulate SQLite/generic not null failure
        raise IntegrityError(
            statement="INSERT INTO table...",
            params={},
            orig=Exception("NOT NULL constraint failed: users.first_name"),
        )

    response = client.get("/trigger-not-null")
    assert response.status_code == 400
    assert response.json() == {"detail": NOT_NULL_MESSAGE}
    assert "first_name" not in response.text


def test_integrity_error_handler_postgres_unique_does_not_leak_value():
    client = _client_with_handler()

    @client.app.get("/trigger-pg-unique")
    def trigger_pg_unique():
        # Mock psycopg2 exception with pgcode
        class MockDiag:
            message_detail = "Key (email)=(test@example.com) already exists."

        class MockOrigException(Exception):
            pgcode = "23505"
            diag = MockDiag()

        raise IntegrityError(
            statement="INSERT INTO table...", params={}, orig=MockOrigException()
        )

    response = client.get("/trigger-pg-unique")
    assert response.status_code == 400
    assert response.json() == {"detail": UNIQUE_CONSTRAINT_MESSAGE}
    # Ni el valor duplicado ni el nombre de columna deben filtrarse.
    assert "test@example.com" not in response.text
    assert "email" not in response.text


def test_integrity_error_handler_postgres_fk_does_not_leak_schema():
    client = _client_with_handler()

    @client.app.get("/trigger-pg-fk")
    def trigger_pg_fk():
        class MockDiag:
            message_detail = 'Key (role_slug)=(admin) is not present in table "roles".'

        class MockOrigException(Exception):
            pgcode = "23503"
            diag = MockDiag()

        raise IntegrityError(
            statement="INSERT INTO table...", params={}, orig=MockOrigException()
        )

    response = client.get("/trigger-pg-fk")
    assert response.status_code == 400
    assert response.json() == {"detail": FOREIGN_KEY_MESSAGE}
    assert "roles" not in response.text
    assert "admin" not in response.text
    assert "role_slug" not in response.text


def test_integrity_error_handler_postgres_not_null_does_not_leak_column():
    client = _client_with_handler()

    @client.app.get("/trigger-pg-not-null")
    def trigger_pg_not_null():
        class MockDiag:
            column_name = "username"

        class MockOrigException(Exception):
            pgcode = "23502"
            diag = MockDiag()

        raise IntegrityError(
            statement="INSERT INTO table...", params={}, orig=MockOrigException()
        )

    response = client.get("/trigger-pg-not-null")
    assert response.status_code == 400
    assert response.json() == {"detail": NOT_NULL_MESSAGE}
    assert "username" not in response.text
