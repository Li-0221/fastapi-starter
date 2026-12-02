from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BeforeValidator, EmailStr, Field

from app.schemas.common import RequestModel, ResponseModel


def _normalize_optional_name(value: object) -> object:
    if isinstance(value, str):
        stripped = value.strip()
        return stripped or None
    return value


def _reject_blank_password(value: str) -> str:
    if not value.strip():
        raise ValueError("Password cannot be blank")
    return value


EmailField = Annotated[EmailStr, Field(max_length=255)]
NameField = Annotated[
    Annotated[str, Field(max_length=255)] | None,
    BeforeValidator(_normalize_optional_name),
]
PasswordField = Annotated[
    str,
    Field(min_length=8, max_length=128),
    AfterValidator(_reject_blank_password),
]
# 不改变密码的校验或序列化, 只避免 Pydantic repr 暴露明文。
SensitivePasswordField = Annotated[PasswordField, Field(repr=False)]
OptionalPasswordField = Annotated[PasswordField | None, Field(repr=False)]


class UserRegisterRequest(RequestModel):
    email: EmailField
    full_name: NameField = None
    password: SensitivePasswordField


class UserCreateRequest(RequestModel):
    email: EmailField
    full_name: NameField = None
    password: SensitivePasswordField
    is_active: bool = True
    is_superuser: bool = False


class UserPutRequest(RequestModel):
    email: EmailField
    full_name: NameField
    password: OptionalPasswordField = None
    is_active: bool
    is_superuser: bool


class UserSelfPutRequest(RequestModel):
    email: EmailField
    full_name: NameField


class UserPasswordChangeRequest(RequestModel):
    current_password: SensitivePasswordField
    new_password: SensitivePasswordField


class UserData(ResponseModel):
    id: UUID
    email: EmailStr
    full_name: str | None
    is_active: bool
    is_superuser: bool
    created_at: datetime
    updated_at: datetime
