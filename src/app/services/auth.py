from dataclasses import dataclass, field
from functools import lru_cache
from secrets import token_urlsafe

from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from app.db.session import DatabaseSessionManager
from app.exceptions import AuthenticationRequiredError, InactiveUserError, InvalidCredentialsError
from app.repositories.user import UserRepository
from app.schemas.user import UserData

MAX_LOGIN_EMAIL_LENGTH = 255
MAX_LOGIN_PASSWORD_LENGTH = 128


@lru_cache(maxsize=1)
def get_unmatched_password_hash() -> str:
    # 用户不存在时仍执行一次 Argon2 校验, 降低“账号存在/不存在”的响应时序差异。
    # 延迟到首次登录未命中时生成一次, 避免导入模块时消耗 Argon2 CPU。
    return hash_password(token_urlsafe(32))


@dataclass(frozen=True, slots=True)
class AccessTokenResult:
    # repr=False 不改变返回值, 只避免内部调试输出完整 JWT。
    access_token: str = field(repr=False)
    expires_in: int


@dataclass(frozen=True, slots=True)
class LoginUserFacts:
    user: UserData
    # 登录校验需要真实哈希, 但不应让 dataclass repr 带出它。
    hashed_password: str = field(repr=False)


class AuthService:
    def __init__(
        self,
        *,
        manager: DatabaseSessionManager,
        secret_key: str,
        access_token_expire_minutes: int,
    ) -> None:
        self.manager = manager
        self.secret_key = secret_key
        self.access_token_expire_minutes = access_token_expire_minutes

    def login(self, *, email: str, password: str) -> AccessTokenResult:
        normalized_email = email.strip().casefold()
        if (
            not normalized_email
            or len(email) > MAX_LOGIN_EMAIL_LENGTH
            or not password
            or len(password) > MAX_LOGIN_PASSWORD_LENGTH
        ):
            raise InvalidCredentialsError

        facts: LoginUserFacts | None = None
        # Session 只负责读取登录事实; 昂贵的 Argon2 校验在 Session 关闭后执行。
        with self.manager.session_scope() as session:
            user = UserRepository(session).get_by_email(normalized_email)
            if user is not None:
                facts = LoginUserFacts(
                    user=UserData.model_validate(user, from_attributes=True),
                    hashed_password=user.hashed_password,
                )

        candidate_hash = (
            facts.hashed_password if facts is not None else get_unmatched_password_hash()
        )
        password_matches = verify_password(password, candidate_hash)
        # 无论账号不存在还是密码错误, 都对外返回同一个稳定错误。
        if facts is None or not password_matches:
            raise InvalidCredentialsError
        if not facts.user.is_active:
            raise InactiveUserError

        access_token = create_access_token(
            subject=facts.user.id,
            secret_key=self.secret_key,
            expires_minutes=self.access_token_expire_minutes,
        )
        return AccessTokenResult(
            access_token=access_token,
            expires_in=self.access_token_expire_minutes * 60,
        )

    def authenticate_access_token(self, token: str) -> UserData:
        claims = decode_access_token(token=token, secret_key=self.secret_key)
        if claims is None:
            raise AuthenticationRequiredError

        with self.manager.session_scope() as session:
            user = UserRepository(session).get_by_id(claims.sub)
            if user is None:
                raise AuthenticationRequiredError
            if not user.is_active:
                raise InactiveUserError
            return UserData.model_validate(user, from_attributes=True)
