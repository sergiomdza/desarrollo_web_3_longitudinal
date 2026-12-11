
from dataclasses import dataclass


@dataclass
class User:
    id: int
    name: str
    permissions: list[str]


# Usuarios simulados para desarrollo.
FAKE_USERS = {
    1: User(
        id=1,
        name="Usuario solicitante",
        permissions=[
            "request.create",
            "request.read",
        ],
    ),
    2: User(
        id=2,
        name="Responsable",
        permissions=[
            "request.read",
            "request.approve",
        ],
    ),
    3: User(
        id=3,
        name="Administrador",
        permissions=[
            "request.create",
            "request.read",
            "request.approve",
            "request.delete",
            "request.complete",
        ],
    ),
}


def get_user(user_id: int) -> User | None:
    return FAKE_USERS.get(user_id)


def check_permission(user_id: int, permission: str) -> bool:
    user = get_user(user_id)

    if user is None:
        return False

    return permission in user.permissions


def get_current_user(user_id: int) -> User:

    user = get_user(user_id)

    if user is None:
        from fastapi import HTTPException, status

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado",
        )

    return user


def require_permission(user_id: int, permission: str) -> User:
    from fastapi import HTTPException, status

    user = get_current_user(user_id)

    if permission not in user.permissions:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="No tienes permisos para realizar esta acción",
        )

    return user
