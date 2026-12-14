from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from fastapi.testclient import TestClient
from pymongo.errors import PyMongoError

from app.main import app as fastapi_app
from app.Models.auth_models import ForgotPasswordRequest, ResetPasswordRequest
from app.Models.users import UsersResponse, UsersRoles
from app.routers import auth_routers
from app.routers import users as users_router

client = TestClient(fastapi_app)


class FakeAsyncCursor:
    def __init__(self, items):
        self._items = iter(items)

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return next(self._items)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


def make_fake_collection():
    collection = MagicMock()
    collection.database = MagicMock()
    collection.database.command = AsyncMock(return_value={"ok": 1})
    collection.find_one = AsyncMock(return_value=None)
    collection.insert_one = AsyncMock()
    collection.update_one = AsyncMock()
    collection.delete_one = AsyncMock()
    collection.find = MagicMock(return_value=FakeAsyncCursor([]))
    return collection


def sample_user_doc(**overrides):
    base = {
        "_id": "507f1f77bcf86cd799439011",
        "nombre": "Ana",
        "apellido": "Lopez",
        "email": "ana@example.com",
        "role": UsersRoles.Usuario.value,
        "activo": True,
    }
    base.update(overrides)
    return base


def test_health_check_ok():
    fake_col = make_fake_collection()
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.get("/usuarios/health")
    assert res.status_code == 200
    assert res.json()["database"] == "conexion establecida"
    fake_col.database.command.assert_awaited_once_with("ping")


def test_health_check_db_error_returns_503():
    fake_col = make_fake_collection()
    fake_col.database.command = AsyncMock(side_effect=PyMongoError("down"))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.get("/usuarios/health")
    assert res.status_code == 503


def test_get_users_returns_list():
    fake_col = make_fake_collection()
    fake_col.find = MagicMock(return_value=FakeAsyncCursor([sample_user_doc()]))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.get("/usuarios/")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 1
    assert data[0]["email"] == "ana@example.com"


def test_get_user_by_id_ok():
    fake_col = make_fake_collection()
    fake_col.find_one = AsyncMock(return_value=sample_user_doc())
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.get("/usuarios/507f1f77bcf86cd799439011")
    assert res.status_code == 200
    assert res.json()["id"] == "507f1f77bcf86cd799439011"


def test_get_user_by_id_not_found():
    fake_col = make_fake_collection()
    fake_col.find_one = AsyncMock(return_value=None)
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.get("/usuarios/inexistente")
    assert res.status_code == 404


def test_create_user_ok():
    fake_col = make_fake_collection()
    fake_col.find_one = AsyncMock(return_value=None)
    fake_col.insert_one = AsyncMock(
        return_value=SimpleNamespace(inserted_id="507f1f77bcf86cd799439099")
    )
    payload = {
        "nombre": "Luis",
        "apellido": "Perez",
        "email": "luis@example.com",
        "password": "Password123!",
        "role": UsersRoles.Usuario.value,
    }
    with (
        patch.object(users_router, "usuarios_collection", fake_col),
        patch.object(users_router, "get_password_hash", return_value="hashed-pw"),
    ):
        res = client.post("/usuarios/create", json=payload)
    assert res.status_code == 201
    assert res.json()["id"] == "507f1f77bcf86cd799439099"


def test_create_user_duplicate_email_returns_409():
    fake_col = make_fake_collection()
    fake_col.find_one = AsyncMock(return_value=sample_user_doc())
    payload = {
        "nombre": "Ana",
        "apellido": "Lopez",
        "email": "ana@example.com",
        "password": "Password123!",
        "role": UsersRoles.Usuario.value,
    }
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.post("/usuarios/create", json=payload)
    assert res.status_code == 409


def test_update_user_ok():
    fake_col = make_fake_collection()
    fake_col.update_one = AsyncMock(return_value=SimpleNamespace(matched_count=1))
    fake_col.find_one = AsyncMock(return_value=sample_user_doc(nombre="Ana Maria"))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.put(
            "/usuarios/update/507f1f77bcf86cd799439011",
            json={"nombre": "Ana Maria"},
        )
    assert res.status_code == 200
    assert res.json()["nombre"] == "Ana Maria"


def test_update_user_not_found():
    fake_col = make_fake_collection()
    fake_col.update_one = AsyncMock(return_value=SimpleNamespace(matched_count=0))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res = client.put(
            "/usuarios/update/inexistente",
            json={"nombre": "Otro"},
        )
    assert res.status_code == 404


def test_delete_user_not_found_and_ok():
    fake_col = make_fake_collection()
    fake_col.delete_one = AsyncMock(return_value=SimpleNamespace(deleted_count=0))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res_missing = client.delete("/usuarios/delete/inexistente")
    assert res_missing.status_code == 404

    fake_col.delete_one = AsyncMock(return_value=SimpleNamespace(deleted_count=1))
    with patch.object(users_router, "usuarios_collection", fake_col):
        res_ok = client.delete("/usuarios/delete/507f1f77bcf86cd799439011")
    assert res_ok.status_code == 200


def test_auth_login_and_validate():
    fake_user = UsersResponse(
        id="507f1f77bcf86cd799439011",
        nombre="Ana",
        apellido="Lopez",
        email="ana@example.com",
        rol=UsersRoles.Usuario,
        activo=True,
    )
    with (
        patch.object(
            auth_routers,
            "authenticate_user",
            new=AsyncMock(return_value=fake_user),
        ),
        patch.object(auth_routers, "create_access_token", return_value="tok-123"),
    ):
        res = client.post(
            "/auth/token",
            data={"username": "ana@example.com", "password": "secret"},
        )
    assert res.status_code == 202
    assert "access_token" in res.cookies

    fastapi_app.dependency_overrides[auth_routers.get_current_user] = lambda: fake_user
    try:
        res_val = client.get("/auth/validate")
    finally:
        fastapi_app.dependency_overrides.clear()
    assert res_val.status_code == 200
    assert res_val.json()["email"] == "ana@example.com"


def test_auth_login_invalid_and_password_reset():
    with patch.object(
        auth_routers,
        "authenticate_user",
        new=AsyncMock(return_value=False),
    ):
        res_fail = client.post(
            "/auth/token",
            data={"username": "ana@example.com", "password": "wrong"},
        )
    assert res_fail.status_code == 401

    forgot_payload = ForgotPasswordRequest(email="ana@example.com").model_dump()
    with patch.object(
        auth_routers,
        "request_password_reset",
        new=AsyncMock(return_value=None),
    ):
        res_forgot = client.post(
            "/auth/forgot_password",
            json=forgot_payload,
        )
    assert res_forgot.status_code == 202

    valid_reset = ResetPasswordRequest(
        token="valid-reset-token-1234567890",
        new_password="NewPassword123!",
    ).model_dump()
    with patch.object(
        auth_routers,
        "reset_password",
        new=AsyncMock(return_value=True),
    ):
        res_ok = client.post(
            "/auth/reset_password",
            json=valid_reset,
        )
    assert res_ok.status_code == 200

    expired_reset = ResetPasswordRequest(
        token="expired-reset-token-1234567890",
        new_password="NewPassword123!",
    ).model_dump()
    with patch.object(
        auth_routers,
        "reset_password",
        new=AsyncMock(return_value=False),
    ):
        res_bad = client.post(
            "/auth/reset_password",
            json=expired_reset,
        )
    assert res_bad.status_code == 400
