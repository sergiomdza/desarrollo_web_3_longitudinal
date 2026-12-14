import urllib.parse
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Cookie, HTTPException, status
from jwt.exceptions import InvalidTokenError

from app.config import setting
from app.database import usuarios_collection
from app.Models.auth_models import TokenData
from app.security import DUMMY_HASH, get_password_hash, verify_password
from app.services.user_service import UserService, usuario_dict

user_service = UserService()


async def authenticate_user(email: str, password: str):
    user_doc = await user_service.read_user_by_email(email)
    if not user_doc:
        verify_password(password, DUMMY_HASH)
        return False

    correct_password = verify_password(password, user_doc.get("password_hash", ""))
    if not correct_password:
        return False

    return usuario_dict(user_doc)


def create_access_token(data: dict, expires_delta: timedelta | None = None):
    to_encode = data.copy()
    expires_delta = expires_delta if expires_delta else timedelta(minutes=15)
    expire = datetime.now(timezone.utc) + expires_delta
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, setting.SECRET_KEY, algorithm=setting.ALGORITHM)
    return encoded_jwt


async def get_current_user(access_token: Annotated[str | None, Cookie()] = None):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
    )
    if not access_token:
        raise credentials_exception
    try:
        raw_token = urllib.parse.unquote(access_token)
        cleaned_token = raw_token.strip(" \"'")
        token_type, token = cleaned_token.split(" ")
        if token_type.lower() != "bearer":
            raise credentials_exception
    except ValueError:
        raise credentials_exception

    try:
        payload = jwt.decode(token, setting.SECRET_KEY, algorithms=[setting.ALGORITHM])
        email: str | None = payload.get("sub")
        if email is None:
            raise credentials_exception
        token_data = TokenData(username=email)
    except InvalidTokenError:
        raise credentials_exception

    if payload.get("scope") is not None:
        raise credentials_exception

    if not token_data.username:
        raise credentials_exception
    user_doc = await user_service.read_user_by_email(token_data.username)
    if user_doc is None:
        raise credentials_exception

    return usuario_dict(user_doc)


async def create_password_reset_token(email: str, password_hash: str) -> str:
    return create_access_token(
        data={
            "sub": email,
            "scope": "password_reset",
            "pwd": password_hash,
        },
        expires_delta=timedelta(minutes=15),
    )


async def request_password_reset(email: str) -> dict | None:
    user_doc = await usuarios_collection.find_one({"email": email, "activo": True})
    if not user_doc:
        return
    token = create_password_reset_token(user_doc["email"], user_doc["password_hash"])
    return {"token": token}


async def reset_password(token: str, new_password: str) -> bool:
    try:
        payload = jwt.decode(token, setting.SECRET_KEY, algorithms=[setting.ALGORITHM])
    except InvalidTokenError:
        return False

    if payload.get("scope") != "password_reset":
        return False

    user_doc = await usuarios_collection.find_one({"email": payload.get("sub")})
    if not user_doc:
        return False

    return await user_service.update_password(
        email=user_doc["email"],
        password_hash=get_password_hash(new_password),
    )
